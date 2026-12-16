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
        "occupied": bool(ftype),
        "brand": str(raw_tray.get("tray_sub_brands") or raw_tray.get("brand") or "Generic" if ftype else ""),
        "material": ftype.upper() if ftype else "",
        "color_hex": str(raw_tray.get("tray_color") or raw_tray.get("color") or ""),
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
            routing = str(unit.get("nozzle_target") or unit.get("extruder") or "left")
            trays = [
                _normalize_tray(t, ams_id=uid, nozzle_target=routing)
                for t in (unit.get("tray") or unit.get("trays") or [])
                if isinstance(t, dict)
            ]
            ams_units.append(
                {
                    "ams_id": uid,
                    "nozzle_target": routing,
                    "humidity_pct": unit.get("humidity_raw") or unit.get("humidity"),
                    "drying_active": bool(unit.get("dry_time") or unit.get("drying_active")),
                    "temp_c": unit.get("temp"),
                    "trays": trays,
                    "provenance": "reported",
                }
            )
    elif base.get("ams_units"):
        ams_units = list(base["ams_units"])

    ext_spool = print_block.get("vt_tray") or print_block.get("external_spool")
    if isinstance(ext_spool, dict) and (ext_spool.get("tray_type") or ext_spool.get("material")):
        external = _normalize_tray(ext_spool, ams_id="external", nozzle_target=str(ext_spool.get("nozzle_target") or "right"))
    else:
        external = base.get("external_spool")

    reported_plate = print_block.get("build_plate") or print_block.get("plate_type")
    manual_plate = (base.get("build_plate") or {}).get("selected")
    if reported_plate:
        plate_info = {
            "selected": manual_plate or str(reported_plate),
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
        }
    )
    return _refresh_staleness(out, now_ts=now, stale_after_seconds=stale_after_seconds)


def _material_key_from_type(material_name: str) -> str:
    text = material_name.strip().lower().replace("-", "_").replace(" ", "_")
    if "tpu" in text:
        return "tpu_95a"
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
    try:
        rec = profile(mat_key)
    except KeyError:
        return False, f"No installed H2D filament profile for '{mat_key}'."
    temp_c = brief.operating_temp_c
    if temp_c is not None:
        if mat_key == "pla" and temp_c > 50.0:
            return False, f"PLA softens above ~55 C and is unsuitable for {temp_c:.0f} C operating temperature."
        if mat_key == "petg" and temp_c > 75.0:
            return False, f"PETG is unsuitable for {temp_c:.0f} C operating temperature; use ASA/ABS/PA-CF."
    if brief.outdoor_exposure and mat_key in {"pla", "abs"}:
        return False, f"{mat_key.upper()} degrades under UV/outdoor exposure; prefer ASA or PETG."
    if brief.required_flexibility == "flexible" and "tpu" not in mat_key:
        return False, f"{mat_key.upper()} is rigid and cannot satisfy a flexible requirement."
    if brief.required_flexibility == "rigid" and "tpu" in mat_key:
        return False, "TPU is flexible and unsuitable for a rigid structural part."
    purpose = infer_purpose_kind(brief)
    if purpose == "functional" and brief.impact_resistance == "high" and mat_key == "pla":
        return False, "Standard PLA is brittle for high-impact functional use."
    return True, f"Compatible with profile {rec.get('profile')}."


def recommend_loaded_material(
    brief: DesignBrief,
    printer_config: dict[str, Any],
    *,
    use_loaded_only: bool = False,
    estimated_grams: float | None = None,
) -> dict[str, Any]:
    """Recommend material from installed AMS/external spools without unsafe substitution."""
    spools = _loaded_spools(printer_config)
    nozzles = printer_config.get("nozzles") or {}
    preferred = [_material_key_from_type(m) for m in (brief.material_preferences or []) if m]
    if not preferred and brief.material:
        preferred = [_material_key_from_type(brief.material)]

    candidates: list[dict[str, Any]] = []
    rejected: list[dict[str, str]] = []
    for spool in spools:
        mat_key = _material_key_from_type(str(spool["material"]))
        ok, reason = _material_suitable_for_brief(mat_key, brief)
        if not ok:
            rejected.append({"slot": str(spool.get("slot_label") or spool.get("ams_id")), "material": mat_key, "reason": reason})
            continue
        # Check nozzle HRC compatibility for CF/GF
        rec = profile(mat_key)
        need_hrc = float(rec.get("required_nozzle_HRC") or 0)
        target_side = str(spool.get("nozzle_target") or "left")
        nozzle_info = nozzles.get(target_side) or {}
        if need_hrc >= 40 and nozzle_info.get("material") not in {None, "hardened_steel"}:
            rejected.append({"slot": str(spool.get("slot_label")), "material": mat_key, "reason": "Requires hardened steel nozzle."})
            continue
        # TPU should not be fed from standard AMS
        if "tpu" in mat_key and str(spool.get("ams_id")) != "external":
            rejected.append({"slot": str(spool.get("slot_label")), "material": mat_key, "reason": "TPU must use external spool / direct-drive, not AMS."})
            continue
        sufficient = True
        rem_g = spool.get("estimated_remaining_grams")
        if estimated_grams is not None and rem_g is not None and float(rem_g) < float(estimated_grams):
            sufficient = False
        score = 0
        if mat_key in preferred:
            score += 20
        if sufficient:
            score += 10
        candidates.append(
            {
                "material_key": mat_key,
                "spool": spool,
                "sufficient_estimated": sufficient,
                "reason": reason,
                "score": score,
            }
        )

    candidates.sort(key=lambda c: c["score"], reverse=True)
    if candidates:
        chosen = candidates[0]
        return {
            "status": "loaded_match",
            "recommended_material": chosen["material_key"],
            "assigned_spool": chosen["spool"],
            "backups": candidates[1:3],
            "rejected_loaded": rejected,
            "missing_materials": [],
            "remaining_uncertainty": chosen["spool"].get("remaining_uncertainty"),
        }

    # No loaded spool is suitable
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
        "status": "missing_suitable_loaded_material" if use_loaded_only else "load_recommended_material",
        "recommended_material": fallback_key,
        "assigned_spool": None,
        "backups": [],
        "rejected_loaded": rejected,
        "missing_materials": [fallback_key],
        "reason": f"No currently loaded filament satisfies requirements ({fb_reason}). Do not substitute an unsuitable loaded spool.",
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
        matched_spool = next((s for s in spools if _material_key_from_type(str(s.get("material"))) == mat), None)
        if "tpu" in mat:
            side = "right"
        elif matched_spool and matched_spool.get("nozzle_target") in {"left", "right"}:
            side = str(matched_spool["nozzle_target"])
        else:
            side = "left" if len(set(materials_used)) <= 1 else "right"
        # Volume check against assigned nozzle
        vol = limits["both_nozzles_shared"] if len(set(materials_used)) > 1 else (
            limits["right_nozzle_only"] if side == "right" else limits["left_nozzle_only"]
        )
        fits = size[0] <= vol["x"] and size[1] <= vol["y"] and size[2] <= vol["z"]
        if not fits:
            warnings.append(f"{pname} ({size}) exceeds {side} nozzle / shared envelope ({vol['x']}x{vol['y']}x{vol['z']}).")
        assignments.append(
            {
                "part": pname,
                "material": mat,
                "nozzle": side,
                "nozzle_diameter_mm": (nozzles.get(side) or {}).get("diameter_mm"),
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
    record = {
        "schema_version": "1.0",
        "project": project.name,
        "geometry_revision": geometry_revision,
        "printer_model": printer_config.get("printer_model", "Bambu Lab H2D"),
        "build_plate": (printer_config.get("build_plate") or {}).get("selected"),
        "nozzles": printer_config.get("nozzles"),
        "selected_configuration": selected_config,
        "calibration_profiles": printer_config.get("calibration_profiles") or {},
        "slicer_version": slicer_version or "unverified",
        "slicing_evidence": slicing_evidence,
        "slicer_verified": bool((slicing_evidence or {}).get("verified")),
        "auto_print_permitted": False,
    }
    reports = project / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "prepared_project.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    return record


def recheck_prepared_project(record: dict[str, Any], current_printer_config: dict[str, Any]) -> dict[str, Any]:
    """Verify before opening that installed nozzles and plate still match the prepared project."""
    mismatches: list[str] = []
    prep_plate = record.get("build_plate")
    curr_plate = (current_printer_config.get("build_plate") or {}).get("selected")
    if prep_plate and curr_plate and prep_plate != curr_plate:
        mismatches.append(f"Build plate changed from '{prep_plate}' to '{curr_plate}'.")
    prep_nozzles = record.get("nozzles") or {}
    curr_nozzles = current_printer_config.get("nozzles") or {}
    for side in ("left", "right"):
        pd = (prep_nozzles.get(side) or {}).get("diameter_mm")
        cd = (curr_nozzles.get(side) or {}).get("diameter_mm")
        if pd is not None and cd is not None and float(pd) != float(cd):
            mismatches.append(f"{side} nozzle changed from {pd} mm to {cd} mm.")
    if current_printer_config.get("stale"):
        mismatches.append("Printer inventory is stale; sync or confirm hardware before opening.")
    return {"ok": len(mismatches) == 0, "mismatches": mismatches}
