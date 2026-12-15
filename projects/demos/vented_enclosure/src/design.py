"""Rounded electronics enclosure with hexagonal ventilation, internal PCB standoffs, and removable lid."""

from __future__ import annotations

import build123d as bd

from components.features import hex_vent_cutters, mounting_boss
from studio.design import Component, Design, Parameters
from studio.geometry import bottom_outer_chamfer, rounded_box

WARNINGS: list[str] = []

params = Parameters(
    length=110.0,
    width=76.0,
    height=34.0,
    wall=2.4,
    corner_radius=8.0,
    lid_height=5.0,
    clearance=0.25,
    pcb_dx=80.0,
    pcb_dy=50.0,
    standoff_height=8.0,
    bottom_chamfer=0.4,
)


def build(p: Parameters) -> Design:
    WARNINGS.clear()
    outer = rounded_box(p.length, p.width, p.height, p.corner_radius, WARNINGS, "outer")
    cavity = bd.Pos(0, 0, p.wall) * rounded_box(
        p.length - 2 * p.wall,
        p.width - 2 * p.wall,
        p.height - p.wall + 1.0,
        max(p.corner_radius - p.wall, 2.0),
        WARNINGS,
        "cavity",
    )
    body = outer - cavity

    # Four internal PCB mounting standoffs
    for sx in (-p.pcb_dx / 2.0, p.pcb_dx / 2.0):
        for sy in (-p.pcb_dy / 2.0, p.pcb_dy / 2.0):
            boss = bd.Pos(sx, sy, p.wall - 0.1) * mounting_boss(7.0, p.standoff_height, 2.8, hole_depth=6.0)
            body = body + boss

    # USB / cable port cutout on the -X wall
    port_cut = bd.Pos(-p.length / 2.0, 0, p.wall + p.standoff_height + 3.0) * bd.Box(p.wall * 3.0, 16.0, 10.0)
    body = bottom_outer_chamfer(body - port_cut, p.bottom_chamfer, WARNINGS, "body")

    # Seat the lid in its assembled position atop the enclosure rim (lip drops into cavity with clearance)
    lid_top = bd.Pos(0, 0, p.height) * rounded_box(p.length, p.width, p.lid_height * 0.55, p.corner_radius, WARNINGS, "lid_top")
    lip_l = p.length - 2 * p.wall - 2 * p.clearance
    lip_w = p.width - 2 * p.wall - 2 * p.clearance
    lip = bd.Pos(0, 0, p.height - p.lid_height * 0.45) * rounded_box(
        lip_l, lip_w, p.lid_height * 0.45 + 0.1, max(p.corner_radius - p.wall - p.clearance, 1.5), WARNINGS, "lid_lip"
    )
    lid = lid_top + lip
    vents = hex_vent_cutters(
        p.length * 0.62,
        p.width * 0.58,
        p.lid_height + 2.0,
        hex_radius=3.4,
        web_thickness=2.2,
        z_base=p.height - p.lid_height * 0.5 - 0.5,
    )
    lid = lid - vents

    b_box = body.bounding_box()
    l_box = lid.bounding_box()
    return Design(
        name="vented_enclosure",
        description="Electronics enclosure with hexagonal lid ventilation, internal PCB standoffs, and side port.",
        parts=[
            Component(name="body", shape=body, material="petg", color="#3A506B", expected_size_mm=(b_box.size.X, b_box.size.Y, b_box.size.Z)),
            Component(name="lid", shape=lid, material="petg", color="#5BC0BE", expected_size_mm=(l_box.size.X, l_box.size.Y, l_box.size.Z)),
        ],
        exploded_mm={"body": (0, 0, 0), "lid": (0, 0, p.height + 18.0)},
        print_orientation="Print body base-down and lid top-down on the PEI plate.",
        recommended_material="petg",
        parameters=p.as_dict(),
    )
