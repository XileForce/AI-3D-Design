"""Read-only H2D printer telemetry normalization, persistent inventory config, and dual-nozzle routing.

Nothing in this module sends printer-control commands, requires Developer Mode,
or stores printer credentials in source, logs, or reports.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from studio.intent import DesignBrief, infer_purpose_kind
from studio.paths import workspace_root
from studio.specs import h2d, materials_compatible, profile

DEFAULT_STALE_AFTER_SECONDS = 3600.0


def printer_config_path() -> Path:
    return workspace_root() / ".cache" / "printer_config.json"


def default_printer_config() -> dict[str, Any]:
    """Safe unconfigured baseline. Never silently assumes hardware is installed."""
    return {
        "schema_version": "1.0",
        "printer_model": "Bambu Lab H2D",
        "connection_status": "unavailable",
        "connection_class": "unavailable",
        "connection_verified": False,
        "telemetry_source": "manual",
        "firmware_version": None,
        "last_sync_epoch": None,
        "last_sync_iso": None,
        "stale": True,
        "nozzles": {
            "left": {"diameter_mm": None, "material": None, "flow_variant": None, "provenance": "unavailable"},
            "right": {"diameter_mm": None, "material": None, "flow_variant": None, "provenance": "unavailable"},
        },
        "spare_nozzles": [],
        "ams_units": [],
        "external_spool": None,
        "build_plate": {"selected": None, "reported": None, "provenance": "unavailable", "requires_user_selection": True},
        "calibration_profiles": {},
        "preferences": {
            "use_loaded_only": False,
            "objective": "automatic",
            "min_visible_support_marks": True,
        },
    }


def load_printer_config(path: Path | None = None) -> dict[str, Any]:
    target = path or printer_config_path()
    if not target.is_file():
        return default_printer_config()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return _refresh_staleness(data)
    except (OSError, json.JSONDecodeError):
        pass
    return default_printer_config()


def save_printer_config(config: dict[str, Any], path: Path | None = None) -> dict[str, Any]:
    target = path or printer_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    # Strip any accidental credential keys before writing to disk.
    cleaned = {k: v for k, v in config.items() if k not in {"access_code", "password", "token", "lan_access_code"}}
    tmp = target.with_suffix(".json.tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        handle.write(json.dumps(cleaned, indent=2))
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, target)
    return cleaned


def _refresh_staleness(config: dict[str, Any], *, now_ts: float | None = None, stale_after_seconds: float = DEFAULT_STALE_AFTER_SECONDS) -> dict[str, Any]:
    out = dict(config)
    now = time.time() if now_ts is None else float(now_ts)
    sync_ts = out.get("last_sync_epoch")
    if sync_ts is None:
        out["stale"] = True
        return out
    age = now - float(sync_ts)
    out["stale"] = age > float(stale_after_seconds)
    out["sync_age_seconds"] = round(max(age, 0.0), 1)
    return out


def _merge_trays(previous: list[dict[str, Any]], incoming: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep a tray the new message does not mention. Empty fields do not wipe known values."""
    merged = {str(tray.get("tray_id")): dict(tray) for tray in previous if isinstance(tray, dict)}
    for tray in incoming:
        key = str(tray.get("tray_id"))
        prior = dict(merged.get(key) or {})
        for field, value in tray.items():
            if value is None or value == "":
                continue
            prior[field] = value
        if tray.get("occupied") is False and not tray.get("material"):
            prior["occupied"] = False
            prior["material"] = ""
        merged[key] = prior
    return list(merged.values())


def _normalize_tray(raw_tray: dict[str, Any], *, ams_id: str, nozzle_target: str | None) -> dict[str, Any]:
    remain_pct = raw_tray.get("remain")
    if remain_pct is not None:
        try:
            remain_pct = float(remain_pct)
            if remain_pct < 0:
                remain_pct = None
        except (TypeError, ValueError):
            remain_pct = None
    remain_grams = raw_tray.get("remaining_grams")
    if remain_grams is None and remain_pct is not None:
        remain_grams = round(1000.0 * (remain_pct / 100.0), 1)
    ftype = str(raw_tray.get("tray_type") or raw_tray.get("filament_type") or raw_tray.get("material") or "").strip()
    return {
        "ams_id": ams_id,
        "tray_id": str(raw_tray.get("id") or raw_tray.get("tray_id") or ""),
        "slot_label": f"AMS {ams_id} Slot {raw_tray.get('id', '?')}",
        "nozzle_target": nozzle_target,
        "routing_known": bool(nozzle_target),
        "occupied": bool(ftype),
        "ams_compatible": raw_tray.get("ams_compatible"),
        "brand": str(raw_tray.get("tray_sub_brands") or raw_tray.get("brand") or "Generic" if ftype else ""),
        "material": ftype.upper() if ftype else "",
        "color_hex": str(raw_tray.get("tray_color") or raw_tray.get("color") or ""),
        "color_name": str(raw_tray.get("color_name") or ""),
        "profile_id": str(raw_tray.get("tray_info_idx") or raw_tray.get("profile_id") or ""),
        "remaining_percent": remain_pct,
        "estimated_remaining_grams": remain_grams,
        "remaining_uncertainty": "Estimated from AMS spool rotation/tag; verify visually for tight jobs." if remain_grams is not None else "unavailable",
        "calibration_id": raw_tray.get("cali_idx") or raw_tray.get("calibration_id"),
        "k_value": raw_tray.get("k"),
        "provenance": "reported" if ftype else "unavailable",
    }


def normalize_h2d_telemetry(
    raw_payload: dict[str, Any] | None,
    *,
    manual_config: dict[str, Any] | None = None,
    now_ts: float | None = None,
    stale_after_seconds: float = DEFAULT_STALE_AFTER_SECONDS,
) -> dict[str, Any]:
    """Normalize local MQTT / Home Assistant / Bambu Studio H2D telemetry into persistent config."""
    base = dict(manual_config) if manual_config else default_printer_config()
    now = time.time() if now_ts is None else float(now_ts)
    if not raw_payload or not isinstance(raw_payload, dict):
        base["connection_status"] = "unavailable"
        return _refresh_staleness(base, now_ts=now, stale_after_seconds=stale_after_seconds)

    print_block = raw_payload.get("print") if isinstance(raw_payload.get("print"), dict) else raw_payload
    online = bool(print_block.get("online", True))
    sync_ts = float(raw_payload.get("timestamp_epoch") or now)

    # Nozzles: Bambu H2D reports extruder / nozzle_diameter or dual_nozzle array
    nozzles = dict(base.get("nozzles") or {})
    raw_nozzles = print_block.get("nozzles") or print_block.get("extruders") or {}
    for side in ("left", "right"):
        existing_side = dict(nozzles.get(side) or {"diameter_mm": None, "material": None, "flow_variant": None, "provenance": "unavailable"})
        reported_side = raw_nozzles.get(side) if isinstance(raw_nozzles, dict) else None
        if isinstance(reported_side, dict) and reported_side.get("diameter_mm") is not None:
            nozzles[side] = {
                "diameter_mm": float(reported_side["diameter_mm"]),
                "material": str(reported_side.get("material") or existing_side.get("material") or "hardened_steel"),
                "flow_variant": str(reported_side.get("flow_variant") or existing_side.get("flow_variant") or "standard"),
                "provenance": "reported",
            }
        else:
            nozzles[side] = existing_side

    # AMS units
    ams_units: list[dict[str, Any]] = []
    ams_raw = (print_block.get("ams") or {}).get("ams") if isinstance(print_block.get("ams"), dict) else print_block.get("ams_units")
    if isinstance(ams_raw, list):
        for unit in ams_raw:
            uid = str(unit.get("id") or len(ams_units))
            previous_units = {str(item.get("ams_id")): item for item in (base.get("ams_units") or []) if isinstance(item, dict)}
            previous_unit = previous_units.get(uid) or {}
            if unit.get("nozzle_target"):
                routing = str(unit["nozzle_target"])
                routing_known = True
            elif unit.get("extruder"):
                routing = str(unit["extruder"])
                routing_known = True
            elif not unit.get("routing_unreported") and previous_unit.get("routing_known") and previous_unit.get("nozzle_target"):
                routing = str(previous_unit["nozzle_target"])
                routing_known = True
            else:
                routing = None
                routing_known = False
            incoming_trays = [
                _normalize_tray(t, ams_id=uid, nozzle_target=routing)
                for t in (unit.get("tray") or unit.get("trays") or [])
                if isinstance(t, dict)
            ]
            trays = incoming_trays if unit.get("routing_unreported") else _merge_trays(previous_unit.get("trays") or [], incoming_trays)
            ams_units.append(
                {
                    "ams_id": uid,
                    "nozzle_target": routing,
                    "routing_known": routing_known,
                    "humidity_pct": unit.get("humidity_raw") or unit.get("humidity"),
                    "drying_active": bool(unit.get("dry_time") or unit.get("drying_active")),
                    "temp_c": unit.get("temp"),
                    "trays": trays,
                    "provenance": "reported",
                }
            )
    elif base.get("ams_units"):
        ams_units = list(base["ams_units"])

    ext_present = "vt_tray" in print_block or "external_spool" in print_block
    ext_spool = print_block.get("vt_tray") if "vt_tray" in print_block else print_block.get("external_spool")
    if isinstance(ext_spool, dict) and (ext_spool.get("tray_type") or ext_spool.get("material")):
        if ext_spool.get("nozzle_target"):
            ext_target = str(ext_spool["nozzle_target"])
            ext_known = True
        else:
            previous_ext = base.get("external_spool") if isinstance(base.get("external_spool"), dict) else {}
            if previous_ext.get("routing_known") and previous_ext.get("nozzle_target"):
                ext_target = str(previous_ext["nozzle_target"])
                ext_known = True
            else:
                ext_target = None
                ext_known = False
        external = _normalize_tray(ext_spool, ams_id="external", nozzle_target=ext_target)
        external["routing_known"] = ext_known
    elif ext_present:
        external = None
    else:
        external = base.get("external_spool")

    reported_plate = print_block.get("build_plate") or print_block.get("plate_type")
    manual_plate = (base.get("build_plate") or {}).get("selected")
    if reported_plate:
        plate_info = {
            "selected": str(reported_plate),
            "reported": str(reported_plate),
            "provenance": "reported",
            "requires_user_selection": False,
        }
    else:
        plate_info = {
            "selected": manual_plate,
            "reported": None,
            "provenance": "manually_configured" if manual_plate else "unavailable",
            "requires_user_selection": not bool(manual_plate),
        }

    out = dict(base)
    out.update(
        {
            "printer_model": str(print_block.get("model") or "Bambu Lab H2D"),
            "connection_status": "online" if online else "offline",
            "firmware_version": str(print_block.get("firmware") or base.get("firmware_version") or "") or None,
            "last_sync_epoch": sync_ts,
            "last_sync_iso": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(sync_ts)),
            "nozzles": nozzles,
            "ams_units": ams_units,
            "external_spool": external,
            "build_plate": plate_info,
            "connection_class": "submitted",
            "connection_verified": False,
        }
    )
    return _refresh_staleness(out, now_ts=now, stale_after_seconds=stale_after_seconds)


def _material_key_from_type(material_name: str) -> str:
    text = material_name.strip().lower().replace("-", "_").replace(" ", "_")
    if "support" in text:
        if "pla" in text and "petg" in text:
            return "support_pla_petg"
        if "abs" in text:
            return "support_abs"
        if "pla" in text:
            return "support_pla"
        return text
    if "pva" in text:
        return "pva"
    if "tpu" in text:
        return "tpu_90a" if "90" in text else "tpu_95a"
    if "pla" in text and "aero" in text:
        return "pla_aero"
    if "pla" in text and "cf" in text:
        return "pla_cf"
    if "pa" in text and "cf" in text:
        return "pa_cf"
    if "petg" in text and "cf" in text:
        return "petg_cf"
    if "asa" in text:
        return "asa"
    if "abs" in text:
        return "abs"
    if "petg" in text:
        return "petg"
    if "pla" in text:
        return "pla"
    return text or "pla"


def _loaded_spools(printer_config: dict[str, Any]) -> list[dict[str, Any]]:
    spools: list[dict[str, Any]] = []
    for unit in printer_config.get("ams_units") or []:
        for tray in unit.get("trays") or []:
            if tray.get("occupied") and tray.get("material"):
                spools.append(tray)
    ext = printer_config.get("external_spool")
    if isinstance(ext, dict) and ext.get("occupied") and ext.get("material"):
        spools.append(ext)
    return spools


def _material_suitable_for_brief(mat_key: str, brief: DesignBrief) -> tuple[bool, str]:
    """Profile guidance only. A pass is not a temperature, impact, or load certification."""
    try:
        rec = profile(mat_key)
    except KeyError:
        return False, f"No installed H2D filament profile for '{mat_key}'."
    temp_c = brief.operating_temp_c
    glass = None
    try:
        glass = float(rec.get("temperature_vitrification"))
    except (TypeError, ValueError):
        glass = None
    if temp_c is not None and glass is not None and float(temp_c) > glass + 10.0:
        return False, (
            f"{mat_key} lists a glass transition near {glass:.0f} C. "
            f"The requested {float(temp_c):.0f} C is above that profile guidance. This is not a certified temperature rating."
        )
    if brief.outdoor_exposure and mat_key in {"pla", "abs"}:
        return False, (
            f"{mat_key.upper()} is a poor match for outdoor exposure in the installed profile notes. "
            "This is material guidance, not a weathering certification."
        )
    if brief.required_flexibility == "flexible" and "tpu" not in mat_key:
        return False, f"{mat_key.upper()} is a rigid profile and does not satisfy a flexible request."
    if brief.required_flexibility == "rigid" and "tpu" in mat_key:
        return False, "This TPU profile is flexible and does not satisfy a rigid request."
    purpose = infer_purpose_kind(brief)
    if purpose == "functional" and brief.impact_resistance == "high" and mat_key == "pla":
        return False, "PLA is a brittle profile choice for a high-impact request. This is not an impact certification."
    return True, f"Matches installed profile {rec.get('profile')}. Suitability is profile guidance, not a certification."


def _color_match(spool: dict[str, Any], preferences: list[str]) -> str:
    if not preferences:
        return "not_requested"
    blob = " ".join(
        str(spool.get(key) or "")
        for key in ("color_hex", "color_name", "brand", "material")
    ).lower().replace("#", "")
    for pref in preferences:
        token = str(pref).lower().replace("#", "").strip()
        if token and token in blob:
            return "match"
    return "mismatch"


def _nozzle_accepts(spool: dict[str, Any], nozzles: dict[str, Any], need_hrc: float) -> tuple[bool, str]:
    side = spool.get("nozzle_target") if spool.get("routing_known") else None
    known = [entry for entry in (nozzles or {}).values() if isinstance(entry, dict) and entry.get("material")]
    targets = [nozzles.get(side)] if side in {"left", "right"} else known
    targets = [entry for entry in targets if isinstance(entry, dict)]
    if need_hrc < 40:
        return True, "No hardened-nozzle requirement in the installed profile."
    if not targets:
        return False, "Nozzle material is unknown, so hardened-nozzle compatibility cannot be confirmed."
    if any(entry.get("material") in {"hardened_steel", "tungsten_carbide"} for entry in targets):
        return True, "An installed hardened/tungsten-carbide nozzle can run this profile."
    return False, "The installed nozzle is not hardened steel, which this profile requests."


SUPPORT_MATERIAL_COMPATIBILITY: dict[str, list[dict[str, Any]]] = {
    "pla": [
        {"key": "support_pla", "kind": "breakaway", "role": "interface_or_full", "note": "Bambu Support For PLA"},
        {"key": "support_pla_petg", "kind": "breakaway", "role": "interface_or_full", "note": "Bambu Support For PLA/PETG"},
        {"key": "pva", "kind": "soluble", "role": "interface_or_full", "note": "Water-soluble PVA (keep dry)"},
        {"key": "petg", "kind": "interface_only", "role": "interface", "note": "PETG non-bonding interface for PLA"},
    ],
    "petg": [
        {"key": "support_pla_petg", "kind": "breakaway", "role": "interface_or_full", "note": "Bambu Support For PLA/PETG"},
        {"key": "pla", "kind": "interface_only", "role": "interface", "note": "PLA non-bonding interface for PETG"},
    ],
    "abs": [
        {"key": "support_abs", "kind": "breakaway", "role": "interface_or_full", "note": "Bambu Support For ABS"},
    ],
    "asa": [
        {"key": "support_abs", "kind": "breakaway", "role": "interface_or_full", "note": "Bambu Support For ABS (compatible with ASA)"},
    ],
}


def recommend_support_filament(
    model_material: str,
    printer_config: dict[str, Any],
    *,
    support_policy: str = "automatic",
) -> dict[str, Any]:
    """Match compatible support/interface filaments against live H2D/AMS inventory."""
    mat = str(model_material or "pla").lower().strip()
    if support_policy in {"strict_support_free", "prefer_support_free"}:
        return {
            "mode": "none" if support_policy == "strict_support_free" else "same_material_if_needed",
            "compatible_options": [],
            "loaded_match": None,
            "manual_bambu_preparation_required": False,
            "note": f"Support policy '{support_policy}' avoids dedicated support material.",
        }
    options = SUPPORT_MATERIAL_COMPATIBILITY.get(mat, [])
    spools = [s for s in _loaded_spools(printer_config) if s.get("occupied")]
    loaded_match = None
    for opt in options:
        for sp in spools:
            sp_key = _material_key_from_type(str(sp.get("brand") or sp.get("material") or ""))
            if sp_key == opt["key"] and sp_key != mat:
                loaded_match = {**opt, "spool": sp}
                break
        if loaded_match:
            break
    if support_policy == "dedicated_support_material" and not loaded_match and not options:
        return {
            "mode": "same_material_fallback",
            "compatible_options": [],
            "loaded_match": None,
            "manual_bambu_preparation_required": False,
            "note": f"No dedicated support filament is listed for '{mat}'; using same-material supports.",
        }
    return {
        "mode": "dedicated_interface" if loaded_match else "same_material",
        "compatible_options": options,
        "loaded_match": loaded_match,
        "manual_bambu_preparation_required": bool(loaded_match),
        "note": (
            f"Compatible support filament '{loaded_match['spool'].get('brand')}' is loaded; "
            "dual-material H2D slicing requires manual Bambu Studio GUI preparation."
            if loaded_match
            else "No dedicated support filament loaded; using ordinary same-material supports."
        ),
    }


def recommend_loaded_material(
    brief: DesignBrief,
    printer_config: dict[str, Any],
    *,
    use_loaded_only: bool = False,
    estimated_grams: float | None = None,
) -> dict[str, Any]:
    """Match an exact loaded filament. Unknown remaining quantity is not treated as enough."""
    spools = _loaded_spools(printer_config)
    nozzles = printer_config.get("nozzles") or {}
    preferred = [_material_key_from_type(m) for m in (brief.material_preferences or []) if m]
    if not preferred and brief.material:
        requested = _material_key_from_type(brief.material)
        requested_ok, _requested_reason = _material_suitable_for_brief(requested, brief)
        if requested_ok:
            preferred = [requested]
    colors = list(brief.color_preferences or [])
    stale = bool(printer_config.get("stale"))

    candidates: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []
    rejected: list[dict[str, str]] = []
    for spool in spools:
        variant = str(spool.get("brand") or spool.get("material") or "")
        mat_key = _material_key_from_type(f"{variant} {spool.get('material') or ''}")
        ok, reason = _material_suitable_for_brief(mat_key, brief)
        slot = str(spool.get("slot_label") or spool.get("ams_id"))
        if not ok:
            rejected.append({"slot": slot, "material": mat_key, "variant": variant, "reason": reason})
            continue
        rec = profile(mat_key)
        need_hrc = float(rec.get("required_nozzle_HRC") or 0)
        nozzle_ok, nozzle_reason = _nozzle_accepts(spool, nozzles, need_hrc)
        if not nozzle_ok:
            rejected.append({"slot": slot, "material": mat_key, "variant": variant, "reason": nozzle_reason})
            continue
        ams_flag = spool.get("ams_compatible")
        if ams_flag is False and str(spool.get("ams_id")) != "external":
            rejected.append({"slot": slot, "material": mat_key, "variant": variant, "reason": "This filament variant is marked AMS-incompatible."})
            continue
        if preferred and mat_key not in preferred:
            rejected.append({"slot": slot, "material": mat_key, "variant": variant, "reason": "Loaded filament is a different material from the one requested."})
            continue
        color_state = _color_match(spool, colors)
        if colors and color_state != "match":
            rejected.append({"slot": slot, "material": mat_key, "variant": variant, "reason": "Loaded color does not match the requested color."})
            continue
        rem_g = spool.get("estimated_remaining_grams")
        quantity = "unknown" if rem_g is None else "known"
        if estimated_grams is not None and rem_g is not None and float(rem_g) < float(estimated_grams):
            rejected.append({"slot": slot, "material": mat_key, "variant": variant, "reason": "Remaining filament is below the estimated requirement."})
            continue
        row = {
            "material_key": mat_key,
            "variant": variant,
            "spool": spool,
            "quantity": quantity,
            "sufficient_estimated": False if rem_g is None else True,
            "color": color_state,
            "ams_compatibility": "unknown" if ams_flag is None else bool(ams_flag),
            "calibration_id": spool.get("calibration_id"),
            "reason": reason,
            "score": (20 if mat_key in preferred else 0) + (5 if quantity == "known" else 0),
        }
        if rem_g is None and estimated_grams is not None:
            unresolved.append(row)
        else:
            candidates.append(row)

    candidates.sort(key=lambda item: item["score"], reverse=True)
    base = {
        "rejected_loaded": rejected,
        "unresolved_quantity": unresolved,
        "estimated_filament_grams": estimated_grams,
        "material_budget_grams": brief.material_limit_grams,
        "inventory_stale": stale,
        "certification": "none",
    }
    if stale and (candidates or unresolved):
        return {
            **base,
            "status": "blocker",
            "blocker": "inventory_stale",
            "recommended_material": (candidates or unresolved)[0]["material_key"],
            "assigned_spool": None,
            "backups": [],
            "missing_materials": [],
            "reason": "Printer inventory is stale. A loaded spool is not treated as a current match until telemetry is refreshed.",
        }
    if candidates:
        chosen = candidates[0]
        return {
            **base,
            "status": "loaded_match",
            "recommended_material": chosen["material_key"],
            "assigned_spool": chosen["spool"],
            "backups": candidates[1:3],
            "missing_materials": [],
            "remaining_uncertainty": chosen["spool"].get("remaining_uncertainty"),
            "reason": chosen["reason"],
        }
    purpose = infer_purpose_kind(brief)
    fallback_key = preferred[0] if preferred else ("petg" if purpose in {"functional", "precision"} else "pla")
    ok_fb, fb_reason = _material_suitable_for_brief(fallback_key, brief)
    if not ok_fb:
        for alt in ("asa", "petg", "pa_cf", "tpu_95a", "pla"):
            ok_alt, alt_reason = _material_suitable_for_brief(alt, brief)
            if ok_alt:
                fallback_key = alt
                fb_reason = alt_reason
                break
    return {
        **base,
        "status": "blocker",
        "blocker": "no_suitable_loaded_material" if use_loaded_only else "load_recommended_material",
        "recommended_material": fallback_key,
        "assigned_spool": None,
        "backups": [],
        "missing_materials": [fallback_key],
        "reason": f"No loaded filament satisfies the request ({fb_reason}). An unsuitable loaded spool is not substituted.",
    }


def plan_dual_nozzle_assignment(
    parts: list[dict[str, Any]],
    printer_config: dict[str, Any],
) -> dict[str, Any]:
    """Assign parts to H2D left/right nozzles and AMS slots, minimizing swaps and purge."""
    limits = h2d()["build_volume_mm"]
    nozzles = printer_config.get("nozzles") or {}
    spools = _loaded_spools(printer_config)
    assignments: list[dict[str, Any]] = []
    materials_used: list[str] = []
    warnings: list[str] = []

    for part in parts:
        pname = str(part.get("name") or "part")
        mat = _material_key_from_type(str(part.get("material") or "pla"))
        materials_used.append(mat)
        size = tuple(float(v) for v in (part.get("printable_size_mm") or (0, 0, 0)))
        # Match loaded spool first
        matched_spool = next(
            (s for s in spools if _material_key_from_type(f"{s.get('brand') or ''} {s.get('material') or ''}") == mat),
            None,
        )
        reported_side = None
        if matched_spool and matched_spool.get("routing_known") is not False and matched_spool.get("nozzle_target") in {"left", "right"}:
            reported_side = str(matched_spool["nozzle_target"])
        if reported_side is None:
            warnings.append(f"{pname}: nozzle routing is unknown, so no left/right side was assigned.")
            fits = None
            diameter = None
        else:
            vol = limits["both_nozzles_shared"] if len(set(materials_used)) > 1 else (
                limits["right_nozzle_only"] if reported_side == "right" else limits["left_nozzle_only"]
            )
            fits = size[0] <= vol["x"] and size[1] <= vol["y"] and size[2] <= vol["z"]
            if not fits:
                warnings.append(f"{pname} ({size}) exceeds the {reported_side} nozzle envelope ({vol['x']}x{vol['y']}x{vol['z']}).")
            diameter = (nozzles.get(reported_side) or {}).get("diameter_mm")
        assignments.append(
            {
                "part": pname,
                "material": mat,
                "nozzle": reported_side,
                "routing_known": reported_side is not None,
                "nozzle_diameter_mm": diameter,
                "spool_slot": matched_spool.get("slot_label") if matched_spool else None,
                "fits_assigned_region": fits,
            }
        )

    unique_mats = list(dict.fromkeys(materials_used))
    compat_ok, compat_detail = materials_compatible(unique_mats) if unique_mats else (True, "Single material.")
    if not compat_ok:
        warnings.append(compat_detail)

    return {
        "assignments": assignments,
        "unique_materials": unique_mats,
        "estimated_tool_changes": max(len(unique_mats) - 1, 0),
        "materials_compatible": compat_ok,
        "compatibility_detail": compat_detail,
        "warnings": warnings,
        "bambu_assignment_verified": False,
        "note": "Nozzle and AMS assignments are planned only; verify them in Bambu Studio after slicing.",
    }


def prepare_bambu_project_record(
    project: Path,
    *,
    geometry_revision: str,
    printer_config: dict[str, Any],
    selected_config: dict[str, Any],
    slicer_version: str | None = None,
    slicing_evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Write a prepared-project record tying geometry, hardware config, calibration, and slicing evidence."""
    evidence = slicing_evidence or {}
    record = {
        "schema_version": "1.1",
        "project": project.name,
        "geometry_revision": geometry_revision,
        "geometry_checksum": evidence.get("geometry_checksum") or evidence.get("artifact_sha256"),
        "manufacturing_transform": evidence.get("manufacturing_transform"),
        "printer_model": printer_config.get("printer_model", "Bambu Lab H2D"),
        "printer_config_snapshot": {
            "connection_class": printer_config.get("connection_class"),
            "firmware_version": printer_config.get("firmware_version"),
            "stale": printer_config.get("stale"),
        },
        "build_plate": (printer_config.get("build_plate") or {}).get("selected"),
        "nozzles": printer_config.get("nozzles"),
        "filament_assignments": [selected_config.get("material")] if selected_config.get("material") else [],
        "selected_configuration": selected_config,
        "calibration_profiles": printer_config.get("calibration_profiles") or {},
        "calibration_modified": False,
        "inventory_identity": inventory_identity(printer_config),
        "process_settings": selected_config.get("supported_process_overrides"),
        "slicer_version": slicer_version or "unverified",
        "sliced_artifact_checksum": evidence.get("sliced_3mf_sha256"),
        "slicing_evidence": slicing_evidence,
        "slicer_verified": bool(evidence.get("verified")),
        "auto_print_permitted": False,
    }
    reports = project / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "prepared_project.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    history = reports / "prepared_history"
    history.mkdir(parents=True, exist_ok=True)
    (history / f"{geometry_revision}.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    return record


def inventory_identity(config: dict[str, Any]) -> list:
    return [
        list(row) for row in sorted((str(s.get("slot_label")), str(s.get("material")), str(s.get("brand")),
                                     str(s.get("color_hex")), str(s.get("nozzle_target")), bool(s.get("routing_known")))
                                    for s in _loaded_spools(config))
    ]


def recheck_prepared_project(record: dict[str, Any], current_printer_config: dict[str, Any]) -> dict[str, Any]:
    """Verify before opening that installed nozzles and plate still match the prepared project."""
    mismatches: list[str] = []
    prep_plate = record.get("build_plate")
    curr_plate = (current_printer_config.get("build_plate") or {}).get("selected")
    if "inventory_identity" in record and record["inventory_identity"] != inventory_identity(current_printer_config):
        mismatches.append("Filament inventory or routing changed.")
    if record.get("calibration_profiles", {}) != (current_printer_config.get("calibration_profiles") or {}):
        mismatches.append("Calibration changed.")
    if prep_plate != curr_plate:
        mismatches.append(f"Build plate changed from '{prep_plate}' to '{curr_plate}'.")
    prep_nozzles = record.get("nozzles") or {}
    curr_nozzles = current_printer_config.get("nozzles") or {}
    for side in ("left", "right"):
        pd = (prep_nozzles.get(side) or {}).get("diameter_mm")
        cd = (curr_nozzles.get(side) or {}).get("diameter_mm")
        for key in ("material", "flow_variant"):
            if (prep_nozzles.get(side) or {}).get(key) != (curr_nozzles.get(side) or {}).get(key):
                mismatches.append(f"{side} nozzle {key} changed.")
        if pd != cd:
            mismatches.append(f"{side} nozzle changed from {pd} mm to {cd} mm.")
    if current_printer_config.get("stale"):
        mismatches.append("Printer inventory is stale; sync or confirm hardware before opening.")
    prepared_checksum = record.get("geometry_checksum")
    live_checksum = current_printer_config.get("geometry_checksum")
    if prepared_checksum and live_checksum and prepared_checksum != live_checksum:
        mismatches.append("Published geometry changed after this project was prepared.")
    wanted = [str(item) for item in (record.get("filament_assignments") or []) if item]
    loaded = {
        _material_key_from_type(f"{spool.get('brand') or ''} {spool.get('material') or ''}")
        for spool in _loaded_spools(current_printer_config)
    }
    if wanted and loaded:
        for material in wanted:
            if _material_key_from_type(material) not in loaded:
                mismatches.append(f"Prepared filament {material} is not in the current inventory.")
    return {"ok": len(mismatches) == 0, "mismatches": mismatches, "previous_project_retained": True}


def credentials_path() -> Path:
    """Printer credentials stay outside the repository."""
    appdata = os.environ.get("APPDATA") or str(Path.home())
    return Path(appdata) / "AI-3D-Design" / "printer_credentials.json"


def load_credentials() -> dict[str, Any]:
    path = credentials_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_credentials(payload: dict[str, Any]) -> Path:
    """Persist read-only printer credentials outside the repository. Never commit secrets."""
    path = credentials_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = load_credentials()
    merged = {**existing, **payload}
    path.write_text(json.dumps(merged, indent=2), encoding="utf-8")
    return path


def printer_credential_status() -> dict[str, Any]:
    """Summarize credential presence without exposing access codes or tokens."""
    creds = load_credentials()
    mqtt = creds.get("mqtt") if isinstance(creds.get("mqtt"), dict) else {}
    ha = creds.get("home_assistant") if isinstance(creds.get("home_assistant"), dict) else {}
    return {
        "credentials_file": str(credentials_path()),
        "exists": credentials_path().is_file(),
        "mqtt_configured": bool(mqtt.get("host") and mqtt.get("serial") and mqtt.get("access_code")),
        "home_assistant_configured": bool((ha.get("base_url") or ha.get("url")) and ha.get("token")),
    }


def fetch_printer_telemetry(config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Read-only telemetry. Fixture and manual results are never marked as a live connection."""
    current = dict(config or load_printer_config())
    source = str(current.get("telemetry_source") or "manual")
    if source == "direct_mqtt":
        return _fetch_direct_mqtt(current)
    if source == "home_assistant":
        return _fetch_home_assistant(current)
    if source == "fixture":
        return _fetch_fixture(current)
    current["connection_class"] = "manual"
    current["connection_verified"] = False
    current["telemetry_source"] = "manual"
    return current


def _fetch_fixture(current: dict[str, Any]) -> dict[str, Any]:
    path = current.get("fixture_path")
    if not path or not Path(str(path)).is_file():
        out = dict(current)
        out["connection_class"] = "fixture"
        out["connection_verified"] = False
        out["connection_error"] = "Fixture telemetry was requested but fixture_path is missing."
        return out
    payload = json.loads(Path(str(path)).read_text(encoding="utf-8"))
    merged = normalize_h2d_telemetry(payload, manual_config=current)
    merged["connection_class"] = "fixture"
    merged["connection_verified"] = False
    merged["telemetry_source"] = "fixture"
    merged["live_connection"] = False
    return merged


def _fetch_direct_mqtt(current: dict[str, Any]) -> dict[str, Any]:
    creds = (load_credentials().get("mqtt") or {}) if isinstance(load_credentials().get("mqtt"), dict) else {}
    host = creds.get("host")
    serial = creds.get("serial")
    access = creds.get("access_code")
    out = dict(current)
    out["connection_verified"] = False
    if not host or not serial or not access:
        out["connection_class"] = "unavailable"
        out["connection_error"] = "Direct MQTT needs host, serial, and access_code in the credentials file outside the repository."
        return out
    try:
        import paho.mqtt.client as mqtt
    except ImportError:
        out["connection_class"] = "unavailable"
        out["connection_error"] = "paho-mqtt is not installed. Direct read-only MQTT is unavailable."
        return out
    received: list[dict[str, Any]] = []

    def _on_message(_client, _userdata, message) -> None:
        try:
            body = json.loads(message.payload.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError):
            return
        if isinstance(body, dict):
            received.append(body)

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.username_pw_set("bblp", str(access))
    client.tls_set()
    client.on_message = _on_message
    try:
        client.connect(str(host), int(creds.get("port") or 8883), keepalive=15)
        client.subscribe(f"device/{serial}/report")
        client.loop_start()
        deadline = time.time() + 5.0
        while time.time() < deadline and not received:
            time.sleep(0.1)
        client.loop_stop()
        client.disconnect()
    except Exception as exc:
        out["connection_class"] = "unavailable"
        out["connection_error"] = f"Direct MQTT read failed: {exc.__class__.__name__}"
        return out
    if not received:
        out["connection_class"] = "unavailable"
        out["connection_error"] = "Direct MQTT connected but no report arrived. No printer command was sent."
        return out
    merged = normalize_h2d_telemetry(received[-1], manual_config=current)
    merged["connection_class"] = "live_direct"
    merged["connection_verified"] = True
    merged["telemetry_source"] = "direct_mqtt"
    merged.pop("connection_error", None)
    return merged


def _ha_nozzle_info(size_raw: Any, type_raw: Any) -> dict[str, Any]:
    try:
        diam = float(size_raw)
    except (TypeError, ValueError):
        return {}
    t_low = str(type_raw or "").lower()
    mat = "tungsten_carbide" if "tungsten" in t_low else ("hardened_steel" if "hardened" in t_low else "stainless_steel")
    flow = "high_flow" if "high_flow" in t_low or "hf" in t_low else "standard"
    return {"diameter_mm": diam, "material": mat, "flow_variant": flow}


def _ha_material_type(name: str) -> str:
    low = name.lower()
    for key, mat in (
        ("petg-cf", "PETG-CF"),
        ("petg", "PETG"),
        ("pla-cf", "PLA-CF"),
        ("pla", "PLA"),
        ("tpu", "TPU"),
        ("abs", "ABS"),
        ("asa", "ASA"),
        ("pa6", "PA6-CF"),
        ("paht", "PAHT-CF"),
        ("pc", "PC"),
    ):
        if key in low:
            return mat
    return name


def _build_ha_bambulab_payload(states: list[dict[str, Any]], *, prefix: str | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """Aggregate ha-bambulab multi-entity `/api/states` list into a normalize_h2d_telemetry payload."""
    import re

    by_id = {str(s.get("entity_id") or ""): s for s in states if isinstance(s, dict) and s.get("entity_id")}
    resolved_prefix = prefix
    if not resolved_prefix:
        for eid in by_id:
            m = re.match(r"^sensor\.(.+?)_(?:left_nozzle_size|serial_number|active_tray)$", eid)
            if m:
                resolved_prefix = m.group(1)
                break
    if not resolved_prefix:
        return {}, {}

    def _st(suffix: str) -> tuple[str | None, dict[str, Any]]:
        for dom in ("sensor", "binary_sensor"):
            ent = by_id.get(f"{dom}.{resolved_prefix}_{suffix}")
            if isinstance(ent, dict):
                val = ent.get("state")
                return (None if val in (None, "unknown", "unavailable") else str(val)), dict(ent.get("attributes") or {})
        return None, {}

    online_val, _ = _st("online")
    l_size, _ = _st("left_nozzle_size")
    l_type, _ = _st("left_nozzle_type")
    r_size, _ = _st("right_nozzle_size")
    r_type, _ = _st("right_nozzle_type")
    bed_val, _ = _st("print_bed_type")
    name_val, _ = _st("printer_name")
    serial_val, _ = _st("serial_number")

    nozzles: dict[str, Any] = {}
    if l_size is not None:
        nozzles["left"] = _ha_nozzle_info(l_size, l_type)
    if r_size is not None:
        nozzles["right"] = _ha_nozzle_info(r_size, r_type)

    # Group AMS trays: sensor.<prefix>_ams_<N>_tray_<T>
    ams_map: dict[str, list[dict[str, Any]]] = {}
    tray_pat = re.compile(rf"^sensor\.{re.escape(resolved_prefix)}_ams_(\d+)_tray_(\d+)$")
    for eid, ent in sorted(by_id.items()):
        m = tray_pat.match(eid)
        if not m:
            continue
        ams_id, slot_id = m.group(1), m.group(2)
        state_val = str(ent.get("state") or "")
        attrs = ent.get("attributes") or {}
        if attrs.get("empty") or state_val.lower() in {"empty", "unknown", "unavailable", ""}:
            tray_dict = {"id": slot_id, "tray_type": None, "empty": True}
        else:
            tray_dict = {
                "id": slot_id,
                "tray_type": _ha_material_type(state_val),
                "tray_sub_brands": state_val,
                "tray_color": attrs.get("color"),
                "remaining_grams": attrs.get("remaining_weight_g"),
                "active": bool(attrs.get("active")),
                "filament_id": attrs.get("filament_id"),
            }
        ams_map.setdefault(ams_id, []).append(tray_dict)

    ams_units = [
        {
            "id": ams_id,
            "routing_unreported": True,
            "trays": trays,
        }
        for ams_id, trays in sorted(ams_map.items())
    ]

    ext_val, ext_attrs = _st("externalspool_external_spool")
    external_spool = None
    if ext_val and not ext_attrs.get("empty") and ext_val.lower() not in {"empty", "unknown", "unavailable"}:
        external_spool = {
            "id": "external",
            "tray_type": _ha_material_type(ext_val),
            "tray_sub_brands": ext_val,
            "tray_color": ext_attrs.get("color"),
            "active": bool(ext_attrs.get("active")),
        }

    plate_map = {"textured_plate": "textured_pei", "cool_plate": "cool_plate", "eng_plate": "engineering_plate", "hot_plate": "smooth_pei"}
    payload: dict[str, Any] = {
        "online": (online_val == "on") if online_val is not None else True,
        "nozzles": nozzles,
        "ams_units": ams_units,
        "build_plate": plate_map.get(str(bed_val or "").lower(), bed_val),
    }
    if external_spool is not None:
        payload["external_spool"] = external_spool
    meta = {"prefix": resolved_prefix, "printer_name": name_val, "serial_number": serial_val}
    return payload, meta


def _fetch_home_assistant(current: dict[str, Any]) -> dict[str, Any]:
    import urllib.request

    creds = load_credentials().get("home_assistant") if isinstance(load_credentials().get("home_assistant"), dict) else {}
    base = str((creds or {}).get("base_url") or (creds or {}).get("url") or "")
    token = str((creds or {}).get("token") or "")
    entity = str((creds or {}).get("entity_id") or "")
    out = dict(current)
    out["connection_verified"] = False
    if not base or not token:
        out["connection_class"] = "unavailable"
        out["connection_error"] = "Home Assistant needs base_url (or url) and token in the credentials file."
        return out

    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
    if entity:
        request = urllib.request.Request(base.rstrip("/") + "/api/states/" + entity, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except Exception as exc:
            out["connection_class"] = "unavailable"
            out["connection_error"] = f"Home Assistant read failed: {exc.__class__.__name__}"
            return out
        attributes = payload.get("attributes") if isinstance(payload, dict) else None
        if not isinstance(attributes, dict):
            out["connection_class"] = "unavailable"
            out["connection_error"] = "Home Assistant entity did not include telemetry attributes."
            return out
        merged = normalize_h2d_telemetry(attributes, manual_config=current)
        merged["connection_class"] = "live_home_assistant"
        merged["connection_verified"] = True
        merged["telemetry_source"] = "home_assistant"
        return merged

    request = urllib.request.Request(base.rstrip("/") + "/api/states", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            states = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        out["connection_class"] = "unavailable"
        out["connection_error"] = f"Home Assistant read failed: {exc.__class__.__name__}"
        return out
    if not isinstance(states, list):
        out["connection_class"] = "unavailable"
        out["connection_error"] = "Home Assistant /api/states did not return a list."
        return out
    agg_payload, meta = _build_ha_bambulab_payload(states, prefix=(creds or {}).get("prefix"))
    if not agg_payload:
        out["connection_class"] = "unavailable"
        out["connection_error"] = "No Bambu Lab H2D entities found in Home Assistant /api/states."
        return out
    merged = normalize_h2d_telemetry(agg_payload, manual_config=current)
    merged["connection_class"] = "live_home_assistant"
    merged["connection_verified"] = True
    merged["telemetry_source"] = "home_assistant"
    merged["live_connection"] = True
    if meta.get("printer_name"):
        merged["printer_name"] = meta["printer_name"]
    if meta.get("serial_number"):
        merged["serial_number"] = meta["serial_number"]
    return merged
