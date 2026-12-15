"""Reusable modeling parts. Import these from a design instead of copying geometry."""

from components.fasteners import clearance_hole_diameter, external_iso_thread
from components.features import bottom_chamfer, drill_vertical, rounded_block
from components.library import (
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
    "FeatureResult",
    "bottom_chamfer",
    "captive_hex_nut_pocket",
    "clearance_hole_diameter",
    "counterbored_hole",
    "countersunk_hole",
    "drill_vertical",
    "external_iso_thread",
    "heat_set_insert_boss",
    "keyed_alignment_pin",
    "keyed_alignment_socket",
    "modular_assembly_interface",
    "removable_enclosure_lid",
    "rounded_block",
    "sliding_dovetail",
    "snap_fit_connector",
    "structural_gusset",
    "structural_rib",
    "support_conscious_chamfer",
]
