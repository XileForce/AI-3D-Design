"""Reusable solids and engineering features. All arguments are millimeters."""

from __future__ import annotations

import math

import build123d as bd

from studio.geometry import bottom_outer_chamfer, cut_vertical_holes, rounded_box


def rounded_block(
    length: float,
    width: float,
    height: float,
    corner_radius: float,
    warnings: list[str],
    what: str = "block",
) -> bd.Shape:
    return rounded_box(length, width, height, corner_radius, warnings, what)


def bottom_chamfer(shape: bd.Shape, length: float, warnings: list[str], what: str) -> bd.Shape:
    return bottom_outer_chamfer(shape, length, warnings, what)


def drill_vertical(shape: bd.Shape, diameter: float, centers: list[tuple[float, float]]) -> bd.Shape:
    return cut_vertical_holes(shape, diameter, centers)


def mounting_boss(
    outer_diameter: float,
    height: float,
    hole_diameter: float,
    *,
    hole_depth: float | None = None,
) -> bd.Shape:
    """Cylindrical standoff boss centered at XY=(0, 0), sitting on Z=0 with a top pilot hole."""
    boss = bd.Cylinder(radius=outer_diameter / 2.0, height=height, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    depth = height if hole_depth is None else min(height, hole_depth)
    if hole_diameter > 0 and depth > 0:
        bore = bd.Pos(0, 0, height - depth) * bd.Cylinder(
            radius=hole_diameter / 2.0,
            height=depth + 0.1,
            align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
        )
        boss = boss - bore
    return boss


def reinforcing_gusset(length: float, height: float, thickness: float) -> bd.Shape:
    """Right-triangular structural rib sitting on Z=0, extending along +X and +Z."""
    pts = [(0.0, 0.0), (length, 0.0), (0.0, height)]
    with bd.BuildPart() as part:
        with bd.BuildSketch(bd.Plane.XZ):
            with bd.BuildLine():
                bd.Polyline(*pts, close=True)
            bd.make_face()
        bd.extrude(amount=thickness / 2.0, both=True)
    return part.part


def hex_vent_cutters(
    span_x: float,
    span_y: float,
    cut_depth: float,
    *,
    hex_radius: float = 3.2,
    web_thickness: float = 2.0,
    z_base: float = -0.1,
) -> bd.Shape:
    """Array of hexagonal prisms for cutting clean ventilation patterns."""
    pitch_x = hex_radius * math.sqrt(3.0) + web_thickness
    pitch_y = hex_radius * 1.5 + web_thickness * 0.866
    cols = max(1, int(span_x / pitch_x))
    rows = max(1, int(span_y / pitch_y))
    solids: list[bd.Shape] = []
    start_x = -(cols - 1) * pitch_x / 2.0
    start_y = -(rows - 1) * pitch_y / 2.0
    for r in range(rows):
        offset_x = (pitch_x / 2.0) if (r % 2 == 1) else 0.0
        for c in range(cols):
            cx = start_x + c * pitch_x + offset_x
            cy = start_y + r * pitch_y
            if abs(cx) + hex_radius <= span_x / 2.0 and abs(cy) + hex_radius <= span_y / 2.0:
                with bd.BuildPart() as p:
                    with bd.BuildSketch(bd.Plane.XY.offset(z_base)):
                        with bd.Locations((cx, cy)):
                            bd.RegularPolygon(radius=hex_radius, side_count=6)
                    bd.extrude(amount=cut_depth)
                solids.append(p.part)
    if not solids:
        return bd.Box(0.1, 0.1, 0.1)
    result = solids[0]
    for s in solids[1:]:
        result = result + s
    return result
