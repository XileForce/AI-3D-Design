"""Parameter metadata, override validation, preview, and transactional commit."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest
import trimesh

from studio.design import Constraint, Parameter, Parameters
from studio.fingerprint import geometry_fingerprint
from studio.revisions import restore_revision


def _holes_fit(values: dict) -> str | None:
    if values["hole_inset"] * 2 + 8 <= values["width"]:
        return None
    return "hole_inset places the holes past the ends. Increase width or reduce hole_inset."


def _write_box(project: Path) -> None:
    (project / "src").mkdir(parents=True, exist_ok=True)
    (project / "src" / "design.py").write_text(
        """
from studio.design import Component, Constraint, Design, Parameter, Parameters
import build123d as bd

def _holes_fit(values):
    if values["hole_inset"] * 2 + 8 <= values["width"]:
        return None
    return "hole_inset places the holes past the ends. Increase width or reduce hole_inset."

WARNINGS = []
params = Parameters(
    width=Parameter(40, minimum=20, maximum=80, increment=1, display_name="Width", group="Size", description="Outside width"),
    depth=Parameter(20, minimum=10, maximum=60, group="Size"),
    height=Parameter(12, minimum=4, maximum=40, group="Size"),
    hole_inset=Parameter(8, minimum=2, maximum=30, group="Holes", constraints=("holes_fit",), description="Distance from the center to a hole"),
    material=Parameter("pla", kind="enum", choices=("pla", "petg"), display_name="Material", group="Material"),
    vented=Parameter(False, display_name="Vented", group="Material"),
    span=Parameter(40, computed=True, display_name="Span", description="Mirrors width"),
    constraints=(
        Constraint("holes_fit", ("width", "hole_inset"), _holes_fit, description="Holes stay on the part"),
    ),
)

def build(p):
    box = bd.Box(p.width, p.depth, p.height, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    return Design(
        name="param-box",
        description="Parameter override test box",
        parts=[Component(name="body", shape=box, material=p.material, color="#3A7CA5")],
    )
""",
        encoding="utf-8",
    )


def _extent(path: Path) -> tuple[float, float, float]:
    mesh = trimesh.load(path, force="mesh")
    return tuple(float(value) for value in mesh.bounding_box.extents)


def test_metadata_covers_kinds_bounds_and_groups() -> None:
    params = Parameters(
        width=Parameter(40, minimum=20, maximum=80, increment=1, display_name="Width", group="Size", constraints=("holes_fit",)),
        hole_inset=Parameter(8, minimum=2, maximum=30, group="Holes", constraints=("holes_fit",)),
        material=Parameter("pla", kind="enum", choices=("pla", "petg"), group="Material"),
        vented=Parameter(False, display_name="Vented", group="Material"),
        span=Parameter(40, computed=True, display_name="Span"),
        constraints=(Constraint("holes_fit", ("width", "hole_inset"), _holes_fit),),
    )
    schema = params.schema()
    width = next(item for item in schema["parameters"] if item["name"] == "width")
    assert width["units"] == "mm"
    assert width["minimum"] == 20
    assert width["increment"] == 1
    assert width["editable"] is True
    assert width["computed"] is False
    assert width["group"] == "Size"
    assert width["constraints"] == ["holes_fit"]
    span = next(item for item in schema["parameters"] if item["name"] == "span")
    assert span["computed"] is True and span["editable"] is False
    material = next(item for item in schema["parameters"] if item["name"] == "material")
    assert material["kind"] == "enum" and material["choices"] == ["pla", "petg"]
    assert next(item for item in schema["parameters"] if item["name"] == "vented")["kind"] == "boolean"
    assert {group["name"] for group in schema["groups"]} == {"Size", "Holes", "Material", None}
    raw = Parameters(length_mm=80, width_mm=40)
    inferred = next(item for item in raw.schema()["parameters"] if item["name"] == "length_mm")
    assert inferred["inferred"] is True
    assert inferred["kind"] == "number"
    assert inferred["units"] == "mm"
    assert raw.length_mm == 80.0


def test_invalid_combinations_explain_the_problem_before_build(tmp_path: Path) -> None:
    from studio.parameters import commit_parameter_overrides, preview_parameter_overrides

    project = tmp_path / "box"
    _write_box(project)
    with patch("studio.pipeline.build_project") as build:
        below = commit_parameter_overrides(project, {"width": 10})
        off_grid = commit_parameter_overrides(project, {"width": 20.5})
        material = commit_parameter_overrides(project, {"material": "abs"})
        computed = commit_parameter_overrides(project, {"span": 55})
        holes = commit_parameter_overrides(project, {"hole_inset": 20})
        assert build.call_count == 0
    assert "at least 20" in below["message"]
    assert "steps" in off_grid["message"]
    assert "pla" in material["message"] and "petg" in material["message"]
    assert "computed" in computed["message"]
    assert "past the ends" in holes["message"]
    assert all(item["published"] is False for item in (below, off_grid, material, computed, holes))
    preview = preview_parameter_overrides(project, {"hole_inset": 20})
    assert preview["status"] == "invalid"
    assert not (project / "parameter_overrides.json").exists()
    assert not (project / "exports").exists()


def test_preview_changes_geometry_without_publishing(tmp_path: Path) -> None:
    from studio.parameters import preview_parameter_overrides
    from studio.pipeline import build_project

    project = tmp_path / "box"
    _write_box(project)
    build_project(project, quality="draft", force=True)
    source = (project / "src" / "design.py").read_bytes()
    published = (project / "exports" / "stl" / "body.stl").read_bytes()
    preview = preview_parameter_overrides(project, {"width": 60})
    assert preview["status"] == "preview"
    assert preview["published"] is False
    assert preview["inference"] == "not_used"
    assert _extent(Path(preview["stl"]["body"]))[0] == pytest.approx(60, abs=0.3)
    assert (project / "src" / "design.py").read_bytes() == source
    assert (project / "exports" / "stl" / "body.stl").read_bytes() == published
    assert not (project / "parameter_overrides.json").exists()


def test_commit_publishes_override_and_restores_it_with_the_revision(tmp_path: Path) -> None:
    from studio.parameters import commit_parameter_overrides
    from studio.pipeline import build_project, load_design

    project = tmp_path / "box"
    _write_box(project)
    build_project(project, quality="draft", force=True)
    source = (project / "src" / "design.py").read_bytes()
    first = _extent(project / "exports" / "stl" / "body.stl")
    committed = commit_parameter_overrides(project, {"width": 60}, quality="draft")
    assert committed["status"] == "completed"
    assert committed["published"] is True
    assert committed["source_unchanged"] is True
    assert committed["inference"] == "not_used"
    assert (project / "src" / "design.py").read_bytes() == source
    assert _extent(project / "exports" / "stl" / "body.stl")[0] == pytest.approx(60, abs=0.3)
    assert _extent(project / "exports" / "stl" / "body.stl")[0] != pytest.approx(first[0], abs=0.3)
    document = json.loads((project / "parameter_overrides.json").read_text(encoding="utf-8"))
    assert document["overrides"]["width"] == 60.0
    assert document["revision"]
    design, _warnings = load_design(project)
    assert design.parameters["width"] == 60.0
    revision = document["revision"]
    assert (project / "archive" / revision / "parameter_overrides.json").is_file()

    (project / "parameter_overrides.json").write_text(
        json.dumps({"schema_version": 1, "revision": "scratch", "overrides": {"width": 30}}),
        encoding="utf-8",
    )
    restore_revision(project, revision)
    restored = json.loads((project / "parameter_overrides.json").read_text(encoding="utf-8"))
    assert restored["overrides"]["width"] == 60.0


def test_failed_commit_restores_the_previous_override_file(tmp_path: Path) -> None:
    from studio.parameters import commit_parameter_overrides, write_override_document

    project = tmp_path / "box"
    _write_box(project)
    write_override_document(project, {"width": 50}, revision="older", source_sha256="abc")
    previous = (project / "parameter_overrides.json").read_text(encoding="utf-8")

    def _fail(project_path, **_kwargs):
        current = json.loads((project_path / "parameter_overrides.json").read_text(encoding="utf-8"))
        assert current["overrides"]["width"] == 70.0
        return {"result": "fail", "readiness": "VALIDATION_FAILED"}

    with patch("studio.pipeline.build_project", side_effect=_fail):
        failed = commit_parameter_overrides(project, {"width": 70}, quality="draft")
    assert failed["status"] == "failed"
    assert failed["published"] is False
    assert (project / "parameter_overrides.json").read_text(encoding="utf-8") == previous
    assert (project / "src" / "design.py").read_text(encoding="utf-8").count("width=Parameter(40") == 1


def test_override_values_change_the_geometry_fingerprint(tmp_path: Path) -> None:
    project = tmp_path / "box"
    (project / "src").mkdir(parents=True)
    (project / "src" / "design.py").write_text("params = None\n", encoding="utf-8")
    settings = {"linear": 0.08, "angular": 0.3, "samples": 10}
    before = geometry_fingerprint(project, "draft", settings)
    (project / "parameter_overrides.json").write_text(
        json.dumps({"revision": None, "overrides": {"width": 60}}),
        encoding="utf-8",
    )
    after = geometry_fingerprint(project, "draft", settings)
    (project / "parameter_overrides.json").write_text(
        json.dumps({"revision": "later", "overrides": {"width": 60}}),
        encoding="utf-8",
    )
    stamped = geometry_fingerprint(project, "draft", settings)
    assert before != after
    assert after == stamped
