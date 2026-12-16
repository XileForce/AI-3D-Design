"""Multi-part sliding dovetail rail and carriage assembly with explicit 0.25 mm sliding clearance."""

from __future__ import annotations

import build123d as bd

from studio.design import Component, Design, Parameters
from studio.geometry import bottom_outer_chamfer, cut_vertical_holes, rounded_box

WARNINGS: list[str] = []

params = Parameters(
    rail_length=110.0,
    rail_width=44.0,
    rail_base_height=6.0,
    dovetail_height=10.0,
    dovetail_top_width=24.0,
    dovetail_bottom_width=16.0,
    carriage_length=42.0,
    carriage_width=52.0,
    carriage_height=18.0,
    clearance=0.25,
    mount_hole_d=4.4,
    bottom_chamfer=0.4,
)


def _dovetail_prism(length: float, bottom_w: float, top_w: float, height: float) -> bd.Shape:
    pts = [
        (-bottom_w / 2.0, 0.0),
        (bottom_w / 2.0, 0.0),
        (top_w / 2.0, height),
        (-top_w / 2.0, height),
    ]
    with bd.BuildPart() as part:
        with bd.BuildSketch(bd.Plane.YZ):
            with bd.BuildLine():
                bd.Polyline(*pts, close=True)
            bd.make_face()
        bd.extrude(amount=length / 2.0, both=True)
    return part.part


def build(p: Parameters) -> Design:
    WARNINGS.clear()
    base = rounded_box(p.rail_length, p.rail_width, p.rail_base_height, 5.0, WARNINGS, "rail_base")
    tail = bd.Pos(0, 0, p.rail_base_height - 0.1) * _dovetail_prism(
        p.rail_length - 4.0, p.dovetail_bottom_width, p.dovetail_top_width, p.dovetail_height + 0.1
    )
    rail = base + tail
    hx = p.rail_length * 0.38
    hy = p.rail_width * 0.34
    rail = cut_vertical_holes(rail, p.mount_hole_d, [(-hx, -hy), (-hx, hy), (hx, -hy), (hx, hy)])
    rail = bottom_outer_chamfer(rail, p.bottom_chamfer, WARNINGS, "rail")

    # Sliding carriage seated on rail_base_height + clearance around the dovetail profile
    z_car = p.rail_base_height + p.clearance
    carriage_block = bd.Pos(0, 0, z_car) * rounded_box(p.carriage_length, p.carriage_width, p.carriage_height, 5.0, WARNINGS, "carriage")
    slot = bd.Pos(0, 0, z_car - 0.2) * _dovetail_prism(
        p.carriage_length + 4.0,
        p.dovetail_bottom_width + 2 * p.clearance,
        p.dovetail_top_width + 2 * p.clearance,
        p.dovetail_height + p.clearance,
    )
    carriage = carriage_block - slot

    return Design(
        name="sliding_dovetail_clamp",
        description="Sliding dovetail rail and carriage assembly with 0.25 mm per-side clearance.",
        parts=[
            Component(
                name="rail",
                shape=rail,
                material="petg",
                color="#4A6B82",
                expected_size_mm=(p.rail_length, p.rail_width, p.rail_base_height + p.dovetail_height),
            ),
            Component(
                name="carriage",
                shape=carriage,
                material="petg",
                color="#D9822B",
                expected_size_mm=(p.carriage_length, p.carriage_width, p.carriage_height),
            ),
        ],
        exploded_mm={"rail": (0, 0, 0), "carriage": (0, 0, 26.0)},
        print_orientation="Print rail and carriage both flat on Z=0 along the X axis.",
        recommended_material="petg",
        parameters=p.as_dict(),
    )
