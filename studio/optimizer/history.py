"""Sanitized empirical optimization history DB with leakage prevention, SQLite/JSONL storage, and warm-start retrieval."""

from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path
from typing import Any

from studio.optimizer.compiler import compile_configuration
from studio.optimizer.constraints import pre_slice_constraints, summarize_constraints
from studio.optimizer.similarity import extract_similarity_vector, geometry_similarity

SCHEMA_VERSION = "7d.1"
SUPPORTED_SCHEMA_VERSIONS = frozenset({"7c.1", "7d.1"})
VALID_PROVENANCES = frozenset({
    "user_production",
    "synthetic_benchmark",
    "mock_evaluation",
    "development_experiment",
    "development_training",
    "development_validation",
    "held_out_evaluation",
    "held_out_qualification",
    "physical_outcome",
    "synthetic_experiment",
})


def default_history_dir() -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "AI-3D-Design"


def default_history_path(*, provenance: str = "user_production") -> Path:
    if provenance == "user_production":
        return default_history_dir() / "optimization_history.jsonl"
    return default_history_dir() / "history_streams" / f"{provenance}.jsonl"


def default_sqlite_path(*, provenance: str = "user_production") -> Path:
    if provenance == "user_production":
        return default_history_dir() / "optimization_history.sqlite"
    return default_history_dir() / "history_streams" / f"{provenance}.sqlite"


def sanitize_history_record(
    *,
    fixture_id: str | None = None,
    geometry_sha256: str | None = None,
    geometry_features: dict[str, Any] | None = None,
    purpose_kind: str = "auto",
    material: str,
    filament_variant: str | None = None,
    nozzle_mm: float,
    printer_profile: str = "Bambu Lab H2D",
    process_profile: str | None = None,
    slicer_version: str | None = None,
    calibration_id: str | None = None,
    objective: str = "balanced",
    support_policy: str = "automatic",
    config_fingerprint: str | None = None,
    effective_config: dict[str, Any] | None = None,
    baseline_config: dict[str, Any] | None = None,
    toolpath_measurements: dict[str, Any] | None = None,
    prediction_seconds: float | None = None,
    filament_grams: float | None = None,
    support_grams: float | None = None,
    optimization_runtime_s: float | None = None,
    verified: bool = False,
    rejection_reason: str | None = None,
    rejection_class: str | None = None,
    selected: bool = False,
    improvement_vs_baseline_s: float | None = None,
    algorithm_version: str | None = None,
    timestamp: float | None = None,
    provenance: str = "user_production",
    quality_contract_fingerprint: str | None = None,
    ironing_intent: str | None = None,
) -> dict[str, Any]:
    """Create a sanitized record with zero large meshes, credentials, private paths, or physical print claims."""
    prov = provenance if provenance in VALID_PROVENANCES else "development_experiment"
    feats = geometry_features or {}
    inferred = feats.get("inferred") or feats
    compact_geom = {
        k: inferred.get(k)
        for k in (
            "triangle_count",
            "extents_mm",
            "volume_mm3",
            "surface_area_mm2",
            "surface_to_volume_ratio",
            "build_height_mm",
            "bed_contact_area_mm2",
            "footprint_mm2",
            "exposed_top_area_mm2",
            "largest_contiguous_top_area_mm2",
            "overhang_area_mm2",
            "overhang_severity_ratio",
            "curved_surface_pct",
            "thin_in_z",
            "thin_wall_risk",
            "component_count",
        )
        if inferred.get(k) is not None
    }
    compact_tp = {
        k: (toolpath_measurements or {}).get(k)
        for k in ("support_extrusion_segments", "ironing_extrusion_segments", "model_extrusion_segments", "layer_count")
        if (toolpath_measurements or {}).get(k) is not None
    }
    eff = {
        k: (effective_config or {}).get(k)
        for k in (
            "layer_height_mm", "wall_loops", "top_shell_layers", "bottom_shell_layers",
            "infill_density_pct", "infill_pattern", "seam_position", "brim_type",
            "support_strategy", "supports", "support_policy", "objective", "advanced_settings",
        )
        if (effective_config or {}).get(k) is not None
    }
    base_compact = {
        k: (baseline_config or {}).get(k)
        for k in (
            "layer_height_mm", "wall_loops", "infill_density_pct", "infill_pattern",
            "brim_type", "supports", "support_policy", "advanced_settings",
        )
        if (baseline_config or {}).get(k) is not None
    }
    return {
        "schema_version": SCHEMA_VERSION,
        "evidence_class": "optimization_history",
        "provenance": prov,
        "timestamp": round(float(timestamp if timestamp is not None else time.time()), 3),
        "algorithm_version": algorithm_version,
        "fixture_id": fixture_id,
        "geometry_sha256": geometry_sha256,
        "geometry_features": compact_geom,
        "purpose_kind": str(purpose_kind or "auto").lower(),
        "material": str(material or "pla").lower(),
        "filament_variant": filament_variant,
        "nozzle_mm": round(float(nozzle_mm), 2),
        "printer_profile": printer_profile,
        "process_profile": process_profile,
        "slicer_version": slicer_version,
        "calibration_id": calibration_id,
        "objective": objective,
        "support_policy": support_policy,
        "quality_contract_fingerprint": quality_contract_fingerprint,
        "ironing_intent": ironing_intent,
        "config_fingerprint": config_fingerprint,
        "effective_config": eff,
        "baseline_config": base_compact,
        "toolpath_measurements": compact_tp,
        "prediction_seconds": prediction_seconds,
        "filament_grams": filament_grams,
        "support_grams": support_grams,
        "optimization_runtime_s": optimization_runtime_s,
        "verified": bool(verified),
        "rejection_reason": rejection_reason,
        "rejection_class": rejection_class,
        "selected": bool(selected),
        "improvement_vs_baseline_s": improvement_vs_baseline_s,
    }


def _init_sqlite(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS optimization_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            provenance TEXT NOT NULL,
            timestamp REAL NOT NULL,
            geometry_sha256 TEXT,
            fixture_id TEXT,
            material TEXT NOT NULL,
            nozzle_mm REAL NOT NULL,
            printer_profile TEXT,
            slicer_version TEXT,
            calibration_id TEXT,
            objective TEXT,
            support_policy TEXT,
            config_fingerprint TEXT,
            verified INTEGER NOT NULL,
            selected INTEGER NOT NULL,
            payload_json TEXT NOT NULL
        );
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_hist_lookup ON optimization_history(provenance, material, nozzle_mm, objective);"
    )


def append_history_record(
    record: dict[str, Any],
    *,
    history_path: Path | None = None,
    use_sqlite: bool = False,
) -> Path:
    prov = str(record.get("provenance") or "user_production")
    path = history_path or (default_sqlite_path(provenance=prov) if use_sqlite else default_history_path(provenance=prov))
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix.lower() in {".sqlite", ".db"} or use_sqlite:
        with sqlite3.connect(str(path), timeout=10.0) as conn:
            _init_sqlite(conn)
            conn.execute(
                """
                INSERT INTO optimization_history (
                    provenance, timestamp, geometry_sha256, fixture_id, material, nozzle_mm,
                    printer_profile, slicer_version, calibration_id, objective, support_policy,
                    config_fingerprint, verified, selected, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    prov,
                    float(record.get("timestamp") or time.time()),
                    record.get("geometry_sha256"),
                    record.get("fixture_id"),
                    str(record.get("material") or "pla").lower(),
                    float(record.get("nozzle_mm") or 0.4),
                    record.get("printer_profile"),
                    record.get("slicer_version"),
                    record.get("calibration_id"),
                    record.get("objective"),
                    record.get("support_policy"),
                    record.get("config_fingerprint"),
                    int(bool(record.get("verified"))),
                    int(bool(record.get("selected"))),
                    json.dumps(record, sort_keys=True, default=str),
                ),
            )
            conn.commit()
        return path
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, sort_keys=True, default=str) + "\n")
    return path


def load_history_records(
    *,
    history_path: Path | None = None,
    provenance: str | None = None,
) -> list[dict[str, Any]]:
    path = history_path or default_history_path(provenance=provenance or "user_production")
    if not path.is_file():
        return []
    if path.suffix.lower() in {".sqlite", ".db"}:
        with sqlite3.connect(str(path), timeout=10.0) as conn:
            _init_sqlite(conn)
            rows_raw = conn.execute("SELECT payload_json FROM optimization_history ORDER BY id ASC").fetchall()
        out: list[dict[str, Any]] = []
        for (payload,) in rows_raw:
            try:
                obj = json.loads(payload)
                if isinstance(obj, dict) and obj.get("schema_version") in SUPPORTED_SCHEMA_VERSIONS:
                    out.append(obj)
            except json.JSONDecodeError:
                continue
        return out
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        clean = line.strip()
        if not clean:
            continue
        try:
            obj = json.loads(clean)
            if isinstance(obj, dict) and obj.get("schema_version") in SUPPORTED_SCHEMA_VERSIONS:
                rows.append(obj)
        except json.JSONDecodeError:
            continue
    return rows


def _printer_family_compatible(left: str | None, right: str | None) -> bool:
    if not left or not right:
        return True
    a = str(left).lower()
    b = str(right).lower()
    if a == b:
        return True
    return "h2d" in a and "h2d" in b


def explain_history_filter(
    records: list[dict[str, Any]],
    *,
    material: str,
    nozzle_mm: float,
    objective: str | None = None,
    printer_profile: str | None = None,
    slicer_version: str | None = None,
    calibration_id: str | None = None,
    support_policy: str | None = None,
    allowed_provenances: set[str] | None = None,
    exclude_fixture_ids: set[str] | None = None,
    exclude_geometry_shas: set[str] | None = None,
    max_timestamp: float | None = None,
) -> dict[str, Any]:
    """Count why records are rejected. Objective mismatch is informational, not a drop."""
    excluded_fids = {str(x) for x in (exclude_fixture_ids or set()) if x}
    excluded_shas = {str(x) for x in (exclude_geometry_shas or set()) if x}
    allowed_prov = allowed_provenances or {"user_production"}
    mat_low = str(material or "pla").lower()
    rejections: dict[str, int] = {}
    accepted: list[dict[str, Any]] = []

    def reject(reason: str) -> None:
        rejections[reason] = rejections.get(reason, 0) + 1

    for rec in records:
        prov = str(rec.get("provenance") or "user_production")
        if prov not in allowed_prov:
            reject("provenance")
            continue
        fid = rec.get("fixture_id")
        if fid and str(fid) in excluded_fids:
            reject("excluded_fixture")
            continue
        gsha = rec.get("geometry_sha256")
        if gsha and str(gsha) in excluded_shas:
            reject("excluded_geometry")
            continue
        if max_timestamp is not None and rec.get("timestamp") is not None:
            if float(rec["timestamp"]) > float(max_timestamp):
                reject("future_timestamp")
                continue
        if str(rec.get("material") or "").lower() != mat_low:
            reject("material")
            continue
        if abs(float(rec.get("nozzle_mm") or 0.0) - float(nozzle_mm)) > 0.05:
            reject("nozzle")
            continue
        if not _printer_family_compatible(printer_profile, rec.get("printer_profile")):
            reject("printer_profile")
            continue
        if slicer_version and rec.get("slicer_version") and str(rec.get("slicer_version")) != str(slicer_version):
            reject("slicer_version")
            continue
        if calibration_id and rec.get("calibration_id") and str(rec.get("calibration_id")) != str(calibration_id):
            reject("calibration")
            continue
        if support_policy == "strict_support_free" and bool((rec.get("effective_config") or {}).get("supports")):
            reject("support_policy")
            continue
        tagged = dict(rec)
        tagged["_objective_match"] = (not objective) or (not rec.get("objective")) or str(rec.get("objective")) == str(objective)
        if not tagged["_objective_match"]:
            rejections["objective_informational"] = rejections.get("objective_informational", 0) + 1
        accepted.append(tagged)
    return {
        "accepted": accepted,
        "rejection_counts": rejections,
        "total_records": len(records),
        "parsed_records": len(records),
        "allowed_provenances": sorted(allowed_prov),
    }


def query_compatible_history(
    records: list[dict[str, Any]],
    *,
    material: str,
    nozzle_mm: float,
    objective: str | None = None,
    printer_profile: str | None = None,
    slicer_version: str | None = None,
    calibration_id: str | None = None,
    support_policy: str | None = None,
    allowed_provenances: set[str] | None = None,
    exclude_fixture_ids: set[str] | None = None,
    exclude_geometry_shas: set[str] | None = None,
    max_timestamp: float | None = None,
) -> list[dict[str, Any]]:
    """Retrieve compatible historical records while preventing held-out leakage and cross-stream contamination."""
    explained = explain_history_filter(
        records,
        material=material,
        nozzle_mm=nozzle_mm,
        objective=objective,
        printer_profile=printer_profile,
        slicer_version=slicer_version,
        calibration_id=calibration_id,
        support_policy=support_policy,
        allowed_provenances=allowed_provenances,
        exclude_fixture_ids=exclude_fixture_ids,
        exclude_geometry_shas=exclude_geometry_shas,
        max_timestamp=max_timestamp,
    )
    return list(explained["accepted"])


def _extract_param_deltas(baseline: dict[str, Any], winner: dict[str, Any]) -> dict[str, Any]:
    deltas: dict[str, Any] = {}
    for key in ("layer_height_mm", "wall_loops", "infill_density_pct", "infill_pattern", "brim_type", "seam_position"):
        if winner.get(key) is not None and winner.get(key) != baseline.get(key):
            deltas[key] = winner[key]
    b_adv = ((baseline.get("advanced_settings") or {}).get("overrides") or {})
    w_adv = ((winner.get("advanced_settings") or {}).get("overrides") or {})
    for key in ("ironing_type", "wall_generator"):
        if w_adv.get(key) is not None and w_adv.get(key) != b_adv.get(key):
            deltas[key] = w_adv[key]
    return deltas


def retrieve_historical_guidance(
    features: dict[str, Any] | None,
    brief: Any,
    baseline_config: dict[str, Any],
    records: list[dict[str, Any]],
    *,
    slicer_version: str | None = None,
    calibration_id: str | None = None,
    allowed_provenances: set[str] | None = None,
    exclude_fixture_ids: set[str] | None = None,
    exclude_geometry_shas: set[str] | None = None,
    min_similarity: float = 0.55,
    quality_contract: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Retrieve comparable historical evidence, confidence, and constraint-checked warm starts."""
    explained = explain_history_filter(
        records,
        material=str(baseline_config.get("material") or getattr(brief, "material", "pla")),
        nozzle_mm=float(baseline_config.get("nozzle_mm") or getattr(brief, "nozzle_mm", 0.4)),
        objective=str(baseline_config.get("objective") or "balanced"),
        printer_profile=str(baseline_config.get("printer_profile") or "Bambu Lab H2D"),
        slicer_version=slicer_version,
        calibration_id=calibration_id,
        support_policy=str(baseline_config.get("support_policy") or getattr(brief, "support_policy", "automatic")),
        allowed_provenances=allowed_provenances,
        exclude_fixture_ids=exclude_fixture_ids,
        exclude_geometry_shas=exclude_geometry_shas,
    )
    compat = list(explained["accepted"])
    filter_trace = {
        "total_records": explained["total_records"],
        "rejection_counts": explained["rejection_counts"],
        "allowed_provenances": explained["allowed_provenances"],
        "accepted_before_similarity": len(compat),
    }
    if not compat:
        return {
            "compatible_record_count": 0,
            "independent_geometry_count": 0,
            "relevant_geometry_count": 0,
            "confidence": 0.0,
            "max_similarity": 0.0,
            "warm_start_candidates": [],
            "param_expected_gain_s": {},
            "estimated_eval_s": None,
            "misleading_risk": False,
            "neighbors": [],
            "filter_trace": filter_trace,
        }

    target_vec = extract_similarity_vector(
        features,
        purpose_kind=str(getattr(brief, "purpose_kind", "auto") or "auto"),
        objective=str(baseline_config.get("objective") or "balanced"),
    )

    scored: list[dict[str, Any]] = []
    for rec in compat:
        rec_vec = extract_similarity_vector(
            rec.get("geometry_features"),
            purpose_kind=str(rec.get("purpose_kind") or "auto"),
            objective=str(rec.get("objective") or "balanced"),
        )
        sim_info = geometry_similarity(target_vec, rec_vec)
        if not sim_info["purpose_compatible"]:
            continue
        if sim_info["similarity"] >= min_similarity:
            scored.append({"record": rec, **sim_info})

    scored.sort(key=lambda x: x["similarity"], reverse=True)
    # Group by independent geometry identity so 10 trials on 1 object count as 1 geometry
    by_geom: dict[str, list[dict[str, Any]]] = {}
    for item in scored:
        rec = item["record"]
        gid = str(rec.get("geometry_sha256") or rec.get("fixture_id") or id(rec))
        by_geom.setdefault(gid, []).append(item)

    independent_geoms = len(by_geom)
    max_sim = scored[0]["similarity"] if scored else 0.0

    # Gather verified selected winners and failed records per independent geometry
    param_gains: dict[str, list[float]] = {}
    eval_times: list[float] = []
    warm_starts: list[dict[str, Any]] = []
    seen_fps: set[str] = {str(baseline_config.get("configuration_fingerprint") or "")}
    positive_geoms = 0
    failed_or_regressed_geoms = 0

    for gid, items in by_geom.items():
        best_sim = items[0]["similarity"]
        winners = [it["record"] for it in items if it["record"].get("verified") and it["record"].get("selected")]
        failures = [it["record"] for it in items if not it["record"].get("verified")]
        for it in items:
            rt = it["record"].get("optimization_runtime_s")
            if rt is not None and float(rt) > 0:
                eval_times.append(float(rt))
        if failures and not winners:
            failed_or_regressed_geoms += 1
        if not winners:
            continue
        win = winners[0]
        imp = float(win.get("improvement_vs_baseline_s") or 0.0)
        if imp > 1.0:
            positive_geoms += 1
        eff = win.get("effective_config") or {}
        deltas = _extract_param_deltas(baseline_config, eff)

        # Phase 7.2: Quality-contract-aware historical compatibility filter
        if quality_contract is not None and deltas:
            q_prefs = quality_contract.get("quality_preferences") or {}
            iron_info = q_prefs.get("ironing_intent") or {}
            iron_intent = str((iron_info.get("state") if isinstance(iron_info, dict) else iron_info) or "AUTOMATIC").upper()
            base_iron = str((((baseline_config.get("advanced_settings") or {}).get("overrides") or {}).get("ironing_type") or "no ironing")).lower()
            if "ironing_type" in deltas:
                cand_iron = str(deltas.get("ironing_type") or "no ironing").lower()
                # Never transfer a no-ironing warm start onto a contract that requires or prefers ironing
                if iron_intent in {"REQUIRED", "PREFERRED"} and base_iron not in {"", "no ironing", "none"} and cand_iron in {"", "no ironing", "none"}:
                    filter_trace["rejected_for_quality_contract"] = int(filter_trace.get("rejected_for_quality_contract") or 0) + 1
                    deltas = {k: v for k, v in deltas.items() if k != "ironing_type"}
                elif iron_intent == "DISABLED" and cand_iron not in {"", "no ironing", "none"}:
                    filter_trace["rejected_for_quality_contract"] = int(filter_trace.get("rejected_for_quality_contract") or 0) + 1
                    deltas = {k: v for k, v in deltas.items() if k != "ironing_type"}
            # Prevent generic PLA records from transferring to PLA Aero
            mat_id = (quality_contract.get("material_identity") or {})
            if mat_id.get("foaming_material") and str(win.get("material") or "").lower() != "pla_aero":
                filter_trace["rejected_for_quality_contract"] = int(filter_trace.get("rejected_for_quality_contract") or 0) + 1
                deltas = {}

        for k in deltas:
            param_gains.setdefault(k, []).append(imp)
        if deltas and bool(win.get("_objective_match", True)):
            compiled = compile_configuration(baseline_config, {**deltas, "family": "historical_warm_start", "name": f"hist_{gid[:8]}"})
            compiled["baseline_shell_thickness_mm"] = dict(baseline_config.get("baseline_shell_thickness_mm") or baseline_config.get("shell_thickness_mm") or {})
            pre = summarize_constraints(pre_slice_constraints(compiled, brief, geometry=features or {}))
            fp = compiled["configuration_fingerprint"]
            if pre["passed"] and fp not in seen_fps:
                seen_fps.add(fp)
                compiled["_historical_similarity"] = best_sim
                compiled["_historical_expected_gain_s"] = round(imp, 2)
                warm_starts.append(compiled)

    # Confidence scales with independent geometries (saturating at 2+ independent geometries) and similarity
    misleading_risk = independent_geoms >= 2 and failed_or_regressed_geoms > positive_geoms
    if positive_geoms == 0:
        confidence = 0.0
    else:
        geom_factor = min(1.0, independent_geoms / 2.0)
        consistency = positive_geoms / max(1, independent_geoms)
        confidence = round(max(0.0, min(1.0, geom_factor * max_sim * consistency * (0.25 if misleading_risk else 1.0))), 3)

    param_expected_gain_s = {
        k: round(sum(vals) / len(vals), 2)
        for k, vals in param_gains.items()
        if vals
    }

    return {
        "compatible_record_count": len(compat),
        "independent_geometry_count": len({str(r.get("geometry_sha256") or r.get("fixture_id") or id(r)) for r in compat}),
        "relevant_geometry_count": independent_geoms,
        "confidence": confidence,
        "max_similarity": round(max_sim, 4),
        "warm_start_candidates": warm_starts[:3],
        "param_expected_gain_s": param_expected_gain_s,
        "estimated_eval_s": round(sorted(eval_times)[len(eval_times) // 2], 3) if eval_times else None,
        "misleading_risk": misleading_risk,
        "filter_trace": filter_trace,
        "neighbors": [
            {
                "geometry_sha256": it["record"].get("geometry_sha256"),
                "fixture_id": it["record"].get("fixture_id"),
                "similarity": it["similarity"],
                "improvement_vs_baseline_s": it["record"].get("improvement_vs_baseline_s"),
                "verified": it["record"].get("verified"),
            }
            for it in scored[:5]
        ],
    }
