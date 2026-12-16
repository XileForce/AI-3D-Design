"""Removable decorative insert and deterministic artistic proxy for the display sculpture base."""

from __future__ import annotations

import build123d as bd

from components.library import keyed_alignment_pin
from studio.design import Component


def make_insert(insert_diameter: float, insert_height: float, base_height: float, clearance: float) -> Component:
    disc = bd.Pos(0, 0, base_height + clearance) * bd.Cylinder(
        insert_diameter / 2.0,
        insert_height,
        align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
    )
    pin = keyed_alignment_pin(
        pin_diameter=10.0,
        pin_length=6.0 + clearance,
        key_width=3.0,
        key_height=1.6,
        key_length=4.5,
        clearance_per_side=clearance,
    )
    placed_pin = bd.Pos(0, 0, base_height - 5.6) * pin.shape
    return Component(
        name="decorative_insert",
        component_id="decorative-insert",
        shape=disc + placed_pin,
        material="pla",
        color="#D9A05B",
        source_module="src/components/insert.py",
        expected_size_mm=(insert_diameter, insert_diameter, insert_height + 5.6 + clearance),
        print_rotation_deg=(180.0, 0.0, 0.0),
        print_orientation="Flip 180 deg so the top decorative disc rests on the PEI plate.",
    )


def make_sculpture_proxy(base_z: float) -> Component:
    """Deterministic multi-faceted artistic proxy (no live neural inference required)."""
    plinth = bd.Pos(0, 0, base_z) * bd.Cylinder(18.0, 8.0, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    torso = bd.Pos(0, 0, base_z + 7.5) * bd.Cone(15.0, 9.0, 26.0, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    crown = bd.Pos(0, 0, base_z + 33.0) * bd.Cone(11.0, 3.0, 10.0, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    return Component(
        name="sculpture_proxy",
        component_id="sculpture-proxy",
        shape=plinth + torso + crown,
        material="pla",
        color="#C8C2B8",
        source_module="src/components/insert.py",
        print_orientation="Flat base on the PEI plate.",
    )
