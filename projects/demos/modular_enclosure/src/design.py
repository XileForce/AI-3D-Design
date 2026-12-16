"""Modular electronics enclosure with removable lid, PCB heat-set bosses, connector cutout, and hex vents."""

from __future__ import annotations

import build123d as bd

from components.features import hex_vent_cutters
from components.library import heat_set_insert_boss, removable_enclosure_lid
from studio.design import Component, Constraint, Design, Parameter, Parameters
from studio.functional import HoleRequirement, InterfaceClearance, SocketRequirement
from studio.geometry import bottom_outer_chamfer, rounded_box

WARNINGS: list[str] = []


def _pcb_fits(v: dict) -> str | None:
    if v["pcb_dx"] + 16 <= v["length"] - 2 * v["wall"] and v["pcb_dy"] + 16 <= v["width"] - 2 * v["wall"]:
        return None
    return "PCB standoff spacing exceeds internal enclosure cavity."


params = Parameters(
    length=Parameter(116.0, minimum=70.0, maximum=220.0, increment=2.0, display_name="Length", group="Size", constraints=("pcb_fits",)),
    width=Parameter(84.0, minimum=50.0, maximum=180.0, increment=2.0, display_name="Width", group="Size", constraints=("pcb_fits",)),
    height=Parameter(38.0, minimum=22.0, maximum=90.0, increment=1.0, display_name="Height", group="Size"),
    wall=Parameter(2.4, minimum=1.6, maximum=5.0, increment=0.4, display_name="Wall Thickness", group="Size", constraints=("pcb_fits",)),
    corner_radius=Parameter(6.0, minimum=2.0, maximum=16.0, increment=1.0, display_name="Corner Radius", group="Advanced"),
    lid_thickness=Parameter(2.4, minimum=1.6, maximum=5.0, increment=0.4, display_name="Lid Thickness", group="Lid"),
    lip_height=Parameter(4.0, minimum=2.0, maximum=8.0, increment=0.5, display_name="Lid Lip Height", group="Lid"),
    clearance=Parameter(0.25, minimum=0.1, maximum=0.6, increment=0.05, display_name="Lid Clearance", group="Lid"),
    pcb_dx=Parameter(80.0, minimum=30.0, maximum=180.0, increment=2.0, display_name="PCB Standoff X", group="PCB", constraints=("pcb_fits",)),
    pcb_dy=Parameter(52.0, minimum=20.0, maximum=140.0, increment=2.0, display_name="PCB Standoff Y", group="PCB", constraints=("pcb_fits",)),
    insert_hole_d=Parameter(4.0, minimum=2.5, maximum=6.0, increment=0.1, display_name="Insert Hole Dia", group="PCB"),
    insert_length=Parameter(5.0, minimum=3.0, maximum=10.0, increment=0.5, display_name="Insert Length", group="PCB"),
    standoff_floor=Parameter(1.6, minimum=1.2, maximum=4.0, increment=0.2, display_name="Standoff Floor", group="Advanced"),
    port_width=Parameter(18.0, minimum=8.0, maximum=40.0, increment=1.0, display_name="Connector Width", group="Port"),
    port_height=Parameter(10.0, minimum=5.0, maximum=20.0, increment=1.0, display_name="Connector Height", group="Port"),
    bottom_chamfer=Parameter(0.4, minimum=0.0, maximum=1.0, increment=0.1, display_name="Bottom Chamfer", group="Advanced"),
    constraints=(Constraint("pcb_fits", ("length", "width", "wall", "pcb_dx", "pcb_dy"), _pcb_fits),),
)


def build(p: Parameters) -> Design:
    WARNINGS.clear()
    opening_l = p.length - 2.0 * p.wall
    opening_w = p.width - 2.0 * p.wall
    outer = rounded_box(p.length, p.width, p.height, p.corner_radius, WARNINGS, "enclosure_outer")
    cavity = bd.Pos(0, 0, p.wall) * rounded_box(
        opening_l,
        opening_w,
        p.height - p.wall + 1.0,
        max(p.corner_radius - p.wall, 1.6),
        WARNINGS,
        "enclosure_cavity",
    )
    body = outer - cavity

    boss_feat = heat_set_insert_boss(
        insert_hole_diameter=p.insert_hole_d,
        insert_length=p.insert_length,
        wall_thickness=p.wall,
        floor_thickness=p.standoff_floor,
    )
    boss_z = p.wall - 0.1
    standoff_coords = [(-p.pcb_dx / 2.0, -p.pcb_dy / 2.0), (p.pcb_dx / 2.0, -p.pcb_dy / 2.0), (-p.pcb_dx / 2.0, p.pcb_dy / 2.0), (p.pcb_dx / 2.0, p.pcb_dy / 2.0)]
    for sx, sy in standoff_coords:
        body = body + (bd.Pos(sx, sy, boss_z) * boss_feat.shape)

    port_z = p.wall + p.insert_length + p.standoff_floor + 2.0
    port_cut = bd.Pos(-p.length / 2.0, 0.0, port_z + p.port_height / 2.0) * bd.Box(p.wall * 3.0, p.port_width, p.port_height)
    body = bottom_outer_chamfer(body - port_cut, p.bottom_chamfer, WARNINGS, "enclosure_body")

    from studio.geometry import safe_fillet

    lid_feat = removable_enclosure_lid(
        opening_length=opening_l,
        opening_width=opening_w,
        wall=p.wall,
        lid_thickness=p.lid_thickness,
        lip_height=p.lip_height,
        clearance_per_side=p.clearance,
    )
    lid_filleted = safe_fillet(lid_feat.shape, lid_feat.shape.edges().filter_by(bd.Axis.Z), max(p.corner_radius - p.wall, 1.5), WARNINGS, "lid_corners")
    lid_assembled = bd.Pos(0, 0, p.height + p.clearance) * lid_filleted
    vents = hex_vent_cutters(
        opening_l * 0.65,
        opening_w * 0.60,
        p.lid_thickness + p.lip_height + 2.0,
        hex_radius=3.2,
        web_thickness=2.0,
        z_base=p.height - p.lip_height - 0.5,
    )
    lid_assembled = lid_assembled - vents

    boss_top_z = boss_z + boss_feat.dimensions_mm["height"] - 1.5
    reqs = (
        HoleRequirement(part="enclosure_body", diameter=p.insert_hole_d, center=(-p.pcb_dx / 2.0, -p.pcb_dy / 2.0, boss_top_z), name="pcb_insert_sw"),
        HoleRequirement(part="enclosure_body", diameter=p.insert_hole_d, center=(p.pcb_dx / 2.0, p.pcb_dy / 2.0, boss_top_z), name="pcb_insert_ne"),
        SocketRequirement(
            part="enclosure_body",
            origin=(-p.length / 2.0 - 0.5, -p.port_width / 2.0, port_z),
            size=(p.wall + 1.0, p.port_width, p.port_height),
            name="connector_port",
        ),
        InterfaceClearance("enclosure_body", "enclosure_lid", p.clearance, "lid_fit"),
    )

    return Design(
        name="modular_enclosure",
        description="Modular electronics enclosure with heat-set PCB standoffs, connector port, and vented removable lid.",
        parts=[
            Component(
                name="enclosure_body",
                component_id="enclosure-body",
                shape=body,
                material="petg",
                color="#2E4A62",
                expected_size_mm=(p.length, p.width, p.height),
                min_wall_mm=p.wall,
            ),
            Component(
                name="enclosure_lid",
                component_id="enclosure-lid",
                shape=lid_assembled,
                material="petg",
                color="#5BC0BE",
                expected_size_mm=(p.length, p.width, p.lid_thickness + p.lip_height),
                print_rotation_deg=(180.0, 0.0, 0.0),
                print_orientation="Flip lid 180 deg so the flat outer face sits on the PEI plate.",
            ),
        ],
        exploded_mm={"enclosure_body": (0, 0, 0), "enclosure_lid": (0, 0, 24.0)},
        print_orientation="Print body base-down; flip lid top-down on the PEI plate.",
        recommended_material="petg",
        structural=True,
        parameters=p.as_dict(),
        functional_requirements=reqs,
        assembly_instructions=[
            "Press M3 heat-set brass inserts into the four internal standoff bosses.",
            "Mount the PCB and route the connector through the -X port.",
            "Drop the vented lid onto the enclosure rim.",
        ],
    )
