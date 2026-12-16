"""Ergonomic Xbox controller stand with weighted rounded base, angled spine, and rear cable channel."""

from __future__ import annotations

import build123d as bd

from studio.design import Component, Design, Parameters
from studio.geometry import bottom_outer_chamfer, rounded_box

WARNINGS: list[str] = []

params = Parameters(
    base_length=118.0,
    base_width=132.0,
    base_height=10.0,
    spine_width=44.0,
    spine_depth=26.0,
    spine_height=88.0,
    cradle_span=108.0,
    cradle_depth=24.0,
    cradle_lip=11.0,
    wall_thickness=5.0,
    corner_radius=12.0,
    bottom_chamfer=0.4,
)


def build(p: Parameters) -> Design:
    WARNINGS.clear()
    base = rounded_box(p.base_length, p.base_width, p.base_height, p.corner_radius, WARNINGS, "base")

    # Central angled spine rising from the rear-center of the base
    spine = bd.Pos(0, -p.base_width * 0.14, p.base_height - 1.0) * rounded_box(
        p.spine_width, p.spine_depth, p.spine_height, 8.0, WARNINGS, "spine"
    )
    # Rear USB-C cable pass-through notch in the base
    cable_slot = bd.Pos(0, -p.base_width * 0.5 + 12.0, p.base_height * 0.5) * bd.Box(14.0, 26.0, p.base_height + 2.0)

    # Upper cradle bar and twin ergonomic palm-rest hooks
    cradle_z = p.base_height + p.spine_height - 12.0
    crossbar = bd.Pos(0, p.base_width * 0.04, cradle_z) * rounded_box(
        p.cradle_span, p.cradle_depth, 10.0, 6.0, WARNINGS, "crossbar"
    )
    hook_l = bd.Pos(-p.cradle_span * 0.42, p.base_width * 0.14, cradle_z + 2.0) * rounded_box(
        14.0, 22.0, p.cradle_lip + 10.0, 5.0, WARNINGS, "hook_l"
    )
    hook_r = bd.Pos(p.cradle_span * 0.42, p.base_width * 0.14, cradle_z + 2.0) * rounded_box(
        14.0, 22.0, p.cradle_lip + 10.0, 5.0, WARNINGS, "hook_r"
    )
    # Front lower tray lip to catch the controller grips
    front_lip = bd.Pos(0, p.base_width * 0.34, p.base_height - 1.0) * rounded_box(
        p.cradle_span * 0.88, 12.0, 12.0, 5.0, WARNINGS, "front_lip"
    )

    stand = (base + spine + crossbar + hook_l + hook_r + front_lip) - cable_slot
    stand = bottom_outer_chamfer(stand, p.bottom_chamfer, WARNINGS, "stand")
    stand_x = 2.0 * max(p.base_length / 2.0, p.cradle_span * 0.42 + 7.0, p.cradle_span * 0.44)
    stand_y = 2.0 * max(p.base_width / 2.0, p.base_width * 0.14 + 11.0, p.base_width * 0.34 + 6.0)
    stand_z = p.base_height + p.spine_height + p.cradle_lip
    return Design(
        name="xbox_controller_stand",
        description="Ergonomic Xbox controller stand with weighted rounded base, twin palm hooks, and rear cable slot.",
        parts=[
            Component(
                name="stand",
                shape=stand,
                material="pla",
                color="#2E3B46",
                expected_size_mm=(stand_x, stand_y, stand_z),
            )
        ],
        print_orientation="Flat base on the textured PEI plate.",
        recommended_material="pla",
        parameters=p.as_dict(),
    )
