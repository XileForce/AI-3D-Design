"""Modular desktop organizer with repeatable keyed connecting interfaces."""

from __future__ import annotations

import build123d as bd

from components.library import modular_assembly_interface
from studio.design import Component, Design, Parameter, Parameters
from studio.functional import InterfaceClearance, MatingAlignment
from studio.geometry import bottom_outer_chamfer, rounded_box

WARNINGS: list[str] = []

params = Parameters(
    tray_length=Parameter(84.0, minimum=50.0, maximum=150.0, increment=2.0, display_name="Tray Length", group="Size"),
    tray_width=Parameter(64.0, minimum=40.0, maximum=120.0, increment=2.0, display_name="Tray Width", group="Size"),
    tray_height=Parameter(26.0, minimum=16.0, maximum=60.0, increment=2.0, display_name="Tray Height", group="Size"),
    wall=Parameter(2.4, minimum=1.6, maximum=4.8, increment=0.4, display_name="Wall Thickness", group="Size"),
    clearance=Parameter(0.25, minimum=0.1, maximum=0.5, increment=0.05, display_name="Connector Clearance", group="Fit"),
    pin_pitch=Parameter(24.0, minimum=14.0, maximum=40.0, increment=2.0, display_name="Pin Pitch", group="Fit"),
)


def _tray_shell(length: float, width: float, height: float, wall: float, label: str) -> bd.Shape:
    outer = rounded_box(length, width, height, 4.0, WARNINGS, label)
    cavity = bd.Pos(0, 0, wall) * rounded_box(
        length - 2.0 * wall,
        width - 2.0 * wall,
        height - wall + 1.0,
        max(4.0 - wall, 1.4),
        WARNINGS,
        f"{label}_cav",
    )
    return bottom_outer_chamfer(outer - cavity, 0.4, WARNINGS, label)


def build(p: Parameters) -> Design:
    WARNINGS.clear()
    left_tray = _tray_shell(p.tray_length, p.tray_width, p.tray_height, p.wall, "left_tray")
    right_tray = _tray_shell(p.tray_length, p.tray_width, p.tray_height, p.wall, "right_tray")

    iface = modular_assembly_interface(
        pin_diameter=5.0,
        pin_length=4.0,
        key_width=1.6,
        key_height=1.2,
        key_length=3.0,
        pitch=p.pin_pitch,
        count=2,
        plate_thickness=6.0,
        clearance_per_side=p.clearance,
    )
    # Orient the modular interface vertically on the mating side faces (X=0 plane between trays).
    # iface.shape has plate Z in [0, 6] and pins Z in [6, 10], spaced along X at +/- pin_pitch/2.
    # Rotate (0, 90, 0) then (90, 0, 0) -> local Z maps to +X, local X maps to +Y.
    pin_plate = bd.Pos(-6.0, 0.0, p.tray_height * 0.5) * bd.Rot(90, 0, 0) * bd.Rot(0, 90, 0) * iface.shape
    socket_plate = (
        bd.Pos(p.clearance + 6.0, 0.0, p.tray_height * 0.5)
        * bd.Rot(90, 0, 0)
        * bd.Rot(0, -90, 0)
        * iface.mates["female_plate"]
    )

    left_placed = bd.Pos(-p.tray_length / 2.0 - 6.0, 0, 0) * left_tray + pin_plate
    right_placed = bd.Pos(p.tray_length / 2.0 + p.clearance + 6.0, 0, 0) * right_tray + socket_plate

    pin_y = p.pin_pitch / 2.0
    reqs = (
        InterfaceClearance("tray_left", "tray_right", p.clearance, "modular_tray_gap"),
        MatingAlignment(
            "tray_left",
            "tray_right",
            (2.0, pin_y, p.tray_height * 0.5),
            (2.0, pin_y, p.tray_height * 0.5),
            0.2,
            "interface_pin_socket_1",
        ),
    )

    return Design(
        name="modular_organizer",
        description="Modular desktop organizer trays with repeatable keyed assembly pins and sockets.",
        parts=[
            Component(
                name="tray_left",
                component_id="tray-left",
                shape=left_placed,
                material="pla",
                color="#3D7A9A",
                print_orientation="Print flat on the PEI plate.",
            ),
            Component(
                name="tray_right",
                component_id="tray-right",
                shape=right_placed,
                material="pla",
                color="#5B8C5A",
                print_orientation="Print flat on the PEI plate.",
            ),
        ],
        exploded_mm={"tray_left": (-14.0, 0, 0), "tray_right": (14.0, 0, 0)},
        print_orientation="Print each tray flat on the textured PEI plate.",
        recommended_material="pla",
        parameters=p.as_dict(),
        functional_requirements=reqs,
        assembly_instructions=[
            "Print tray_left and tray_right separately.",
            "Align the two keyed pins on tray_left with the sockets on tray_right and press together.",
        ],
    )
