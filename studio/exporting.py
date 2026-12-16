"""STEP, STL, and 3MF writers. Units are millimeters."""

from __future__ import annotations

from pathlib import Path

import build123d as bd

from studio.design import Component, Design
from studio.geometry import paint


def export_component_stl(part: Component, path: Path, linear: float, angular: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    paint(part.shape, part.name, part.color)
    ok = bd.export_stl(part.shape, path, tolerance=linear, angular_tolerance=angular)
    if not ok or not path.is_file():
        raise RuntimeError(f"STL export failed for {part.name}: {path}")


def export_step(design: Design, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    shapes = []
    for part in design.parts:
        paint(part.shape, part.name, part.color)
        shapes.append(part.shape)
    compound = shapes[0] if len(shapes) == 1 else bd.Compound(children=shapes)
    compound.label = design.name
    ok = bd.export_step(compound, path)
    if not ok or not path.is_file():
        raise RuntimeError(f"STEP export failed: {path}")


def export_3mf(design: Design, path: Path, linear: float, angular: float) -> None:
    """One 3MF object per printable part so Bambu Studio can assign nozzles."""
    path.parent.mkdir(parents=True, exist_ok=True)
    mesher = bd.Mesher(unit=bd.Unit.MM)
    printable = design.printable_parts()
    if not printable:
        raise RuntimeError(f"{design.name} has no printable parts to write as 3MF.")
    for part in printable:
        shape = part.shape
        if any(abs(a) > 1e-6 for a in getattr(part, "print_rotation_deg", (0.0, 0.0, 0.0))):
            shape = bd.Rot(*part.print_rotation_deg) * shape
            bb = shape.bounding_box()
            shape = bd.Pos(0, 0, -bb.min.Z) * shape
        paint(shape, part.name, part.color)
        mesher.add_shape(
            shape,
            linear_deflection=linear,
            angular_deflection=angular,
            part_number=part.name,
        )
    mesher.add_meta_data(
        name_space="studio",
        name="design",
        value=design.name,
        metadata_type="str",
        must_preserve=False,
    )
    mesher.write(path)
    if not path.is_file():
        raise RuntimeError(f"3MF export failed: {path}")


def export_all(
    design: Design,
    project: Path,
    *,
    linear: float,
    angular: float,
) -> dict[str, Path]:
    stl_dir = project / "exports" / "stl"
    step_path = project / "exports" / "step" / f"{design.name}.step"
    threemf_path = project / "exports" / "3mf" / f"{design.name}.3mf"
    stl_paths: dict[str, Path] = {}
    for part in design.printable_parts():
        path = stl_dir / f"{part.name}.stl"
        export_component_stl(part, path, linear, angular)
        stl_paths[part.name] = path
    export_step(design, step_path)
    export_3mf(design, threemf_path, linear, angular)
    return stl_paths
