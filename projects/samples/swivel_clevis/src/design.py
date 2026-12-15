"""Three-part swivel: base, arm, and printed pin. Millimeters."""

import build123d as bd

from studio.design import Component, Design, Parameters
from studio.geometry import bottom_outer_chamfer, cut_vertical_holes, placed_box, placed_cylinder, safe_fillet

WARNINGS: list[str] = []

params = Parameters(
    base_length=70,
    base_width=44,
    base_thickness=6,
    boss_diameter=22,
    boss_height=12,
    arm_length=64,
    arm_width=16,
    arm_thickness=8,
    hole_diameter=6.4,
    pin_diameter=6.0,
    head_diameter=12,
    head_thickness=2.2,
    axial_gap=0.35,
    head_gap=0.25,
    pin_end_gap=0.4,
    mount_hole_diameter=4.8,
    mount_hole_x=24,
    corner_radius=3,
)


def build(p: Parameters) -> Design:
    WARNINGS.clear()
    plate = placed_box(p.base_length, p.base_width, p.base_thickness, z_center=p.base_thickness / 2)
    plate = safe_fillet(plate, plate.edges().filter_by(bd.Axis.Z), p.corner_radius, WARNINGS, "base corners")
    boss = placed_cylinder(
        p.boss_diameter / 2,
        p.boss_height,
        z_center=p.base_thickness + p.boss_height / 2,
    )
    base = plate + boss
    base = cut_vertical_holes(base, p.hole_diameter, [(0, 0)])
    base = cut_vertical_holes(
        base,
        p.mount_hole_diameter,
        [(-p.mount_hole_x, 0), (p.mount_hole_x, 0)],
    )
    base = bottom_outer_chamfer(base, 0.4, WARNINGS, "base")

    arm_center_x = p.arm_length / 2 - p.arm_width / 2
    arm = placed_box(p.arm_length, p.arm_width, p.arm_thickness, x=arm_center_x, z_center=p.arm_thickness / 2)
    arm = safe_fillet(arm, arm.edges().filter_by(bd.Axis.Z), p.arm_width / 2 - 0.2, WARNINGS, "arm ends")
    arm = cut_vertical_holes(arm, p.hole_diameter, [(0, 0)])
    arm_z = p.base_thickness + p.boss_height + p.axial_gap
    arm = bd.Pos(0, 0, arm_z) * arm

    arm_top = arm_z + p.arm_thickness
    head_bottom = arm_top + p.head_gap
    shaft_bottom = p.pin_end_gap
    shaft_length = head_bottom - shaft_bottom
    shaft = placed_cylinder(p.pin_diameter / 2, shaft_length, z_center=shaft_bottom + shaft_length / 2)
    head = placed_cylinder(p.head_diameter / 2, p.head_thickness, z_center=head_bottom + p.head_thickness / 2)
    pin = shaft + head

    pin_height = (head_bottom + p.head_thickness) - shaft_bottom
    return Design(
        name="swivel_clevis",
        description="Base, arm, and pin that assemble into a vertical-axis swivel. Each part is exported on its own.",
        usage="Light pointer, camera jotter, or lid stay. This is not a load-rated hinge.",
        parts=[
            Component(
                name="base",
                shape=base,
                material="pla",
                color="#3D5A4C",
                expected_size_mm=(p.base_length, p.base_width, p.base_thickness + p.boss_height),
                min_wall_mm=p.base_thickness,
            ),
            Component(
                name="arm",
                shape=arm,
                material="pla",
                color="#C46B3A",
                expected_size_mm=(p.arm_length, p.arm_width, p.arm_thickness),
                min_wall_mm=(p.arm_width - p.hole_diameter) / 2,
            ),
            Component(
                name="pin",
                shape=pin,
                material="pla",
                color="#E6C15A",
                expected_size_mm=(p.head_diameter, p.head_diameter, pin_height),
                min_wall_mm=p.head_thickness,
            ),
        ],
        print_orientation=(
            "Print the base and the arm flat so their holes are vertical. "
            "Print the pin head-down, shaft up, so the shaft is vertical."
        ),
        recommended_material="pla",
        section=True,
        exploded_mm={"base": (0, 0, 0), "arm": (0, 0, 22), "pin": (0, 0, 48)},
        min_clearance_mm=0.15,
        parameters=p.as_dict(),
        assumptions=[
            "Radial clearance is 0.20 mm on the diameter gap between the 6.0 mm pin and the 6.4 mm holes. That is a starting running fit for PLA and needs a test print.",
            "The pin is retained by gravity and the head. It is not a captive axle.",
            "No load, wear, or friction calculation was done.",
        ],
    )
