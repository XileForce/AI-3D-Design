"""Adjustable device stand with configurable cradle, cable routing slot, and gusset reinforcement."""

from __future__ import annotations

import build123d as bd

from components.library import structural_gusset
from studio.design import Component, Constraint, Design, Parameter, Parameters
from studio.functional import SocketRequirement
from studio.geometry import bottom_outer_chamfer, rounded_box

WARNINGS: list[str] = []


def _cradle_fits(v: dict) -> str | None:
    if v["cradle_width"] <= v["base_width"] - 8.0:
        return None
    return "cradle_width must stay at least 8 mm narrower than base_width."


params = Parameters(
    base_width=Parameter(92.0, minimum=60.0, maximum=160.0, increment=2.0, display_name="Base Width", group="Base", constraints=("cradle_fits",)),
    base_depth=Parameter(104.0, minimum=70.0, maximum=160.0, increment=2.0, display_name="Base Depth", group="Base"),
    base_thickness=Parameter(6.0, minimum=4.0, maximum=12.0, increment=0.5, display_name="Base Thickness", group="Base"),
    cradle_width=Parameter(72.0, minimum=40.0, maximum=140.0, increment=2.0, display_name="Device Width", group="Device", constraints=("cradle_fits",)),
    device_thickness=Parameter(14.0, minimum=8.0, maximum=28.0, increment=1.0, display_name="Device Slot", group="Device"),
    spine_height=Parameter(78.0, minimum=46.0, maximum=140.0, increment=2.0, display_name="Backrest Height", group="Device"),
    cable_slot_width=Parameter(16.0, minimum=8.0, maximum=30.0, increment=1.0, display_name="Cable Slot Width", group="Cable"),
    wall_thickness=Parameter(4.0, minimum=2.4, maximum=8.0, increment=0.4, display_name="Wall Thickness", group="Advanced"),
    bottom_chamfer=Parameter(0.4, minimum=0.0, maximum=1.0, increment=0.1, display_name="Bottom Chamfer", group="Advanced"),
    constraints=(Constraint("cradle_fits", ("base_width", "cradle_width"), _cradle_fits),),
)


def build(p: Parameters) -> Design:
    WARNINGS.clear()
    base = rounded_box(p.base_width, p.base_depth, p.base_thickness, 8.0, WARNINGS, "stand_base")
    back_y = -p.base_depth * 0.14
    backrest = bd.Pos(0.0, back_y, p.base_thickness - 0.5) * rounded_box(
        p.cradle_width,
        p.wall_thickness * 2.0,
        p.spine_height,
        3.0,
        WARNINGS,
        "backrest",
    )
    tray_y = back_y + p.wall_thickness + p.device_thickness + p.wall_thickness / 2.0
    front_lip = bd.Pos(0.0, tray_y, p.base_thickness - 0.5) * rounded_box(
        p.cradle_width,
        p.wall_thickness,
        14.0,
        1.5,
        WARNINGS,
        "front_lip",
    )
    gusset = structural_gusset(length=22.0, height=28.0, thickness=p.wall_thickness).shape
    gusset_l = bd.Pos(-p.cradle_width * 0.34, back_y - p.wall_thickness, p.base_thickness - 0.5) * bd.Rot(0, 0, -90) * gusset
    gusset_r = bd.Pos(p.cradle_width * 0.34, back_y - p.wall_thickness, p.base_thickness - 0.5) * bd.Rot(0, 0, -90) * gusset

    stand = base + backrest + front_lip + gusset_l + gusset_r
    slot_y0 = back_y - p.wall_thickness * 1.5
    slot_y1 = tray_y + p.wall_thickness
    slot_len_y = slot_y1 - slot_y0
    cable_cut = bd.Pos(0.0, (slot_y0 + slot_y1) / 2.0, p.base_thickness + 10.0) * bd.Box(
        p.cable_slot_width,
        slot_len_y + 2.0,
        24.0,
    )
    stand = bottom_outer_chamfer(stand - cable_cut, p.bottom_chamfer, WARNINGS, "device_stand")

    reqs = (
        SocketRequirement(
            part="device_stand",
            origin=(-p.cable_slot_width / 2.0, slot_y0, p.base_thickness + 1.0),
            size=(p.cable_slot_width, slot_len_y, 18.0),
            name="cable_routing_slot",
        ),
    )

    return Design(
        name="adjustable_device_stand",
        description="Adjustable phone/tablet stand with gusseted backrest and center cable routing channel.",
        parts=[
            Component(
                name="device_stand",
                component_id="device-stand",
                shape=stand,
                material="pla",
                color="#334E68",
                expected_size_mm=(p.base_width, p.base_depth, p.base_thickness + p.spine_height - 0.5),
                min_wall_mm=p.wall_thickness,
            )
        ],
        print_orientation="Base flat on the textured PEI plate.",
        recommended_material="pla",
        structural=True,
        parameters=p.as_dict(),
        functional_requirements=reqs,
    )
