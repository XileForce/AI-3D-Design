"""Printer limits and filament profiles measured from official sources."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from studio.paths import printer_dir


@lru_cache(maxsize=1)
def h2d() -> dict[str, Any]:
    return json.loads((printer_dir() / "h2d.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def material_profiles() -> dict[str, Any]:
    return json.loads((printer_dir() / "material_profiles.json").read_text(encoding="utf-8"))


def profile(material_key: str) -> dict[str, Any]:
    profiles = material_profiles()
    if material_key not in profiles:
        known = ", ".join(sorted(profiles))
        raise KeyError(f"Unknown material '{material_key}'. Known keys: {known}")
    data = profiles[material_key]
    if not data.get("filament_type"):
        raise KeyError(
            f"Material profile '{material_key}' has no filament type. "
            "Refresh printer/material_profiles.json from Bambu Studio."
        )
    return data


def _num(record: dict[str, Any], key: str, default: float = 0.0) -> float:
    value = record.get(key, default)
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


# Polymers that can share a part when the goal is a real bond, not just
# adjacent colors. Cross-family pairs can still be printed on the H2D;
# the bond itself is then an assumption.
FAMILIES: dict[str, str] = {
    "pla": "pla",
    "pla_aero": "pla",
    "pla_cf": "pla",
    "support_pla": "pla",
    "pva": "pla",
    "petg": "petg",
    "petg_cf": "petg",
    "abs": "abs",
    "asa": "abs",
    "abs_gf": "abs",
    "support_abs": "abs",
    "nylon_pa": "nylon",
    "pa6_cf": "nylon",
    "paht_cf": "nylon",
    "pa6_gf": "nylon",
    "pc": "pc",
    "tpu_95a": "tpu",
    "tpu_90a": "tpu",
}


def family_of(material_key: str) -> str:
    return FAMILIES.get(material_key, "other")


def materials_compatible(keys: list[str]) -> tuple[bool, str]:
    """Same-family pairs are the reliable dual-nozzle case."""
    if len(keys) <= 1:
        return True, "Single material."
    families = {family_of(key) for key in keys}
    if families == {"pla"} and "tpu" not in families:
        return True, "Same polymer family."
    if len(families) == 1:
        return True, f"Same polymer family ({next(iter(families))})."
    return (
        False,
        "These materials are different polymer families. The H2D can print them "
        "through separate nozzles, but a chemical bond between them is not guaranteed. "
        "Prefer a mechanical interlock and treat adhesion as something to test.",
    )


def fit_on_h2d(size_mm: tuple[float, float, float], material_count: int) -> dict[str, Any]:
    """Decide whether a part of this size can be placed on the H2D.

    The check uses the part's overall dimensions, so the slicer is still free
    to choose the bed position.
    """
    spec = h2d()["build_volume_mm"]
    x_size, y_size, z_size = size_mm
    shared = spec["both_nozzles_shared"]
    same = spec["both_nozzles_same_filament"]
    right = spec["right_nozzle_only"]
    left = spec["left_nozzle_only"]

    def fits(box: dict[str, float]) -> bool:
        return x_size <= box["x"] + 1e-6 and y_size <= box["y"] + 1e-6 and z_size <= box["z"] + 1e-6

    if material_count > 1:
        ok = fits(shared)
        return {
            "ok": ok,
            "volume": "both_nozzles_shared",
            "limit_mm": [shared["x"], shared["y"], shared["z"]],
            "detail": (
                "Dual-material and multi-color parts must sit in the shared nozzle volume "
                f"{shared['x']:.0f} x {shared['y']:.0f} x {shared['z']:.0f} mm."
            ),
        }
    if fits(left):
        return {
            "ok": True,
            "volume": "either_nozzle",
            "limit_mm": [left["x"], left["y"], left["z"]],
            "detail": "Fits the left nozzle volume, so either nozzle can print it.",
        }
    if fits(right):
        return {
            "ok": True,
            "volume": "right_nozzle_only",
            "limit_mm": [right["x"], right["y"], right["z"]],
            "detail": (
                "Taller than the left nozzle allows (320 mm). Only the right nozzle can print it, "
                "and only if it is placed in the right nozzle's area."
            ),
        }
    if fits(same):
        return {
            "ok": True,
            "volume": "both_nozzles_same_filament",
            "limit_mm": [same["x"], same["y"], same["z"]],
            "detail": (
                "Wider than one nozzle. Both nozzles must print the same filament to cover "
                f"up to {same['x']:.0f} mm in X, and height is limited to {same['z']:.0f} mm."
            ),
        }
    return {
        "ok": False,
        "volume": "none",
        "limit_mm": [same["x"], same["y"], max(right["z"], left["z"])],
        "detail": (
            f"Size {x_size:.1f} x {y_size:.1f} x {z_size:.1f} mm does not fit the H2D. "
            f"Largest same-filament envelope is {same['x']:.0f} x {same['y']:.0f} x {same['z']:.0f} mm, "
            f"or {right['x']:.0f} x {right['y']:.0f} x {right['z']:.0f} mm on the right nozzle alone."
        ),
    }


def recommend_material(
    *,
    outdoors: bool = False,
    flexible: bool = False,
    impact: bool = False,
    temperature_c: float | None = None,
    abrasive_ok: bool = True,
    food_contact: bool = False,
) -> dict[str, Any]:
    """Pick a starting filament from the installed H2D profiles.

    Glass-transition figures come from those profiles. They are not a
    continuous-use temperature and they are not a safety rating.
    """
    if food_contact:
        return {
            "material": None,
            "reason": (
                "This workspace does not certify food-contact safety. Filament grade, "
                "dyes, and layer grooves all matter, and none of them are proven by the geometry checks."
            ),
        }
    if flexible:
        chosen = "tpu_95a"
        reason = "The part needs to flex. Bambu TPU 95A is the installed flexible profile."
    elif outdoors:
        chosen = "asa"
        reason = "ASA is the outdoor starting point. The installed Generic ASA profile heats the chamber to 60 C."
    elif temperature_c is not None and temperature_c >= 90:
        chosen = "pa6_cf" if abrasive_ok else "pc"
        reason = (
            "The requested temperature is near or above the glass transition of PLA, PETG, and ABS "
            "in the installed profiles. A nylon-CF or polycarbonate profile is the starting point, "
            "and the part still needs a heat test."
        )
    elif temperature_c is not None and temperature_c >= 50:
        chosen = "petg"
        reason = (
            "Above the PLA profile vitrification temperature (45 C). PETG is the general-purpose "
            "step up. Confirm the real environment with a test, because vitrification is not a use rating."
        )
    elif impact:
        chosen = "abs"
        reason = "ABS is the impact-resistant starting point on this enclosed printer. The profile sets a 65 C chamber."
    else:
        chosen = "pla"
        reason = "PLA is the default for indoor, rigid, low-temperature parts. It is the easiest material on the H2D."
    record = profile(chosen)
    return {
        "material": chosen,
        "profile": record.get("profile"),
        "nozzle_c": _num(record, "nozzle_temperature"),
        "bed_c": _num(record, "textured_plate_temp"),
        "chamber_c": _num(record, "chamber_temperatures"),
        "vitrification_c": _num(record, "temperature_vitrification"),
        "reason": reason,
    }


def suggest_print_settings(material_key: str, *, structural: bool, wants_support: bool) -> dict[str, Any]:
    """Slicer starting values. They do not start a print."""
    record = profile(material_key)
    chamber = _num(record, "chamber_temperatures")
    hardened = _num(record, "required_nozzle_HRC") >= 40
    soluble = record.get("filament_soluble") == "1"
    support_material = record.get("filament_is_support") == "1"
    return {
        "printer_profile": "Bambu Lab H2D 0.4 nozzle",
        "plate": "Textured PEI",
        "nozzle_diameter_mm": 0.4,
        "layer_height_mm": 0.20,
        "line_width_mm": 0.42,
        "walls": 5 if structural else 3,
        "top_layers": 6 if structural else 5,
        "bottom_layers": 5 if structural else 4,
        "infill_percent": 40 if structural else 15,
        "infill_pattern": "gyroid",
        "nozzle_temperature_c": _num(record, "nozzle_temperature"),
        "first_layer_nozzle_c": _num(record, "nozzle_temperature_initial_layer"),
        "textured_pei_bed_c": _num(record, "textured_plate_temp"),
        "chamber_c": chamber,
        "enable_chamber_heater": chamber > 0,
        "max_volumetric_speed_mm3_s": _num(record, "filament_max_volumetric_speed"),
        "brim": chamber > 0 or family_of(material_key) in {"abs", "nylon", "pc"},
        "hardened_nozzle_required_by_profile": hardened,
        "supports": "paint-on or tree supports where the validation report marks overhangs" if wants_support else "not expected for the recommended orientation",
        "elephant_foot_compensation_mm": 0.10,
        "soluble_support": soluble,
        "dedicated_support_material": support_material,
        "source_profile": record.get("profile"),
        "do_not_start_print": True,
    }


# Verified real-world proportions for known manufactured objects (length, width, height in mm).
# Sources: GM 1967 Camaro AMA specifications (184.6 in L x 72.5 in W x 51.5 in H, 108.1 in wheelbase).
KNOWN_OBJECT_PROPORTIONS: dict[str, dict[str, Any]] = {
    "1967_camaro": {
        "keywords": ("1967 camaro", "67 camaro", "'67 camaro", "1967 chevrolet camaro", "1967 camaro ss", "camaro ss 1967"),
        "source": "GM 1967 Chevrolet Camaro stock coupe specifications (184.6 x 72.5 x 51.5 in; 108.1 in wheelbase)",
        "length_mm": 4688.8,
        "width_mm": 1841.5,
        "height_mm": 1308.1,
        "wheelbase_mm": 2745.7,
    },
}


def lookup_known_proportions(description: str) -> dict[str, Any] | None:
    low = (description or "").lower()
    for key, spec in KNOWN_OBJECT_PROPORTIONS.items():
        if any(kw in low for kw in spec["keywords"]):
            return {"id": key, **spec}
    return None


def assess_dimensional_accuracy(
    extents_mm: list[float] | tuple[float, float, float],
    *,
    description: str = "",
    known_dimensions_mm: dict[str, float] | None = None,
    dimension_axis: str = "height",
    requested_size_mm: float | None = None,
    max_error_ratio: float = 0.15,
    wheelbase_measured_mm: float | None = None,
) -> dict[str, Any]:
    """Independent dimensional acceptance check against supplied or verified object proportions.

    Distinguishes strict_dimension (user-supplied), approximate_proportion (known spec),
    and aesthetic_preference. Rejects replicas whose longest dimension matches the request
    while secondary axes (width, height) are severely distorted.
    """
    if len(extents_mm) != 3:
        return {"checked": False, "passed": True, "status": "NOT_APPLICABLE", "requirement_class": "aesthetic_preference", "reason": "Invalid extents."}
    x, y, z = float(extents_mm[0]), float(extents_mm[1]), float(extents_mm[2])
    actual = {
        "length": round(max(x, y), 2),
        "width": round(min(x, y), 2),
        "height": round(z, 2),
    }

    expected: dict[str, float] = {}
    source = "none"
    requirement_class = "aesthetic_preference"
    wheelbase_expected = None
    supplied = {str(k).lower(): float(v) for k, v in (known_dimensions_mm or {}).items() if v is not None and float(v) > 0}
    if supplied and len(supplied) >= 2:
        expected = {k: round(v, 2) for k, v in supplied.items() if k in {"length", "width", "height"}}
        if "wheelbase" in supplied:
            wheelbase_expected = round(supplied["wheelbase"], 2)
        source = "user_supplied_dimensions"
        requirement_class = "strict_dimension"
    else:
        known = lookup_known_proportions(description)
        if known:
            ref_l = float(known["length_mm"])
            ref_w = float(known["width_mm"])
            ref_h = float(known["height_mm"])
            target = float(requested_size_mm) if requested_size_mm else (actual["length"] if dimension_axis == "length" else actual["height"])
            scale = (target / ref_l) if dimension_axis == "length" else (target / ref_h)
            expected = {
                "length": round(ref_l * scale, 2),
                "width": round(ref_w * scale, 2),
                "height": round(ref_h * scale, 2),
            }
            if known.get("wheelbase_mm"):
                wheelbase_expected = round(float(known["wheelbase_mm"]) * scale, 2)
            source = str(known["source"])
            requirement_class = "approximate_proportion"

    if not expected:
        return {
            "checked": False,
            "passed": True,
            "status": "NOT_APPLICABLE",
            "requirement_class": "aesthetic_preference",
            "actual_mm": actual,
            "expected_mm": None,
            "wheelbase_expected_mm": None,
            "wheelbase_measured_mm": None,
            "wheelbase_verified": False,
            "source": None,
        }

    errors_pct: dict[str, float] = {}
    for axis, exp_val in expected.items():
        if exp_val > 0 and axis in actual:
            errors_pct[axis] = round(abs(actual[axis] - exp_val) / exp_val * 100.0, 2)

    wb_verified = False
    if wheelbase_expected is not None and wheelbase_measured_mm is not None and wheelbase_expected > 0:
        errors_pct["wheelbase"] = round(abs(float(wheelbase_measured_mm) - wheelbase_expected) / wheelbase_expected * 100.0, 2)
        wb_verified = True

    max_err = max(errors_pct.values()) if errors_pct else 0.0
    passed = max_err <= (max_error_ratio * 100.0)
    return {
        "checked": True,
        "passed": passed,
        "status": "PASS" if passed else "FAIL_PROPORTIONAL_DISTORTION",
        "requirement_class": requirement_class,
        "actual_mm": actual,
        "expected_mm": expected,
        "wheelbase_expected_mm": wheelbase_expected,
        "wheelbase_measured_mm": round(float(wheelbase_measured_mm), 2) if wheelbase_measured_mm is not None else None,
        "wheelbase_verified": wb_verified,
        "errors_pct": errors_pct,
        "max_error_pct": round(max_err, 2),
        "tolerance_pct": round(max_error_ratio * 100.0, 1),
        "source": source,
    }
