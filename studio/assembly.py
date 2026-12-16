"""Multipart assembly helpers, component-level revisions, and manufacturing packages."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
from typing import Any

from studio.design import Component, Design
from studio.exporting import export_component_stl
from studio.fingerprint import file_sha256
from studio.geometry import bounding_size, manufacturing_shape
from studio.paths import workspace_root


def load_component_module(project: Path, relative_path: str) -> Any:
    """Load an independent component module from ``project / relative_path``."""
    root = str(workspace_root())
    import sys

    if root not in sys.path:
        sys.path.insert(0, root)
    module_path = (project / relative_path).resolve()
    project_root = project.resolve()
    try:
        module_path.relative_to(project_root)
    except ValueError as exc:
        raise ValueError(f"Component module must stay inside {project}: {relative_path}") from exc
    if not module_path.is_file():
        raise FileNotFoundError(f"Component module not found: {module_path}")
    spec = importlib.util.spec_from_file_location(f"component_{project.name}_{module_path.stem}", module_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load component module {module_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _part_fingerprint(project: Path, part: Component, stl_path: Path | None) -> str:
    digest = hashlib.sha256()
    digest.update(part.component_id.encode("utf-8"))
    digest.update(b"\0")
    digest.update(part.material.encode("utf-8"))
    digest.update(part.color.encode("utf-8"))
    digest.update(repr(tuple(part.print_rotation_deg)).encode("utf-8"))
    if part.source_module:
        src = (project / part.source_module).resolve()
        if src.is_file():
            digest.update(src.read_bytes())
    if stl_path is not None and stl_path.is_file():
        digest.update(file_sha256(stl_path).encode("utf-8"))
    else:
        sx, sy, sz = bounding_size(part.shape)
        digest.update(f"{sx:.4f}:{sy:.4f}:{sz:.4f}:{float(part.shape.volume):.4f}".encode("utf-8"))
    return digest.hexdigest()


def record_component_revisions(
    project: Path,
    design: Design,
    revision: str,
    *,
    stl_paths: dict[str, Path] | None = None,
    previous: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Track revisions per component so unchanged components keep their revision ID."""
    prev = dict(previous or {})
    out: dict[str, Any] = {}
    for part in design.parts:
        stl_path = (stl_paths or {}).get(part.name)
        fp = _part_fingerprint(project, part, stl_path)
        prev_entry = prev.get(part.component_id) if isinstance(prev.get(part.component_id), dict) else {}
        if prev_entry.get("fingerprint") == fp and prev_entry.get("component_revision"):
            comp_rev = str(prev_entry["component_revision"])
        else:
            comp_rev = f"{revision}:{part.component_id}"
        print_size = bounding_size(manufacturing_shape(part))
        out[part.component_id] = {
            "component_id": part.component_id,
            "name": part.name,
            "material": part.material,
            "color": part.color,
            "printable": part.printable,
            "source_module": part.source_module,
            "print_rotation_deg": [float(v) for v in part.print_rotation_deg],
            "printable_size_mm": [round(float(v), 3) for v in print_size],
            "fingerprint": fp,
            "component_revision": comp_rev,
        }
    return out


def export_print_oriented_stls(
    design: Design,
    stl_dir: Path,
    *,
    linear: float,
    angular: float,
) -> dict[str, Path]:
    """Export per-component print-oriented STLs when ``print_rotation_deg`` is non-zero."""
    written: dict[str, Path] = {}
    for part in design.printable_parts():
        if any(abs(float(v)) > 1e-9 for v in part.print_rotation_deg):
            print_part = Component(
                name=f"{part.name}_print",
                shape=manufacturing_shape(part),
                material=part.material,
                color=part.color,
                component_id=part.component_id,
            )
            out_path = stl_dir / f"{part.name}_print.stl"
            export_component_stl(print_part, out_path, linear, angular)
            written[part.name] = out_path
    return written


def write_assembly_manifest(
    project: Path,
    design: Design,
    *,
    assembled_dimensions_mm: list[float] | None,
    printable_dimensions_mm: dict[str, list[float]],
    component_revisions: dict[str, Any],
    artistic_mesh_sha256: str | None = None,
) -> Path:
    """Write ``exports/assembly.json`` describing components, poses, and unverified Bambu assignments."""
    exports_dir = project / "exports"
    exports_dir.mkdir(parents=True, exist_ok=True)
    parts_payload = []
    for part in design.parts:
        parts_payload.append(
            {
                "component_id": part.component_id,
                "name": part.name,
                "material": part.material,
                "color": part.color,
                "role": part.role,
                "printable": part.printable,
                "source_module": part.source_module,
                "assembly_position_mm": [float(v) for v in part.assembly_position_mm],
                "print_rotation_deg": [float(v) for v in part.print_rotation_deg],
                "print_orientation": part.print_orientation,
                "exploded_mm": [float(v) for v in design.exploded_mm.get(part.name, (0.0, 0.0, 0.0))],
                "printable_dimensions_mm": printable_dimensions_mm.get(part.name),
                "component_revision": (component_revisions.get(part.component_id) or {}).get("component_revision"),
            }
        )
    payload = {
        "schema_version": "1.0",
        "design": design.name,
        "assembled_dimensions_mm": assembled_dimensions_mm,
        "printable_dimensions_mm": printable_dimensions_mm,
        "parts": parts_payload,
        "intentional_contacts": [list(pair) for pair in design.intentional_contacts],
        "assembly_instructions": list(design.assembly_instructions),
        "artistic_mesh_sha256": artistic_mesh_sha256,
        "bambu_assignment_verified": False,
        "bambu_assignment_note": (
            "Per-component material and nozzle assignments are design metadata only; "
            "Bambu Studio material/nozzle assignment is not verified without actual Bambu Studio execution."
        ),
    }
    out_path = exports_dir / "assembly.json"
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return out_path
