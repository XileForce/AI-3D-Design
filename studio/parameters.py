"""Parameter metadata, validation, and revision-aware overrides.

A design keeps its editable source. Ordinary changes are stored in
``parameter_overrides.json`` and checked before ``build()`` runs. Nothing in
this module calls a generative model. ``evidence_class`` stays ``geometric``
for the parameter edit itself; a later structural solver would be a separate
result and must not invent a load rating here.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from studio.fingerprint import file_sha256

OVERRIDE_FILENAME = "parameter_overrides.json"
_DIMENSION_WORDS = ("length", "width", "height", "depth", "thickness", "diameter", "radius", "chamfer", "fillet", "inset", "size")


class ParameterError(RuntimeError):
    """The override map is not safe to build. ``errors`` are safe to show."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = list(errors)
        super().__init__("\n".join(self.errors))


@dataclass(frozen=True)
class Constraint:
    """A relationship between parameters. ``check`` returns an explanation, or None when the values are allowed."""

    name: str
    parameters: tuple[str, ...]
    check: Callable[[dict[str, Any]], str | None]
    description: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "parameters": list(self.parameters),
            "description": self.description,
        }


class Parameter:
    """Metadata for one design input. The name is the keyword used in ``Parameters``."""

    def __init__(
        self,
        default: Any,
        *,
        kind: str | None = None,
        display_name: str = "",
        description: str = "",
        units: str | None = None,
        minimum: float | None = None,
        maximum: float | None = None,
        increment: float | None = None,
        editable: bool = True,
        computed: bool = False,
        choices: tuple[Any, ...] | list[Any] = (),
        group: str | None = None,
        constraints: tuple[str, ...] | list[str] = (),
        inferred: bool = False,
    ) -> None:
        self.default = default
        self.kind = kind or _kind_of(default)
        self.display_name = display_name
        self.description = description
        self.units = units
        self.minimum = None if minimum is None else float(minimum)
        self.maximum = None if maximum is None else float(maximum)
        self.increment = None if increment is None else float(increment)
        self.editable = False if computed else bool(editable)
        self.computed = bool(computed)
        self.choices = tuple(choices)
        self.group = group
        self.constraints = tuple(constraints)
        self.inferred = bool(inferred)
        self.name = ""
        if self.kind not in {"number", "boolean", "enum", "text"}:
            raise ValueError("kind must be number, boolean, enum, or text.")
        if self.kind == "enum" and not self.choices:
            raise ValueError("An enum parameter needs at least one choice.")
        if self.kind == "number":
            if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
                raise ValueError("minimum cannot be greater than maximum.")
            if self.increment is not None and self.increment <= 0:
                raise ValueError("increment must be greater than 0.")


def _kind_of(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    return "text"


def _display_name(name: str) -> str:
    text = name[:-3] if name.endswith("_mm") else name
    label = text.replace("_", " ").strip().title()
    return label or name


def _looks_dimensional(name: str) -> bool:
    token = name[:-3] if name.endswith("_mm") else name
    pieces = token.split("_")
    return any(piece in _DIMENSION_WORDS for piece in pieces) or name.endswith("_mm")


def _infer(name: str, value: Any) -> Parameter:
    kind = _kind_of(value)
    units = "mm" if kind == "number" and _looks_dimensional(name) else None
    description = {
        "number": "Inferred from the design source. Dimensional numbers are millimeters.",
        "boolean": "Inferred on/off value from the design source.",
        "text": "Inferred text value from the design source.",
    }[kind]
    return Parameter(
        value,
        kind=kind,
        display_name=_display_name(name),
        description=description,
        units=units,
        inferred=True,
    )


class Parameters:
    """Named design inputs. Missing names raise AttributeError so a typo cannot become zero."""

    def __init__(self, **values: Any) -> None:
        raw_constraints: tuple[Constraint, ...] = ()
        if "constraints" in values:
            candidate = values["constraints"]
            if candidate is None or (
                isinstance(candidate, tuple) and all(isinstance(item, Constraint) for item in candidate)
            ):
                raw_constraints = tuple(candidate or ())
                values = {key: value for key, value in values.items() if key != "constraints"}
        self._constraints = raw_constraints
        self._specs: dict[str, Parameter] = {}
        self._values: dict[str, Any] = {}
        self._overrides: dict[str, Any] = {}
        self._errors: list[str] = []
        for key, value in values.items():
            spec = value if isinstance(value, Parameter) else _infer(key, value)
            spec.name = key
            if not spec.display_name:
                spec.display_name = _display_name(key)
            if spec.units is None and spec.kind == "number" and _looks_dimensional(key) and not spec.inferred:
                spec.units = "mm"
            self._specs[key] = spec
            stored, error = _store_default(spec)
            if error:
                raise ValueError(f"{spec.display_name}: {error}")
            spec.default = stored
            self._values[key] = stored
        self._check_known_constraints()

    def __getattr__(self, name: str) -> Any:
        try:
            return self._values[name]
        except KeyError as exc:
            raise AttributeError(
                f"Parameter '{name}' is not defined. Defined parameters: " + ", ".join(sorted(self._values))
            ) from exc

    def __getitem__(self, name: str) -> Any:
        return getattr(self, name)

    def as_dict(self) -> dict[str, Any]:
        return dict(self._values)

    def keys(self) -> list[str]:
        return sorted(self._values)

    def spec(self, name: str) -> Parameter | None:
        return self._specs.get(name)

    def override_map(self) -> dict[str, Any]:
        return dict(self._overrides)

    def schema(self) -> dict[str, Any]:
        groups: dict[str | None, list[str]] = {}
        parameters = []
        for name in self.keys():
            spec = self._specs[name]
            groups.setdefault(spec.group, []).append(name)
            parameters.append(_spec_dict(spec))
        return {
            "units": "mm",
            "parameters": parameters,
            "constraints": [item.as_dict() for item in self._constraints],
            "groups": [{"name": name, "parameters": names} for name, names in groups.items()],
        }

    def with_overrides(self, overrides: dict[str, Any]) -> Parameters:
        """Return a copy with ``overrides`` applied. The original object and its defaults stay put."""
        clone = Parameters.__new__(Parameters)
        clone._constraints = self._constraints
        clone._specs = dict(self._specs)
        clone._values = dict(self._values)
        clone._overrides = {}
        clone._errors = []
        for key, value in overrides.items():
            spec = self._specs.get(key)
            if spec is None:
                names = ", ".join(self.keys()) or "(none)"
                clone._errors.append(f"'{key}' is not a parameter of this design. Defined parameters: {names}.")
                continue
            if spec.computed:
                related = ", ".join(spec.constraints) if spec.constraints else "the editable inputs"
                clone._errors.append(
                    f"{spec.display_name} is computed from the model and cannot be edited. Change {related} instead."
                )
                continue
            if not spec.editable:
                clone._errors.append(f"{spec.display_name} is not editable.")
                continue
            coerced, error = _coerce(spec, value)
            if error:
                clone._errors.append(error)
                continue
            clone._values[key] = coerced
            if coerced != spec.default:
                clone._overrides[key] = coerced
        return clone

    def validation_errors(self) -> list[str]:
        return list(self._errors) + _range_and_constraint_errors(self)

    def _check_known_constraints(self) -> None:
        known = {item.name for item in self._constraints}
        for spec in self._specs.values():
            for name in spec.constraints:
                if name not in known:
                    raise ValueError(f"{spec.display_name} lists constraint '{name}', but that constraint is not defined.")


def _store_default(spec: Parameter) -> tuple[Any, str | None]:
    if spec.kind == "number" and isinstance(spec.default, bool):
        return spec.default, "the default must be a number, not a boolean."
    if spec.kind == "number" and not isinstance(spec.default, (int, float)):
        return spec.default, "the default must be a number."
    if spec.kind == "number":
        number = float(spec.default)
        if spec.minimum is not None and number < spec.minimum:
            return number, f"the default {number:g} is below the minimum {spec.minimum:g}."
        if spec.maximum is not None and number > spec.maximum:
            return number, f"the default {number:g} is above the maximum {spec.maximum:g}."
        if spec.increment is not None and not _on_increment(number, spec):
            return number, f"the default {number:g} is not on the {spec.increment:g} increment."
        return number, None
    if spec.kind == "boolean":
        if not isinstance(spec.default, bool):
            return spec.default, "the default must be true or false."
        return spec.default, None
    if spec.kind == "enum" and spec.default not in spec.choices:
        return spec.default, f"the default must be one of {list(spec.choices)}."
    return spec.default, None


def _label(spec: Parameter) -> str:
    if spec.units:
        return f"{spec.display_name} ({spec.units})"
    return spec.display_name


def _coerce(spec: Parameter, value: Any) -> tuple[Any, str | None]:
    label = _label(spec)
    if spec.kind == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return value, f"{label} must be a number. {value!r} is not a number."
        return float(value), None
    if spec.kind == "boolean":
        if not isinstance(value, bool):
            return value, f"{label} must be true or false. {value!r} is not a boolean."
        return value, None
    if spec.kind == "enum":
        if value not in spec.choices:
            choices = ", ".join(repr(item) for item in spec.choices)
            return value, f"{label} must be one of {choices}. {value!r} is not one of them."
        return value, None
    if not isinstance(value, str):
        return value, f"{label} must be text. {value!r} is not text."
    return value, None


def _on_increment(value: float, spec: Parameter) -> bool:
    if spec.increment is None:
        return True
    origin = spec.default if spec.minimum is None else spec.minimum
    steps = (float(value) - float(origin)) / spec.increment
    return abs(steps - round(steps)) <= 1e-6


def _range_and_constraint_errors(params: Parameters) -> list[str]:
    errors: list[str] = []
    for name, spec in params._specs.items():
        value = params._values[name]
        if spec.kind != "number" or isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        label = _label(spec)
        if spec.minimum is not None and value < spec.minimum:
            errors.append(f"{label} must be at least {spec.minimum:g}. {value:g} is below that.")
        if spec.maximum is not None and value > spec.maximum:
            errors.append(f"{label} must be at most {spec.maximum:g}. {value:g} is above that.")
        if spec.increment is not None and not _on_increment(float(value), spec):
            origin = spec.default if spec.minimum is None else spec.minimum
            errors.append(
                f"{label} moves in steps of {spec.increment:g} from {origin:g}. {value:g} is not on that grid."
            )
    known = {item.name for item in params._constraints}
    for spec in params._specs.values():
        for constraint_name in spec.constraints:
            if constraint_name not in known:
                errors.append(f"{spec.display_name} lists constraint '{constraint_name}', but that constraint is not defined.")
    values = params.as_dict()
    for constraint in params._constraints:
        try:
            problem = constraint.check(values)
        except Exception as exc:
            errors.append(f"Constraint '{constraint.name}' could not be evaluated ({exc.__class__.__name__}).")
            continue
        if problem:
            errors.append(str(problem))
    return errors


def _spec_dict(spec: Parameter) -> dict[str, Any]:
    return {
        "name": spec.name,
        "display_name": spec.display_name,
        "description": spec.description,
        "units": spec.units,
        "default": spec.default if not isinstance(spec.default, float) else spec.default,
        "minimum": spec.minimum,
        "maximum": spec.maximum,
        "increment": spec.increment,
        "kind": spec.kind,
        "editable": spec.editable,
        "computed": spec.computed,
        "choices": list(spec.choices),
        "group": spec.group,
        "constraints": list(spec.constraints),
        "inferred": spec.inferred,
    }


def overrides_path(project: Path) -> Path:
    return project / OVERRIDE_FILENAME


def read_override_document(project: Path) -> dict[str, Any] | None:
    path = overrides_path(project)
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("overrides", {}), dict):
        raise ParameterError(["parameter_overrides.json must be an object with an overrides object."])
    return data


def read_override_values(project: Path) -> dict[str, Any]:
    document = read_override_document(project)
    if not document:
        return {}
    return dict(document.get("overrides") or {})


def merge_overrides(
    stored: dict[str, Any],
    updates: dict[str, Any] | None = None,
    reset: tuple[str, ...] | list[str] = (),
) -> dict[str, Any]:
    merged = dict(stored)
    for name in reset:
        merged.pop(name, None)
    merged.update(dict(updates or {}))
    return merged


def _atomic_write(path: Path, body: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        handle.write(json.dumps(body, indent=2))
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def write_override_document(project: Path, overrides: dict[str, Any], *, revision: str | None, source_sha256: str) -> None:
    _atomic_write(
        overrides_path(project),
        {
            "schema_version": 1,
            "revision": revision,
            "overrides": overrides,
            "source_sha256": source_sha256,
            "inference": "not_used",
        },
    )


def _restore_override_text(project: Path, previous: str | None) -> None:
    path = overrides_path(project)
    if previous is None:
        path.unlink(missing_ok=True)
        return
    path.write_text(previous, encoding="utf-8")


def commit_parameter_overrides(
    project: Path,
    updates: dict[str, Any] | None = None,
    *,
    reset: tuple[str, ...] | list[str] = (),
    quality: str = "final",
    cancel_event: Any = None,
    replace: bool = False,
) -> dict[str, Any]:
    """Validate ``updates``, store them, and publish a rebuild. The design source is not edited.

    A failed build puts the previous override file back. Generative inference is not called.
    """
    from studio.pipeline import build_project, load_parameters

    params = load_parameters(project)
    base = {} if replace else read_override_values(project)
    merged = merge_overrides(base, updates, reset)
    preview = params.with_overrides(merged)
    errors = preview.validation_errors()
    if errors:
        return {
            "status": "invalid",
            "errors": errors,
            "message": errors[0],
            "published": False,
            "source_unchanged": True,
            "inference": "not_used",
        }
    source = project / "src" / "design.py"
    source_bytes = source.read_bytes() if source.is_file() else b""
    path = overrides_path(project)
    previous = path.read_text(encoding="utf-8") if path.is_file() else None
    accepted = preview.override_map()
    source_sha = file_sha256(source) if source.is_file() else ""
    write_override_document(project, accepted, revision=None, source_sha256=source_sha)
    try:
        built = build_project(project, quality=quality, force=True, cancel_event=cancel_event)
    except Exception:
        _restore_override_text(project, previous)
        raise
    if built.get("result") != "pass":
        _restore_override_text(project, previous)
        return {
            "status": "failed",
            "published": False,
            "source_unchanged": source.read_bytes() == source_bytes if source.is_file() else previous is None,
            "readiness": built.get("readiness"),
            "message": f"Rebuilding with the edited parameters failed validation ({built.get('readiness')}). Previous overrides restored.",
            "inference": "not_used",
        }
    revision = str(built.get("revision") or "")
    write_override_document(project, accepted, revision=revision or None, source_sha256=source_sha)
    archived = project / "archive" / revision / OVERRIDE_FILENAME
    if revision and archived.parent.is_dir():
        write_override_document(project, accepted, revision=revision, source_sha256=source_sha)
        archived.write_text(overrides_path(project).read_text(encoding="utf-8"), encoding="utf-8")
    from studio.manifest import update_manifest

    if (project / "project.json").is_file() and revision:
        update_manifest(project, {"parameter_revision": revision, "parameter_overrides": accepted})
    return {
        "status": "completed",
        "published": True,
        "revision": revision,
        "overrides": accepted,
        "source_unchanged": source.is_file() and source.read_bytes() == source_bytes,
        "readiness": built.get("readiness"),
        "inference": "not_used",
        "build": {key: value for key, value in built.items() if key != "report"},
    }


def preview_parameter_overrides(
    project: Path,
    updates: dict[str, Any] | None = None,
    *,
    reset: tuple[str, ...] | list[str] = (),
    quality: str = "draft",
) -> dict[str, Any]:
    """Build the edited parameters into the preview cache without touching published files."""
    from studio.exporting import export_all
    from studio.pipeline import QUALITY, QUALITY_ALIASES, load_design, load_parameters

    source = project / "src" / "design.py"
    source_bytes = source.read_bytes() if source.is_file() else b""
    published_stl = project / "exports" / "stl"
    published_before = {path.name: path.read_bytes() for path in published_stl.glob("*.stl")} if published_stl.is_dir() else {}
    params = load_parameters(project)
    merged = merge_overrides(read_override_values(project), updates, reset)
    checked = params.with_overrides(merged)
    errors = checked.validation_errors()
    if errors:
        return {
            "status": "invalid",
            "errors": errors,
            "message": errors[0],
            "published": False,
            "source_unchanged": True,
            "inference": "not_used",
        }
    mode = QUALITY_ALIASES.get(quality, quality)
    if mode not in QUALITY:
        raise ValueError(f"Quality must be one of: {', '.join(QUALITY)}.")
    settings = QUALITY[mode]
    design, _warnings = load_design(project, overrides=checked.override_map())
    destination = project / ".cache" / "parameter_preview"
    if destination.exists():
        import shutil

        shutil.rmtree(destination)
    stl_paths = export_all(design, destination, linear=settings["linear"], angular=settings["angular"])
    unchanged = (not source.is_file()) or source.read_bytes() == source_bytes
    published_after = {path.name: path.read_bytes() for path in published_stl.glob("*.stl")} if published_stl.is_dir() else {}
    if published_after != published_before or not unchanged:
        raise RuntimeError("Parameter preview changed the accepted design source or published STL.")
    return {
        "status": "preview",
        "published": False,
        "source_unchanged": True,
        "inference": "not_used",
        "parameters": design.parameters,
        "overrides": checked.override_map(),
        "stl": {name: str(path) for name, path in stl_paths.items()},
        "preview_dir": str(destination),
        "schema": design.parameter_schema,
    }
