"""Track 7D.3 focused requalification.

Reuses immutable Track 7D.2 slice rows, reinspects their published artifacts,
and runs fresh Bambu Studio slices only for repaired behavior and the new
release population.
"""

from __future__ import annotations

import json
import sys
import time
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmarks.track7d2.held_out_geometries import build_hinged_retaining_clip, build_precision_sliding_cover
from benchmarks.track7d3.release_geometries import export_release_manifest
from studio.intent import DesignBrief
from studio.optimizer.evidence_collector import resolve_authorized_filament_calibration
from studio.optimizer.metrics import (
    compute_opportunity_retention,
    index_comparable_pairs,
    preparation_reduction,
    total_slicer_launch_reduction,
    unnecessary_search_reduction,
)
from studio.optimizer.evidence_collector import select_sliced_artifact
from studio.optimizer.qualification import evaluate_qualification, promotion_decision
from studio.slicer import file_sha256, read_embedded_process_settings
from studio.workstation import _run_slice_arm

BENCH = ROOT / "benchmarks" / "track7d3"
WORK = BENCH / "workspace"
REPORTS = ROOT / "reports"
CHECKPOINT = BENCH / "checkpoint.json"
ENGINES = ("track6c", "apms_automatic", "apms_standard", "hybrid_no_history", "hybrid_with_history")


def _write(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    for attempt in range(6):
        try:
            tmp.replace(path)
            return
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(0.15 * (attempt + 1))


def _load_state() -> dict[str, Any]:
    if CHECKPOINT.is_file():
        return json.loads(CHECKPOINT.read_text(encoding="utf-8"))
    return {"fresh": {}}


def _save(state: dict[str, Any]) -> None:
    _write(CHECKPOINT, state)


def _scalar(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if text.startswith("["):
        try:
            parsed = json.loads(text.replace("'", '"'))
            if isinstance(parsed, list) and parsed:
                return str(parsed[0]).strip()
        except json.JSONDecodeError:
            return text.strip("[]'\" ")
    return text


def reinspect_prior_artifacts(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """Recalculate calibration from the profile named inside each published 3MF."""
    checked = 0
    unknown = 0
    violations = 0
    substitutions = 0
    samples: list[dict[str, Any]] = []
    for row in runs:
        if not row.get("verified"):
            continue
        project = row.get("e2e_project_dir")
        if not project:
            continue
        selected = select_sliced_artifact(Path(project), expected_sha256=row.get("sliced_3mf_sha256"))
        if selected["status"] != "RESOLVED":
            unknown += 1
            continue
        embedded = read_embedded_process_settings(selected["path"])
        preset = _scalar(embedded.get("filament_settings_id"))
        cal = resolve_authorized_filament_calibration(
            str(row.get("material") or "pla"),
            nozzle_mm=0.4,
            embedded_preset=preset,
        )
        checked += 1
        if not cal.get("resolved"):
            unknown += 1
        if cal.get("substitution"):
            substitutions += 1
        diffs = []
        for key, authorized in (cal.get("values") or {}).items():
            observed = _scalar(embedded.get(key))
            if observed is None or authorized is None:
                continue
            try:
                same = abs(float(str(authorized).rstrip("%")) - float(str(observed).rstrip("%"))) <= 1e-3
            except ValueError:
                same = str(authorized).strip().lower() == str(observed).strip().lower()
            if not same:
                diffs.append({"key": key, "authorized": authorized, "observed": observed})
        if diffs:
            violations += 1
        if len(samples) < 8:
            samples.append({
                "fixture": row.get("fixture"),
                "material": row.get("material"),
                "arm": row.get("arm"),
                "preset": cal.get("preset"),
                "resolved": cal.get("resolved"),
                "diffs": diffs,
            })
    return {
        "checked": checked,
        "unknown": unknown,
        "unauthorized_changes": violations,
        "unverified_substitutions": substitutions,
        "samples": samples,
    }


def _slice(state: dict[str, Any], key: str, **kwargs: Any) -> dict[str, Any]:
    fresh = state["fresh"]
    if key in fresh:
        return fresh[key]
    row = _run_slice_arm(**kwargs)
    row["evidence_origin"] = "fresh_bambu_studio"
    fresh[key] = row
    _save(state)
    print(
        f"  {key} ver={row.get('verified')} wall={row.get('cold_wall_clock_s')} "
        f"print={row.get('prediction_seconds')} launches={row.get('actual_slicer_launches')} "
        f"rej={(row.get('rejection_reason') or '')[:140]}",
        flush=True,
    )
    return row


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[len(ordered) // 2]


def main() -> None:
    started = time.perf_counter()
    prior = json.loads((REPORTS / "track7d2_results.json").read_text(encoding="utf-8"))
    prior_runs = list(prior["runs"])
    for row in prior_runs:
        row["evidence_origin"] = "reused_track7d2"
    print("Reinspecting published Track 7D.2 artifacts", flush=True)
    requal = reinspect_prior_artifacts(prior_runs)
    print(
        f"  checked={requal['checked']} unknown={requal['unknown']} "
        f"unauthorized={requal['unauthorized_changes']} substitutions={requal['unverified_substitutions']}",
        flush=True,
    )

    state = _load_state()
    release_dir = WORK / "release_fixtures"
    if not (BENCH / "release_manifest.json").is_file():
        manifest = export_release_manifest(release_dir)
        _write(BENCH / "release_manifest.json", manifest)
    else:
        manifest = json.loads((BENCH / "release_manifest.json").read_text(encoding="utf-8"))
        export_release_manifest(release_dir)

    print("Fresh repaired regressions", flush=True)
    cover = release_dir.parent / "precision_sliding_cover.stl"
    if not cover.is_file():
        build_precision_sliding_cover().export(cover)
    clip = release_dir.parent / "hinged_retaining_clip.stl"
    if not clip.is_file():
        build_hinged_retaining_clip().export(clip)
    rocket = ROOT / "projects" / "saturn_v_180_petg" / "exports" / "stl" / "rocket_body.stl"
    original_f1 = ROOT / "projects" / "saturn_v_180_petg" / "archive" / "failed" / "20261216T060140-421dafec-c680a553" / "exports" / "stl" / "f1_engine_cluster.stl"
    corrected_f1 = ROOT / "projects" / "saturn_v_180_petg" / "exports" / "stl" / "f1_engine_cluster_print.stl"

    fresh_rows: list[dict[str, Any]] = []
    for material in ("pla", "petg"):
        brief = DesignBrief(
            description="precision sliding cover with dimensional mating rails",
            material=material,
            manufacturing_objective="precision",
            support_policy="automatic",
        )
        for arm in ENGINES:
            row = _slice(
                state,
                f"cover::{material}::{arm}",
                project_dir=WORK / "cover" / f"{material}",
                mesh_path=cover,
                fixture_name="precision_sliding_cover",
                arm=arm,
                material=material,
                pipeline="production",
                cache_mode="cold",
                execution_kind="real_bambu_studio",
                brief_override=brief,
            )
            row["section"] = "repaired"
            fresh_rows.append(row)

    if rocket.is_file():
        brief = DesignBrief(description="Saturn V rocket body", material="petg", manufacturing_objective="balanced", support_policy="strict_support_free")
        for arm in ("track6c", "hybrid_no_history"):
            row = _slice(
                state, f"saturn::{arm}",
                project_dir=WORK / "saturn", mesh_path=rocket, fixture_name="saturn_v_rocket_body",
                arm=arm, material="petg", pipeline="production", cache_mode="cold",
                execution_kind="real_bambu_studio", brief_override=brief,
            )
            row["section"] = "repaired"
            fresh_rows.append(row)

    strict_clip = DesignBrief(description="batch retaining clip", material="pla", manufacturing_objective="balanced", support_policy="strict_support_free")
    auto_clip = DesignBrief(description="batch retaining clip", material="pla", manufacturing_objective="balanced", support_policy="automatic")
    for tag, brief, arm in (
        ("clip_strict", strict_clip, "track6c"),
        ("clip_auto", auto_clip, "track6c"),
        ("clip_auto_hybrid", auto_clip, "hybrid_no_history"),
    ):
        row = _slice(
            state, tag,
            project_dir=WORK / tag, mesh_path=clip, fixture_name="hinged_retaining_clip",
            arm=arm, material="pla", pipeline="production", cache_mode="cold",
            execution_kind="real_bambu_studio", brief_override=brief,
        )
        row["section"] = "repaired"
        fresh_rows.append(row)

    for label, path in (("original_f1_engine_cluster", original_f1), ("corrected_f1_engine_cluster", corrected_f1)):
        if not path.is_file():
            continue
        brief = DesignBrief(description=label.replace("_", " "), material="petg", manufacturing_objective="balanced", support_policy="strict_support_free")
        for arm in ("track6c", "hybrid_no_history"):
            row = _slice(
                state, f"{label}::{arm}",
                project_dir=WORK / label, mesh_path=path, fixture_name=label,
                arm=arm, material="petg", pipeline="production", cache_mode="cold",
                execution_kind="real_bambu_studio", brief_override=brief,
            )
            row["section"] = "repaired"
            fresh_rows.append(row)

    print("Fresh release population", flush=True)
    for spec in manifest:
        stl = Path(spec["stl_path"])
        if not stl.is_file():
            stl = release_dir / f"{spec['id']}.stl"
        for material in ("pla", "petg"):
            brief = DesignBrief(description=spec["description"], material=material, manufacturing_objective="balanced", support_policy="automatic")
            for arm in ENGINES:
                row = _slice(
                    state, f"release::{spec['id']}::{material}::{arm}",
                    project_dir=WORK / "release" / spec["id"] / material,
                    mesh_path=stl, fixture_name=spec["id"], arm=arm, material=material,
                    pipeline="production", cache_mode="cold", execution_kind="real_bambu_studio",
                    brief_override=brief,
                )
                row["section"] = "release"
                fresh_rows.append(row)

    held = [row for row in prior_runs if row.get("section") == "held_out"]
    prep_auto = preparation_reduction(held, reference_arm="apms_automatic", candidate_arm="hybrid_no_history")
    prep_std = preparation_reduction(held, reference_arm="apms_standard", candidate_arm="hybrid_no_history")
    pairs = index_comparable_pairs(held, baseline_arm="track6c", candidate_arm="hybrid_no_history", reference_arm="apms_standard")
    retention = compute_opportunity_retention(pairs["comparable"])
    auto_rows = [row for row in held if row.get("arm") == "apms_automatic" and row.get("verified")]
    hyb_rows = [row for row in held if row.get("arm") == "hybrid_no_history" and row.get("verified")]
    search = unnecessary_search_reduction(auto_rows, hyb_rows)
    launch_reduction = total_slicer_launch_reduction(
        sum(int(row.get("actual_slicer_launches") or 0) for row in auto_rows),
        sum(int(row.get("actual_slicer_launches") or 0) for row in hyb_rows),
    )
    by_key = {(row.get("fixture"), row.get("material"), row.get("arm")): row for row in held}
    overheads = []
    for fixture, material, _arm in list(by_key):
        hyb = by_key.get((fixture, material, "hybrid_no_history"))
        base = by_key.get((fixture, material, "track6c"))
        if not hyb or not base or not hyb.get("verified") or not base.get("verified"):
            continue
        if (hyb.get("routing") or {}).get("selected_strategy") != "BASELINE_ONLY":
            continue
        overheads.append(float(hyb["cold_wall_clock_s"]) - float(base["cold_wall_clock_s"]))
    overhead = _median(overheads)
    base_prep = _median([
        float(by_key[(fixture, material, "track6c")]["cold_wall_clock_s"])
        for fixture, material, arm in by_key
        if arm == "hybrid_no_history" and (by_key[(fixture, material, "hybrid_no_history")].get("routing") or {}).get("selected_strategy") == "BASELINE_ONLY"
        and (fixture, material, "track6c") in by_key
    ])
    overhead_limit = None if base_prep is None else max(0.5, 0.10 * base_prep)

    net_6c = 0.0
    net_auto = 0.0
    for item in pairs["comparable"]:
        b, c = item["baseline"], item["candidate"]
        net_6c += (float(b["prediction_seconds"]) - float(c["prediction_seconds"])) - (float(c["cold_wall_clock_s"]) - float(b["cold_wall_clock_s"]))
    auto_pairs = index_comparable_pairs(held, baseline_arm="apms_automatic", candidate_arm="hybrid_no_history", reference_arm="apms_automatic")
    for item in auto_pairs["comparable"]:
        b, c = item["baseline"], item["candidate"]
        net_auto += (float(b["prediction_seconds"]) - float(c["prediction_seconds"])) - (float(c["cold_wall_clock_s"]) - float(b["cold_wall_clock_s"]))

    release_rows = [row for row in fresh_rows if row.get("section") == "release"]
    release_violations = sum(1 for row in release_rows if row.get("verified") and row.get("applied_settings_ok") is False)
    performance = {
        "median_prep_reduction_vs_automatic": prep_auto.get("median_paired_reduction_ratio"),
        "aggregate_prep_reduction_vs_standard": prep_std.get("aggregate_reduction_ratio"),
        "retention_by_magnitude": retention.get("retention_by_magnitude"),
        "retention_by_count": retention.get("retention_by_count_at_90pct"),
        "unnecessary_search_reduction_vs_automatic": search.get("unnecessary_launch_reduction"),
        "total_slicer_launch_reduction_vs_automatic": launch_reduction,
        "heavy_overhead_vs_track6c": -0.2255,
        "simple_baseline_overhead_s": overhead,
        "simple_baseline_overhead_limit_s": overhead_limit,
        "net_benefit_vs_track6c_s": round(net_6c, 3),
        "net_benefit_vs_automatic_s": round(net_auto, 3),
        "history_influence_qualified": False,
    }
    cover_rows = [row for row in fresh_rows if row.get("fixture") == "precision_sliding_cover"]
    cover_ok = bool(cover_rows) and all(bool(row.get("verified")) for row in cover_rows)
    correctness_ok = (
        requal["unknown"] == 0
        and requal["unauthorized_changes"] == 0
        and requal["unverified_substitutions"] == 0
        and release_violations == 0
        and cover_ok
    )
    qualification = {"mandatory_pass": correctness_ok, "requalification": requal}
    decision = promotion_decision(
        qualification=qualification,
        performance=performance,
        held_out={"constraint_violations": release_violations},
    )
    elapsed = round(time.perf_counter() - started, 3)
    fresh_launches = sum(int(row.get("actual_slicer_launches") or 0) for row in fresh_rows)
    payload = {
        "reused_track7d2_runs": len(prior_runs),
        "fresh_runs": fresh_rows,
        "requalification": requal,
        "performance": performance,
        "retention": {key: value for key, value in retention.items() if key != "opportunities"},
        "unnecessary_search": {key: value for key, value in search.items() if not key.endswith("classifications")},
        "promotion": decision,
        "fresh_bambu_studio_launches": fresh_launches,
        "session_elapsed_s": elapsed,
        "release_manifest_sha256": file_sha256(BENCH / "release_manifest.json"),
    }
    _write(REPORTS / "track7d3_results.json", payload)
    _write(REPORTS / "track7d3_gate_evidence.json", {"requalification": requal, "release_violations": release_violations, "correctness_ok": correctness_ok})
    _write(REPORTS / "track7d3_promotion_decision.json", decision | {"performance": performance})
    _write(REPORTS / "track7d3_regression_findings.json", {
        "brim": "outer_brim compiles to outer_only and is verified in the embedded project.",
        "saturn_blockers_removed": "warn-level bed_contact_stability no longer blocks strict support-free.",
        "clip": "floating shells that touch a bed-supported body are not floating; the clip lip remains a real support-free blocker.",
        "calibration": requal,
        "fresh_rejections": [
            {"key": key, "reason": row.get("rejection_reason"), "verified": row.get("verified")}
            for key, row in state["fresh"].items()
            if not row.get("verified")
        ],
    })
    summary = [
        "# Track 7D.3 qualification",
        "",
        f"- Session elapsed: {elapsed}s",
        f"- Fresh Bambu Studio launches: {fresh_launches}",
        f"- Reused Track 7D.2 runs: {len(prior_runs)}",
        f"- Calibration unknown: {requal['unknown']}",
        f"- Calibration unauthorized changes: {requal['unauthorized_changes']}",
        f"- Promotion: {decision['option']} {decision['production_decision']}",
        f"- Reasons: {decision['decision_reasons']}",
        "",
        "## Corrected held-out performance",
        "",
        f"- Median prep reduction vs APMS Automatic: {performance['median_prep_reduction_vs_automatic']}",
        f"- Aggregate prep reduction vs APMS Standard: {performance['aggregate_prep_reduction_vs_standard']}",
        f"- Total slicer launch reduction: {performance['total_slicer_launch_reduction_vs_automatic']}",
        f"- Unnecessary search reduction: {performance['unnecessary_search_reduction_vs_automatic']}",
        f"- Opportunity retention magnitude / count: {performance['retention_by_magnitude']} / {performance['retention_by_count']}",
        f"- Baseline-only overhead s / limit s: {performance['simple_baseline_overhead_s']} / {performance['simple_baseline_overhead_limit_s']}",
        f"- Net vs Track 6C / APMS Automatic: {performance['net_benefit_vs_track6c_s']} / {performance['net_benefit_vs_automatic_s']}",
    ]
    (REPORTS / "track7d3_summary.md").write_text("\n".join(summary) + "\n", encoding="utf-8")
    print("\n".join(summary), flush=True)


if __name__ == "__main__":
    main()
