"""Base pedestal component for the multipart display sculpture base."""

from __future__ import annotations

import build123d as bd

from components.library import keyed_alignment_socket
from studio.design import Component
from studio.geometry import bottom_outer_chamfer


def make_pedestal(diameter: float, height: float, clearance: float, warnings: list[str]) -> Component:
    plinth = bd.Cylinder(diameter / 2.0, height, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    socket = keyed_alignment_socket(
        pin_diameter=10.0,
        pin_length=6.0,
        key_width=3.0,
        key_height=1.6,
        key_length=6.0,
        clearance_per_side=clearance,
    )
    plinth = plinth - (bd.Pos(0, 0, height - 6.0) * socket.shape)
    plinth = bottom_outer_chamfer(plinth, 0.4, warnings, "pedestal")
    return Component(
        name="pedestal_base",
        component_id="pedestal-base",
        shape=plinth,
        material="pla",
        color="#2B2D42",
        source_module="src/components/pedestal.py",
        expected_size_mm=(diameter, diameter, height),
        print_orientation="Flat base on the textured PEI plate.",
    )
