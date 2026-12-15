"""Shared build123d features for the studio.

The solids live in ``components.library``. This module re-exports them so a
design can import from the studio package without a second geometry implementation.
"""

from components.library import (
    FEATURE_PARAMETERS,
    MIN_STRUCTURAL_WALL_MM,
    FeatureResult,
    captive_hex_nut_pocket,
    counterbored_hole,
    countersunk_hole,
    heat_set_insert_boss,
    keyed_alignment_pin,
    keyed_alignment_socket,
    modular_assembly_interface,
    removable_enclosure_lid,
    sliding_dovetail,
    snap_fit_connector,
    structural_gusset,
    structural_rib,
    support_conscious_chamfer,
)

__all__ = [
    "FEATURE_PARAMETERS",
    "MIN_STRUCTURAL_WALL_MM",
    "FeatureResult",
    "captive_hex_nut_pocket",
    "counterbored_hole",
    "countersunk_hole",
    "heat_set_insert_boss",
    "keyed_alignment_pin",
    "keyed_alignment_socket",
    "modular_assembly_interface",
    "removable_enclosure_lid",
    "sliding_dovetail",
    "snap_fit_connector",
    "structural_gusset",
    "structural_rib",
    "support_conscious_chamfer",
]
