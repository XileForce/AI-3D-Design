"""Drawer pull: rigid PETG body and a TPU grip inlay for the two H2D nozzles. Millimeters."""

from studio.design import Component, Design, Parameters
from studio.geometry import bottom_outer_chamfer, cut_vertical_holes, placed_box, rounded_box

WARNINGS: list[str] = []

params = Parameters(
    length=96,
    width=22,
    height=12,
    corner_radius=4,
    pocket_length=64,
    pocket_width=12,
    pocket_depth=1.6,
    grip_length=63.7,
    grip_width=11.7,
    grip_height=2.0,
    hole_diameter=4.8,
    hole_x=40,
    bottom_chamfer=0.4,
)


def build(p: Parameters) -> Design:
    WARNINGS.clear()
    body = rounded_box(p.length, p.width, p.height, p.corner_radius, WARNINGS, "pull")
    pocket = placed_box(
        p.pocket_length,
        p.pocket_width,
        p.pocket_depth + 1,
        z_center=p.height - p.pocket_depth / 2 + 0.5,
    )
    body = body - pocket
    body = cut_vertical_holes(body, p.hole_diameter, [(-p.hole_x, 0), (p.hole_x, 0)])
    body = bottom_outer_chamfer(body, p.bottom_chamfer, WARNINGS, "pull")

    grip_floor = p.height - p.pocket_depth
    grip = placed_box(p.grip_length, p.grip_width, p.grip_height, z_center=grip_floor + p.grip_height / 2)

    side_gap = (p.pocket_length - p.grip_length) / 2
    return Design(
        name="grip_pull",
        description="Screw-on pull with a PETG body and a TPU pad that stands slightly proud of the pocket.",
        usage="Drawer or cabinet pull for light indoor use. Fasten with two M4 screws.",
        parts=[
            Component(
                name="body",
                shape=body,
                material="petg",
                color="#1F4E5F",
                expected_size_mm=(p.length, p.width, p.height),
                min_wall_mm=2.4,
                notes=[f"M4 clearance holes are {p.hole_diameter:.1f} mm."],
            ),
            Component(
                name="grip",
                shape=grip,
                material="tpu_95a",
                color="#E07A3D",
                expected_size_mm=(p.grip_length, p.grip_width, p.grip_height),
                min_wall_mm=p.grip_height,
                notes=[f"Side clearance to the pocket is {side_gap:.2f} mm. The pad is {p.grip_height - p.pocket_depth:.2f} mm proud."],
            ),
        ],
        print_orientation="Print flat, pocket and grip facing up. PETG on one nozzle, TPU 95A on the other.",
        recommended_material="petg",
        section=True,
        exploded_mm={"body": (0, 0, 0), "grip": (0, 0, 12)},
        parameters=p.as_dict(),
        assumptions=[
            "PETG and TPU are different polymers. The pocket provides mechanical location; the bond between them must be tested.",
            "Put TPU on the extruder fitted with the TPU high-flow hotend. The installed H2D profile lists that variant on the second extruder.",
            "The 4.8 mm holes are a starting clearance for M4 screws.",
        ],
    )
