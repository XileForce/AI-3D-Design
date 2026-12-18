"""Extensible FFF defect taxonomy for user reports and later visual inspection."""

from __future__ import annotations

DEFECTS: dict[str, dict[str, str]] = {
    "first_layer_adhesion_failure": {"group": "adhesion", "label": "First-layer adhesion failure"},
    "corner_lifting": {"group": "adhesion", "label": "Corner lifting"},
    "warping": {"group": "adhesion", "label": "Warping"},
    "part_detachment": {"group": "adhesion", "label": "Part detachment"},
    "tall_object_instability": {"group": "adhesion", "label": "Tall-object instability"},
    "elephant_foot": {"group": "adhesion", "label": "Elephant foot"},
    "excessive_adhesion": {"group": "adhesion", "label": "Excessive adhesion"},
    "underextrusion": {"group": "extrusion", "label": "Underextrusion"},
    "overextrusion": {"group": "extrusion", "label": "Overextrusion"},
    "inconsistent_extrusion": {"group": "extrusion", "label": "Inconsistent extrusion"},
    "gaps": {"group": "extrusion", "label": "Gaps"},
    "blobs": {"group": "extrusion", "label": "Blobs"},
    "zits": {"group": "extrusion", "label": "Zits"},
    "stringing": {"group": "extrusion", "label": "Stringing"},
    "moisture_extrusion": {"group": "extrusion", "label": "Suspected moisture-related extrusion"},
    "rough_top": {"group": "surface", "label": "Rough top surface"},
    "visible_infill": {"group": "surface", "label": "Visible infill through the top"},
    "ironing_streaks": {"group": "surface", "label": "Ironing streaks"},
    "ironing_ridges": {"group": "surface", "label": "Ironing ridges"},
    "uneven_sheen": {"group": "surface", "label": "Uneven sheen"},
    "layer_lines": {"group": "surface", "label": "Layer lines"},
    "stair_stepping": {"group": "surface", "label": "Stair-stepping"},
    "seam_prominence": {"group": "surface", "label": "Seam prominence"},
    "ghosting": {"group": "surface", "label": "Ghosting"},
    "ringing": {"group": "surface", "label": "Ringing"},
    "scarring": {"group": "surface", "label": "Scarring"},
    "overhang_droop": {"group": "geometry", "label": "Overhang drooping"},
    "bridge_sag": {"group": "geometry", "label": "Bridge sagging"},
    "unsupported_failure": {"group": "geometry", "label": "Unsupported region failure"},
    "collapsed_feature": {"group": "geometry", "label": "Collapsed feature"},
    "missing_thin_feature": {"group": "geometry", "label": "Missing thin feature"},
    "lost_fine_detail": {"group": "geometry", "label": "Lost fine detail"},
    "support_interface_damage": {"group": "geometry", "label": "Support interface damage"},
    "difficult_support_removal": {"group": "geometry", "label": "Difficult support removal"},
    "trapped_support": {"group": "geometry", "label": "Trapped support material"},
    "hole_undersize": {"group": "dimensional", "label": "Hole undersizing"},
    "hole_oversize": {"group": "dimensional", "label": "Hole oversizing"},
    "peg_tight": {"group": "dimensional", "label": "Peg too tight"},
    "peg_loose": {"group": "dimensional", "label": "Peg too loose"},
    "incorrect_clearance": {"group": "dimensional", "label": "Incorrect clearance"},
    "shrinkage": {"group": "dimensional", "label": "Dimensional shrinkage"},
    "distortion": {"group": "dimensional", "label": "Distortion"},
    "misalignment": {"group": "dimensional", "label": "Misalignment"},
    "failed_snap": {"group": "dimensional", "label": "Failed snap fit"},
    "thread_interference": {"group": "dimensional", "label": "Thread interference"},
    "layer_separation": {"group": "structural", "label": "Layer separation"},
    "cracking": {"group": "structural", "label": "Cracking"},
    "weak_feature": {"group": "structural", "label": "Weak feature"},
    "broken_connection": {"group": "structural", "label": "Broken connection"},
    "excessive_flexibility": {"group": "structural", "label": "Excessive flexibility"},
    "unexpected_brittleness": {"group": "structural", "label": "Unexpected brittleness"},
    "spaghetti": {"group": "failure", "label": "Spaghetti failure"},
    "partial_print": {"group": "failure", "label": "Partial print"},
    "nozzle_collision": {"group": "failure", "label": "Nozzle collision"},
    "detached_support": {"group": "failure", "label": "Detached support"},
    "suspected_clog": {"group": "failure", "label": "Suspected clog"},
    "unknown_failure": {"group": "failure", "label": "Unknown failure"},
}

CATEGORY_DEFECTS = {
    "surface": "rough_top",
    "fit": "peg_tight",
    "strength": "weak_feature",
    "support": "difficult_support_removal",
    "adhesion": "first_layer_adhesion_failure",
    "appearance": "rough_top",
    "failure": "unknown_failure",
}


def describe_defect(code: str) -> dict[str, str]:
    known = DEFECTS.get(code)
    if known:
        return {"code": code, "group": known["group"], "label": known["label"], "known": "true"}
    label = code.replace("_", " ").strip() or "unlisted observation"
    return {"code": code or "unlisted", "group": "unlisted", "label": label, "known": "false"}
