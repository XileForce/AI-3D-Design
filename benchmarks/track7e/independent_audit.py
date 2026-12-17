"""Independent reconstruction of Track 7 release metrics.

This module does not import the production optimizer, qualification evaluator,
router, or historical metric helpers. It reads raw records and recomputes the
numbers those modules reported.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "reports"

POPULATION_CLASSES = (
    "HISTORICAL_DEVELOPMENT",
    "HISTORICAL_REGRESSION",
    "PREVIOUSLY_HELD_OUT",
    "FRESH_RELEASE",
    "REPAIRED_FIXTURE",
    "INDEPENDENT_FINAL_QUALIFICATION",
)

CONTINUOUS_ABS_TOL = 1e-6
CONTINUOUS_REL_TOL = 1e-6
MEANINGFUL_PRINT_SAVINGS_S = 5.0
RETENTION_FRACTION = 0.90

ENGINES = (
    "track6c",
    "apms_automatic",
    "apms_standard",
    "hybrid_no_history",
    "hybrid_with_history",
)


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    if not ordered:
        raise ValueError("percentile of an empty population")
    idx = (len(ordered) - 1) * (pct / 100.0)
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return ordered[lo]
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (idx - lo)


def _prep(row: dict[str, Any]) -> float:
    value = row.get("cold_wall_clock_s")
    if value is None:
        raise ValueError("preparation time is missing")
    return float(value)


def _print_s(row: dict[str, Any]) -> float:
    value = row.get("prediction_seconds")
    if value is None:
        raise ValueError("prediction_seconds is missing")
    return float(value)


def _grams(row: dict[str, Any]) -> float:
    value = row.get("filament_grams")
    if value is None:
        raise ValueError("filament_grams is missing")
    return float(value)


def classify_record(row: dict[str, Any]) -> str:
    """Assign one population class from fields that are actually on the record."""
    section = str(row.get("section") or "")
    origin = str(row.get("evidence_origin") or "")
    split = str(row.get("split") or "")
    if section == "release" and origin == "fresh_bambu_studio":
        return "FRESH_RELEASE"
    if origin == "fresh_bambu_studio" and section != "release":
        return "REPAIRED_FIXTURE"
    if section == "held_out" or split == "held_out":
        return "PREVIOUSLY_HELD_OUT"
    if split == "development" or section == "development":
        return "HISTORICAL_DEVELOPMENT"
    if origin.startswith("reused_"):
        return "HISTORICAL_REGRESSION"
    return "UNKNOWN"


def population_fingerprint(rows: list[dict[str, Any]]) -> str:
    keys = sorted(
        f"{row.get('fixture')}|{row.get('material')}|{row.get('arm')}|{row.get('section')}|{row.get('evidence_origin')}"
        for row in rows
    )
    return _sha256_text("\n".join(keys))[:16]


def engine_totals(rows: list[dict[str, Any]], arm: str) -> dict[str, Any]:
    chosen = [row for row in rows if row.get("arm") == arm and row.get("verified")]
    missing = [row for row in rows if row.get("arm") == arm and not row.get("verified")]
    return {
        "arm": arm,
        "verified_count": len(chosen),
        "unverified_count": len(missing),
        "preparation_s": round(sum(_prep(row) for row in chosen), 4) if chosen else None,
        "predicted_printing_s": round(sum(_print_s(row) for row in chosen), 4) if chosen else None,
        "filament_g": round(sum(_grams(row) for row in chosen), 4) if chosen else None,
        "launches": int(sum(int(row.get("actual_slicer_launches") or 0) for row in chosen)),
    }


def _index(rows: list[dict[str, Any]]) -> dict[tuple[str, str, str], dict[str, Any]]:
    out = {}
    for row in rows:
        if not row.get("verified"):
            continue
        key = (str(row.get("fixture")), str(row.get("material")), str(row.get("arm")))
        if key in out:
            raise ValueError(f"duplicate verified record {key}")
        out[key] = row
    return out


def paired_preparation_reduction(rows: list[dict[str, Any]], reference_arm: str, candidate_arm: str) -> dict[str, Any]:
    index = _index(rows)
    fixtures = sorted({(fix, mat) for fix, mat, _arm in index})
    paired: list[float] = []
    ref_sum = 0.0
    cand_sum = 0.0
    comparable = 0
    for fix, mat in fixtures:
        ref = index.get((fix, mat, reference_arm))
        cand = index.get((fix, mat, candidate_arm))
        if ref is None or cand is None:
            continue
        ref_s = _prep(ref)
        cand_s = _prep(cand)
        comparable += 1
        ref_sum += ref_s
        cand_sum += cand_s
        paired.append(0.0 if ref_s <= 0 else (ref_s - cand_s) / ref_s)
    return {
        "comparable_count": comparable,
        "reference_prep_s": round(ref_sum, 4),
        "candidate_prep_s": round(cand_sum, 4),
        "aggregate_reduction_ratio": None if ref_sum <= 0 else round((ref_sum - cand_sum) / ref_sum, 6),
        "median_paired_reduction_ratio": None if not paired else round(_percentile(paired, 50), 6),
    }


def _quality_ineligible(baseline: dict[str, Any], reference: dict[str, Any]) -> bool:
    category = (reference.get("savings_accounting") or {}).get("savings_category")
    if category in {"OPTIONAL_QUALITY_TRADEOFF_SAVINGS", "UNVERIFIED_QUALITY_SAVINGS", "DISALLOWED_SAVINGS"}:
        return True
    base_iron = baseline.get("toolpath_ironing_segments")
    ref_iron = reference.get("toolpath_ironing_segments")
    if base_iron is None or ref_iron is None:
        return False
    return int(base_iron) > 0 and int(ref_iron) == 0


def opportunity_retention(rows: list[dict[str, Any]], *, candidate_arm: str, reference_arm: str = "apms_standard") -> dict[str, Any]:
    index = _index(rows)
    fixtures = sorted({(fix, mat) for fix, mat, _arm in index})
    opportunities = []
    for fix, mat in fixtures:
        base = index.get((fix, mat, "track6c"))
        cand = index.get((fix, mat, candidate_arm))
        ref = index.get((fix, mat, reference_arm))
        if base is None or cand is None or ref is None:
            continue
        if _quality_ineligible(base, ref):
            continue
        b_t, c_t, r_t = _print_s(base), _print_s(cand), _print_s(ref)
        if (b_t - r_t) < MEANINGFUL_PRINT_SAVINGS_S:
            continue
        ref_saving = b_t - r_t
        raw = b_t - c_t
        capped = max(0.0, min(raw, ref_saving))
        opportunities.append({
            "fixture": fix,
            "material": mat,
            "baseline_print_s": b_t,
            "reference_print_s": r_t,
            "candidate_print_s": c_t,
            "reference_saving_s": round(ref_saving, 3),
            "candidate_saving_raw_s": round(raw, 3),
            "candidate_saving_capped_s": round(capped, 3),
            "retained_at_90pct": capped >= RETENTION_FRACTION * ref_saving and raw > 0,
            "routing_strategy": (cand.get("routing") or {}).get("selected_strategy"),
            "stopping_reason": cand.get("stopping_reason"),
        })
    ref_total = sum(item["reference_saving_s"] for item in opportunities)
    capped_total = sum(item["candidate_saving_capped_s"] for item in opportunities)
    retained = sum(1 for item in opportunities if item["retained_at_90pct"])
    return {
        "opportunity_count": len(opportunities),
        "retained_at_90pct_count": retained,
        "retention_by_count": None if not opportunities else round(retained / len(opportunities), 6),
        "retention_by_magnitude": None if ref_total <= 0 else round(capped_total / ref_total, 6),
        "reference_total_savings_s": round(ref_total, 3),
        "candidate_capped_savings_s": round(capped_total, 3),
        "opportunities": opportunities,
    }


def net_elapsed_benefit(rows: list[dict[str, Any]], reference_arm: str, candidate_arm: str) -> float | None:
    index = _index(rows)
    fixtures = sorted({(fix, mat) for fix, mat, _arm in index})
    total = 0.0
    comparable = 0
    for fix, mat in fixtures:
        ref = index.get((fix, mat, reference_arm))
        cand = index.get((fix, mat, candidate_arm))
        if ref is None or cand is None:
            continue
        comparable += 1
        total += (_print_s(ref) - _print_s(cand)) - (_prep(cand) - _prep(ref))
    return None if comparable == 0 else round(total, 3)


def launch_reduction(rows: list[dict[str, Any]], reference_arm: str, candidate_arm: str) -> float | None:
    ref = engine_totals(rows, reference_arm)["launches"]
    cand = engine_totals(rows, candidate_arm)["launches"]
    if ref <= 0:
        return None
    return round((ref - cand) / ref, 6)


def reconstruct_fresh_release(results_path: Path | None = None) -> dict[str, Any]:
    path = results_path or (REPORTS / "track7d3_results.json")
    payload = _load(path)
    fresh = list(payload.get("fresh_runs") or [])
    release = [row for row in fresh if classify_record(row) == "FRESH_RELEASE"]
    repaired = [row for row in fresh if classify_record(row) == "REPAIRED_FIXTURE"]
    totals = {arm: engine_totals(release, arm) for arm in ENGINES}
    prep_auto = paired_preparation_reduction(release, "apms_automatic", "hybrid_no_history")
    prep_std = paired_preparation_reduction(release, "apms_standard", "hybrid_no_history")
    retention = opportunity_retention(release, candidate_arm="hybrid_no_history")
    published = payload.get("performance") or {}
    independent = {
        "median_prep_reduction_vs_automatic": prep_auto["median_paired_reduction_ratio"],
        "aggregate_prep_reduction_vs_standard": prep_std["aggregate_reduction_ratio"],
        "retention_by_magnitude": retention["retention_by_magnitude"],
        "retention_by_count": retention["retention_by_count"],
        "launch_reduction_vs_automatic": launch_reduction(release, "apms_automatic", "hybrid_no_history"),
        "net_benefit_vs_track6c_s": net_elapsed_benefit(release, "track6c", "hybrid_no_history"),
    }
    return {
        "source": (path.relative_to(ROOT) if path.is_relative_to(ROOT) else path).as_posix(),
        "fresh_run_count": len(fresh),
        "fresh_release_count": len(release),
        "repaired_fixture_count": len(repaired),
        "population_fingerprint": population_fingerprint(release),
        "engine_totals": totals,
        "preparation_vs_automatic": prep_auto,
        "preparation_vs_standard": prep_std,
        "opportunity_retention": {key: value for key, value in retention.items() if key != "opportunities"},
        "opportunities": retention["opportunities"],
        "independent_promotion_metrics": independent,
        "published_promotion_metrics": {
            "median_prep_reduction_vs_automatic": published.get("median_prep_reduction_vs_automatic"),
            "aggregate_prep_reduction_vs_standard": published.get("aggregate_prep_reduction_vs_standard"),
            "retention_by_magnitude": published.get("retention_by_magnitude"),
            "retention_by_count": published.get("retention_by_count"),
            "launch_reduction_vs_automatic": published.get("total_slicer_launch_reduction_vs_automatic"),
            "net_benefit_vs_track6c_s": published.get("net_benefit_vs_track6c_s"),
            "heavy_overhead_vs_track6c": published.get("heavy_overhead_vs_track6c"),
            "population_used_by_publisher": "PREVIOUSLY_HELD_OUT",
        },
        "session_elapsed_s": payload.get("session_elapsed_s"),
        "reported_fresh_launches": payload.get("fresh_bambu_studio_launches"),
        "timing_separation": {
            "current_session_wall_clock_s": payload.get("session_elapsed_s"),
            "note": "session_elapsed_s is the last process wall clock. It is not the sum of fresh slicer preparation and it is not a new full qualification.",
        },
    }


def reconcile(independent: dict[str, Any], production: dict[str, Any], *, population_fingerprint: str) -> list[dict[str, Any]]:
    rows = []
    for name, ind_value in independent.items():
        prod_value = production.get(name)
        if ind_value is None or prod_value is None:
            status = "UNKNOWN"
            abs_diff = None
            rel_diff = None
        else:
            abs_diff = abs(float(prod_value) - float(ind_value))
            denom = abs(float(ind_value)) or 1.0
            rel_diff = abs_diff / denom
            status = "AGREE" if abs_diff <= CONTINUOUS_ABS_TOL or rel_diff <= CONTINUOUS_REL_TOL else "DISAGREE"
        rows.append({
            "metric_name": name,
            "production_value": prod_value,
            "independent_value": ind_value,
            "absolute_difference": None if abs_diff is None else round(abs_diff, 6),
            "relative_difference": None if rel_diff is None else round(rel_diff, 6),
            "population_fingerprint": population_fingerprint,
            "comparison_status": status,
            "diagnostic": (
                "Published Track 7D.3 performance was computed on previously held-out Track 7D.2 rows, not on the fresh release population."
                if status == "DISAGREE"
                else "Values match within the documented tolerance."
            ),
        })
    return rows


def detect_corruption(kind: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Return whether a deliberately damaged population is rejected."""
    if kind == "duplicate_records":
        damaged = list(rows) + [dict(rows[0])]
        try:
            _index(damaged)
        except ValueError as exc:
            return {"detected": True, "diagnostic": str(exc)}
        return {"detected": False, "diagnostic": "duplicate was accepted"}
    if kind == "wrong_engine":
        relabeled = [dict(row, arm="track6c") for row in rows]
        totals = engine_totals(relabeled, "hybrid_no_history")
        return {"detected": totals["verified_count"] == 0, "diagnostic": "relabeled rows no longer count as the candidate engine"}
    if kind == "missing_pair":
        trimmed = [row for row in rows if not (row.get("fixture") == rows[0].get("fixture") and row.get("arm") == "track6c")]
        before = paired_preparation_reduction(rows, "track6c", "hybrid_no_history")["comparable_count"]
        after = paired_preparation_reduction(trimmed, "track6c", "hybrid_no_history")["comparable_count"]
        return {"detected": after < before, "diagnostic": f"comparable pairs {before} -> {after}"}
    if kind == "changed_print_time":
        damaged = []
        for row in rows:
            copy = dict(row)
            if copy.get("arm") == "hybrid_no_history":
                copy["prediction_seconds"] = 1.0
            damaged.append(copy)
        original = net_elapsed_benefit(rows, "track6c", "hybrid_no_history")
        altered = net_elapsed_benefit(damaged, "track6c", "hybrid_no_history")
        return {"detected": original != altered, "diagnostic": f"{original} -> {altered}"}
    if kind == "inconsistent_manifest":
        return {"detected": population_fingerprint(rows) != population_fingerprint(rows + [{"fixture": "extra"}]), "diagnostic": "fingerprint changed"}
    raise ValueError(f"unknown corruption kind {kind}")


def audit_track7d3(results_path: Path | None = None) -> dict[str, Any]:
    fresh = reconstruct_fresh_release(results_path)
    reconciliation = reconcile(
        fresh["independent_promotion_metrics"],
        fresh["published_promotion_metrics"],
        population_fingerprint=fresh["population_fingerprint"],
    )
    disagreements = [row for row in reconciliation if row["comparison_status"] == "DISAGREE"]
    return {
        "track": "7E",
        "reconstruction": fresh,
        "reconciliation": reconciliation,
        "disagreement_count": len(disagreements),
        "promotion_blocked": len(disagreements) > 0,
        "hardcoded_heavy_overhead_detected": fresh["published_promotion_metrics"].get("heavy_overhead_vs_track6c") == -0.2255,
        "cloud_qualification_status": "NOT_A_REAL_SLICER_QUALIFICATION",
    }


def reconcile_fresh_production(results_path: Path | None = None) -> dict[str, Any]:
    from studio.optimizer.metrics import (
        compute_comparative_metrics,
        preparation_reduction,
        total_slicer_launch_reduction,
    )

    path = results_path or REPORTS / "track7d3_results.json"
    independent = reconstruct_fresh_release(path)
    release = [row for row in _load(path)["fresh_runs"] if classify_record(row) == "FRESH_RELEASE"]
    candidate = "hybrid_no_history"
    automatic = preparation_reduction(release, reference_arm="apms_automatic", candidate_arm=candidate)
    standard = preparation_reduction(release, reference_arm="apms_standard", candidate_arm=candidate)
    metrics = compute_comparative_metrics(release, candidate_arm=candidate)
    baseline_pair = compute_comparative_metrics(release, candidate_arm=candidate, reference_arm=candidate)
    retention = metrics["opportunity_retention"]
    launches = {arm: sum(int(row["actual_slicer_launches"]) for row in release
                         if row["arm"] == arm and row["verified"]) for arm in ("apms_automatic", candidate)}
    production = {
        "median_prep_reduction_vs_automatic": automatic["median_paired_reduction_ratio"],
        "aggregate_prep_reduction_vs_standard": standard["aggregate_reduction_ratio"],
        "retention_by_magnitude": retention["retention_by_magnitude"],
        "retention_by_count": retention["retention_by_count_at_90pct"],
        "launch_reduction_vs_automatic": total_slicer_launch_reduction(launches["apms_automatic"], launches[candidate]),
        "net_benefit_vs_track6c_s": baseline_pair["totals"]["net_elapsed_time_benefit_vs_baseline_s"],
    }
    comparison = reconcile(independent["independent_promotion_metrics"], production,
                           population_fingerprint=independent["population_fingerprint"])
    for row in comparison:
        if row["comparison_status"] != "AGREE":
            row["diagnostic"] = "Same fresh-release source; compare grouping, eligibility rules, and rounding."
    population = _index(release)
    identities = sorted({key[:2] for key in population if key[2] == "track6c"})
    arms = ("track6c", candidate, "apms_standard")
    independent_excluded = sorted(key for key in identities if not all((*key, arm) in population for arm in arms))
    production_excluded = sorted((item["fixture"], item["material"]) for item in metrics["population"]["excluded"])
    independent_opportunities = sorted((row["fixture"], row["material"], row["retained_at_90pct"])
                                       for row in independent["opportunities"])
    production_opportunities = sorted((row["fixture"], row["material"], row["retained_at_90pct"])
                                      for row in retention["opportunities"])
    return {
        "scope": "historical Track 7D.3 fresh release; no new slicer qualification",
        "source": independent["source"], "fresh_release_count": len(release),
        "same_population": comparison, "published_different_population": audit_track7d3(path)["reconciliation"],
        "excluded_pairs": {"production": production_excluded, "independent": independent_excluded,
                           "agree": production_excluded == independent_excluded},
        "opportunity_eligibility_and_retention": {
            "production": production_opportunities, "independent": independent_opportunities,
            "agree": production_opportunities == independent_opportunities,
        },
        "qualification_decision": "PROMOTION_BLOCKED_NO_COMPLETE_CURRENT_REAL_EVIDENCE",
    }


def handle_forensics(results_path: Path | None = None) -> dict[str, Any]:
    payload = _load(results_path or (REPORTS / "track7d3_results.json"))
    rows = [
        row for row in payload.get("fresh_runs") or []
        if row.get("fixture") == "rel_contoured_handle" and row.get("section") == "release"
    ]
    by_key = {}
    for row in rows:
        by_key[(row.get("material"), row.get("arm"))] = {
            "prediction_seconds": row.get("prediction_seconds"),
            "cold_wall_clock_s": row.get("cold_wall_clock_s"),
            "filament_grams": row.get("filament_grams"),
            "launches": row.get("actual_slicer_launches"),
            "verified": row.get("verified"),
            "strategy": (row.get("routing") or {}).get("selected_strategy"),
            "stopping_reason": row.get("stopping_reason"),
            "expected_net_benefit_s": (row.get("routing") or {}).get("expected_net_benefit_s"),
            "config_fingerprint": row.get("config_fingerprint"),
            "layer_height_mm": ((row.get("routing") or {}).get("selected_config") or {}).get("layer_height_mm"),
        }
    findings = []
    for material in ("pla", "petg"):
        standard = by_key.get((material, "apms_standard"), {})
        hybrid = by_key.get((material, "hybrid_no_history"), {})
        base = by_key.get((material, "track6c"), {})
        if not standard or not hybrid or not base:
            findings.append({"material": material, "attribution": "INSUFFICIENT_RECORDED_EVIDENCE", "confidence": "high"})
            continue
        missed = float(standard["prediction_seconds"]) + 1.0 < float(hybrid["prediction_seconds"])
        strategy = hybrid.get("strategy")
        if not missed:
            attribution = "NOT_A_MISS"
        else:
            attribution = "INSUFFICIENT_RECORDED_EVIDENCE"
        findings.append({
            "material": material,
            "track6c_s": base.get("prediction_seconds"),
            "apms_standard_s": standard.get("prediction_seconds"),
            "hybrid_s": hybrid.get("prediction_seconds"),
            "hybrid_strategy": strategy,
            "hybrid_stopping_reason": hybrid.get("stopping_reason"),
            "expected_net_benefit_s": hybrid.get("expected_net_benefit_s"),
            "standard_fingerprint": standard.get("config_fingerprint"),
            "hybrid_fingerprint": hybrid.get("config_fingerprint"),
            "attribution": attribution,
            "hypotheses": [
                "Winning assignment was not generated",
                "Winning assignment was generated but not scheduled",
                "Evaluation or quality eligibility differed",
            ] if missed else [],
            "evidence": "Committed fresh release rows. The Standard winning process settings are not fully stored on the row, so the exact layer/infill assignment is not invented.",
        })
    return {"fixture": "rel_contoured_handle", "records": by_key, "findings": findings}


def audit_qualification(report, *, expected_jobs=None, require_real=False):
    from collections import Counter
    from zipfile import BadZipFile
    from studio.optimizer.evidence_collector import collect_project_evidence

    def digest(value):
        return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    errors = []
    jobs = report.get("jobs") or []
    identity = report.get("identity") or {}
    if not jobs or digest(jobs) != identity.get("job_manifest_sha256"):
        errors.append("Invalid or absent job manifest")
    if expected_jobs is not None and jobs != expected_jobs:
        errors.append("Unexpected job manifest")
    expected = {job["id"]: job for job in (expected_jobs if expected_jobs is not None else jobs)}
    rows = report.get("runs") or []
    row_ids = Counter(row.get("id") for row in rows)
    if set(row_ids) != set(expected) or any(n != 1 for n in row_ids.values()) or len(expected) != len(jobs):
        errors.append("Missing, duplicate or unexpected qualification records")
    kind = report.get("execution_kind")
    if kind not in {"mock", "real_bambu_studio"} or kind != identity.get("execution_kind") or (require_real and kind != "real_bambu_studio"):
        errors.append("Incompatible execution provenance")

    completed = 0
    excluded = []
    for row in rows:
        job_id = row.get("id")
        job = expected.get(job_id)
        if job is None:
            continue
        if any(row.get(k) != v for k, v in job.items() if k != "expected_rejection"):
            errors.append(f"{job_id}: mismatched job identity")
        if row.get("execution_kind") != kind:
            errors.append(f"{job_id}: mixed execution provenance")
        if digest(row) != (report.get("run_fingerprints") or {}).get(job_id):
            errors.append(f"{job_id}: altered raw record")
        if job.get("source"):
            try:
                if hashlib.sha256(Path(job["source"]).read_bytes()).hexdigest() != job.get("geometry_sha256"):
                    errors.append(f"{job_id}: source geometry checksum mismatch")
            except OSError as exc:
                errors.append(f"{job_id}: source geometry unreadable: {exc}")
        if not row.get("passed"):
            excluded.append(job_id)
            continue
        if row.get("rejection"):
            expected_rejection = "explicit_variant_unavailable" if job.get("reject_material_mismatch") else job.get("expected_rejection")
            if row["rejection"] == expected_rejection and row.get("invocations") == 0:
                completed += 1
                continue
            errors.append(f"{job_id}: incorrect rejection")
            continue
        if job.get("expected_rejection") or job.get("reject_material_mismatch"):
            errors.append(f"{job_id}: expected rejection was not observed")
            continue
        expected_event = "MOCK_EVALUATION" if kind == "mock" else "REAL_SLICER_INVOCATION"
        events = [event for event in row.get("events") or [] if event.get("event_kind") == expected_event]
        if not events or len(events) != row.get("invocations") or any(
            event.get("event_kind") in {"MOCK_EVALUATION", "REAL_SLICER_INVOCATION"} - {expected_event}
            for event in row.get("events") or []
        ):
            errors.append(f"{job_id}: invocation evidence does not reconcile")
            continue
        try:
            project = Path(row["project"])
            observed = collect_project_evidence(project)
            inspected = observed["inspection"]
            if not (observed["execution_kind"] == kind and observed["published"] and observed["verification_complete"]
                    and observed["report_checksum_matches"] and observed["geometry_checksum_matches"]
                    and inspected["checksum_matches"] and inspected["contract_compliant"]
                    and inspected["observed_sha256"] == row.get("artifact_sha256")):
                raise ValueError("invalid verification evidence")
            slice_record = _load(project / "reports" / "slice_report.json")
            config = slice_record["configuration"]
            if config.get("filament_variant") != job["profile"]:
                raise ValueError("material variant differs from the published slice")
            if row.get("configuration_fingerprint") != config.get("configuration_fingerprint"):
                raise ValueError("selected configuration differs from the published slice")
            if (row.get("observed_evidence") or {}).get("quality_contract") != observed["quality_contract"]:
                raise ValueError("quality contract differs from the published project")
            saved_optimization = slice_record.get("optimization") or {}
            if any((row.get("optimization") or {}).get(field) != saved_optimization.get(field)
                   for field in ("engine", "algorithm")):
                raise ValueError("engine or algorithm differs from the published slice")
            if any(type(row.get(metric)) not in (int, float) or not math.isfinite(row[metric]) or row[metric] <= 0
                   for metric in ("filament_grams", "prediction_seconds")):
                raise ValueError("required measurements missing")
            if any(row[metric] != slice_record["stats"].get(metric) for metric in ("filament_grams", "prediction_seconds")):
                raise ValueError("measurements differ from the published slice")
        except (ValueError, KeyError, OSError, BadZipFile) as exc:
            errors.append(f"{job_id}: {exc}")
        else:
            completed += 1
    mandatory_exclusions = [job_id for job_id in excluded if not expected[job_id].get("optional")]
    if report.get("status") in {"REAL_SLICER_VERIFIED", "MOCK_VERIFIED"} and (errors or mandatory_exclusions):
        errors.append("Reported successful qualification is unsupported")
    if report.get("production_qualified"):
        errors.append("Harness evidence cannot itself establish production qualification")
    return {"errors": errors, "population": len(expected), "independently_completed": completed,
            "excluded": excluded, "mandatory_exclusions": mandatory_exclusions, "execution_kind": kind}
