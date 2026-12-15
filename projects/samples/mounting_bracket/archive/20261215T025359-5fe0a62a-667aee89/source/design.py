"""L-shaped mounting bracket with vertical M4 clearance holes. Millimeters."""

import build123d as bd

from studio.design import Component, Design, Parameters
from studio.geometry import bottom_outer_chamfer, cut_vertical_holes, placed_box, safe_chamfer, safe_fillet

WARNINGS: list[str] = []

params = Parameters(
    width=70,
    depth=48,
    thickness=5,
    height=45,
    inside_fillet=6,
    hole_diameter=4.8,
    hole_inset_x=16,
    base_hole_inset_y=12,
    upright_hole_z=28,
    bottom_chamfer=0.4,
    hole_chamfer=0.3,
)


def build(p: Parameters) -> Design:
    WARNINGS.clear()
    base = placed_box(p.width, p.depth, p.thickness, z_center=p.thickness / 2)
    upright = placed_box(
        p.width,
        p.thickness,
        p.height,
        y=(p.depth - p.thickness) / 2,
        z_center=p.height / 2,
    )
    bracket = base + upright
    corner_y = p.depth / 2 - p.thickness
    corner_z = p.thickness
    internal = []
    for edge in bracket.edges().filter_by(bd.Axis.X):
        center = edge.center()
        if abs(center.Y - corner_y) < 0.15 and abs(center.Z - corner_z) < 0.15:
            internal.append(edge)
    bracket = safe_fillet(bracket, bd.ShapeList(internal), p.inside_fillet, WARNINGS, "bracket fillet")

    base_holes = [(-p.hole_inset_x, -p.depth / 2 + p.base_hole_inset_y), (p.hole_inset_x, -p.depth / 2 + p.base_hole_inset_y)]
    bracket = cut_vertical_holes(bracket, p.hole_diameter, base_holes)

    upright_depth = p.height - p.thickness + 2
    for x_pos in (-p.hole_inset_x, p.hole_inset_x):
        cutter = bd.Pos(x_pos, p.depth / 2 - p.thickness / 2, p.upright_hole_z) * bd.Rot(90, 0, 0) * bd.Cylinder(
            p.hole_diameter / 2, upright_depth
        )
        bracket = bracket - cutter

    cylinders = bracket.faces().filter_by(bd.GeomType.CYLINDER)
    bracket = safe_chamfer(bracket, cylinders.edges(), p.hole_chamfer, WARNINGS, "hole edges")
    bracket = bottom_outer_chamfer(bracket, p.bottom_chamfer, WARNINGS, "bracket")

    return Design(
        name="mounting_bracket",
        description="Wall or shelf bracket with four M4 clearance holes and an inside fillet.",
        usage="Light mounting. Use metal M4 screws. Do not hang a load from this part until it has been tested.",
        parts=[
            Component(
                name="bracket",
                shape=bracket,
                material="petg",
                color="#2C4C6E",
                role="structural",
                expected_size_mm=(p.width, p.depth, p.height),
                min_wall_mm=p.thickness,
                notes=[
                    "Base holes are vertical. Upright holes run front to back.",
                    f"Hole diameter {p.hole_diameter:.1f} mm is a starting size for a vertical or short horizontal M4 clearance hole.",
                ],
            )
        ],
        print_orientation="Base on the textured PEI plate so the upright rises in Z. The inside fillet is then printed as a solid slope.",
        recommended_material="petg",
        structural=True,
        section=True,
        parameters=p.as_dict(),
        assumptions=[
            "Screw holes are clearance holes for metal fasteners, not printed threads.",
            "The 4.8 mm diameter is a starting value. Drill or open it if the screw does not pass.",
            "Load capacity was not calculated.",
        ],
    )
