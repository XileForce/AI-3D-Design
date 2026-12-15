"""Two-part box. The lid drops in and two clips hook under outside ribs. Millimeters."""

from studio.design import Component, Design, Parameters
from studio.geometry import move, placed_box, rounded_box

WARNINGS: list[str] = []

params = Parameters(
    length=100,
    width=70,
    height=36,
    wall=2.4,
    floor=2.2,
    corner_radius=4,
    lid_thickness=2.6,
    gap=0.30,
    plug_height=4.0,
    rib_length=18,
    rib_protrusion=3.2,
    rib_height=2.4,
    rib_z=20,
    clip_clearance=0.35,
    arm_thickness=2.0,
    hook_gap=0.40,
    hook_height=2.0,
    hook_thickness=1.8,
)


def build(p: Parameters) -> Design:
    WARNINGS.clear()
    body = rounded_box(p.length, p.width, p.height, p.corner_radius, WARNINGS, "enclosure")
    cavity_l = p.length - 2 * p.wall
    cavity_w = p.width - 2 * p.wall
    cavity = placed_box(cavity_l, cavity_w, p.height - p.floor + 1, z_center=p.floor + (p.height - p.floor + 1) / 2)
    body = body - cavity

    rib_y = p.width / 2 + p.rib_protrusion / 2
    rib_z = p.rib_z + p.rib_height / 2
    for sign in (-1, 1):
        body = body + placed_box(p.rib_length, p.rib_protrusion, p.rib_height, y=sign * rib_y, z_center=rib_z)

    flange_bottom = p.height + p.gap
    flange = placed_box(p.length, p.width, p.lid_thickness, z_center=flange_bottom + p.lid_thickness / 2)
    plug = placed_box(
        cavity_l - 2 * p.gap,
        cavity_w - 2 * p.gap,
        p.plug_height,
        z_center=flange_bottom - p.plug_height / 2,
    )
    lid = flange + plug

    arm_inner = p.width / 2 + p.rib_protrusion + p.clip_clearance
    arm_center_y = arm_inner + p.arm_thickness / 2
    hook_top = p.rib_z - p.hook_gap
    hook_center_z = hook_top - p.hook_height / 2
    # The hook grows inward from the clip arm and stops short of the box wall.
    hook_outer = arm_inner
    hook_inner = arm_inner - p.hook_thickness
    hook_center_y = (hook_inner + hook_outer) / 2
    hook_depth = p.hook_thickness
    arm_bottom = hook_top - p.hook_height - 0.4
    arm_top = flange_bottom + p.lid_thickness
    arm_height = arm_top - arm_bottom
    tab_inner = p.width / 2 - 1.0
    tab_outer = arm_inner + p.arm_thickness
    tab_center_y = (tab_inner + tab_outer) / 2
    tab_depth = tab_outer - tab_inner

    for sign in (-1, 1):
        lid = lid + placed_box(
            p.rib_length,
            tab_depth,
            p.lid_thickness,
            y=sign * tab_center_y,
            z_center=flange_bottom + p.lid_thickness / 2,
        )
        lid = lid + placed_box(
            p.rib_length,
            p.arm_thickness,
            arm_height,
            y=sign * arm_center_y,
            z_center=arm_bottom + arm_height / 2,
        )
        lid = lid + placed_box(
            p.rib_length - 2,
            hook_depth,
            p.hook_height,
            y=sign * hook_center_y,
            z_center=hook_center_z,
        )

    body_width = p.width + 2 * p.rib_protrusion
    lid_width = 2 * (arm_inner + p.arm_thickness)
    lid_height = arm_top - arm_bottom
    # The lid solid is positioned in the closed state, so its bounding height
    # includes the empty span only if something reaches arm_bottom. The arms do.
    lid = move(lid, z=0)

    return Design(
        name="lidded_enclosure",
        description="Box with a drop-in lid. Two clips sit under outside ribs with clearance, so the printed clips must flex to pass the ribs.",
        usage="Small parts enclosure. The clips retain the lid; they are not a lock.",
        parts=[
            Component(
                name="box",
                shape=body,
                material="pla",
                color="#3D5A80",
                expected_size_mm=(p.length, body_width, p.height),
                min_wall_mm=min(p.wall, p.floor, p.rib_height),
            ),
            Component(
                name="lid",
                shape=lid,
                material="pla",
                color="#98C1D9",
                expected_size_mm=(p.length, lid_width, lid_height),
                min_wall_mm=min(p.lid_thickness, p.arm_thickness, p.hook_thickness),
            ),
        ],
        print_orientation="Print the box opening up and the lid with the plug facing up, each flat on the textured PEI plate.",
        recommended_material="pla",
        section=True,
        exploded_mm={"box": (0, 0, 0), "lid": (0, 0, 28)},
        min_clearance_mm=0.22,
        parameters=p.as_dict(),
        assumptions=[
            "The clips are modeled in the closed position with a gap under the ribs. Assembly requires the arms to flex outward. Retention force was not simulated.",
            "A 0.30 mm per-side gap is a starting fit for PLA on a 0.4 mm nozzle.",
        ],
    )
