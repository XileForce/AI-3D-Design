"""Rounded storage tray. All sizes are millimeters."""

from studio.design import Component, Design, Parameters
from studio.geometry import bottom_outer_chamfer, edges_near_z, move, placed_box, rounded_box, safe_chamfer, safe_fillet

WARNINGS: list[str] = []

params = Parameters(
    length=140,
    width=90,
    height=32,
    wall=2.4,
    floor=2.0,
    corner_radius=12,
    floor_fillet=1.0,
    rim_chamfer=0.4,
    bottom_chamfer=0.4,
    notch_width=36,
    notch_depth=14,
)


def build(p: Parameters) -> Design:
    WARNINGS.clear()
    outer = rounded_box(p.length, p.width, p.height, p.corner_radius, WARNINGS, "tray outer")
    inner_length = p.length - 2 * p.wall
    inner_width = p.width - 2 * p.wall
    inner_radius = max(p.corner_radius - p.wall, 0.8)
    cavity = rounded_box(inner_length, inner_width, p.height - p.floor + 1, inner_radius, WARNINGS, "tray cavity")
    cavity = move(cavity, z=p.floor)
    floor_edges = edges_near_z(cavity, p.floor)
    cavity = safe_fillet(cavity, floor_edges, p.floor_fillet, WARNINGS, "tray floor")
    tray = outer - cavity

    notch = placed_box(
        p.notch_width,
        p.wall + 4,
        p.notch_depth,
        y=-(p.width / 2),
        z_center=p.height - p.notch_depth / 2,
    )
    tray = tray - notch
    tray = bottom_outer_chamfer(tray, p.bottom_chamfer, WARNINGS, "tray")
    rim = edges_near_z(tray, p.height)
    tray = safe_chamfer(tray, rim, p.rim_chamfer, WARNINGS, "tray rim")

    return Design(
        name="rounded_tray",
        description="Open storage tray with rounded corners, a finger notch, and a chamfered base.",
        usage="Indoor desk or drawer organizer.",
        parts=[
            Component(
                name="tray",
                shape=tray,
                material="pla",
                color="#3E6B4F",
                expected_size_mm=(p.length, p.width, p.height),
                min_wall_mm=min(p.wall, p.floor),
                notes=["Finger notch is on the front short-side rim."],
            )
        ],
        print_orientation="Floor on the textured PEI plate, opening facing up. No supports.",
        recommended_material="pla",
        section=True,
        parameters=p.as_dict(),
        assumptions=[
            "The tray is for light storage. It is not sized for a specific load.",
        ],
    )
