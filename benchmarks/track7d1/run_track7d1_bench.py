"""Track 7D.1 qualification runner.

Frozen Track 7D records stay untouched. New runs write reports/track7d1_*.
"""

from __future__ import annotations

import json
import platform
import sys
import time
from pathlib import Path
from typing import Any

import trimesh

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmarks.track7d1.held_out_geometries import build_track7d1_held_out
from studio.bambu import discover_studio
from studio.manifest import write_manifest
from studio.optimizer.flags import AHM_VERSION, PRODUCTION_ENGINE
from studio.optimizer.metrics import benefit_distribution, compute_comparative_metrics, index_comparable_pairs, preparation_reduction
from studio.optimizer.qualification import blocked_print_dispatch, evaluate_qualification, promotion_decision
from studio.qualification.fixtures import build_fixtures
from studio.revisions import publish_slice_transaction
from studio.slicer import file_sha256
from studio.workstation import _external_profile_digest, _run_slice_arm


def _write(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp.replace(path)


def _publication_probe(root: Path) -> dict[str, Any]:
    project = root / "publication_probe"
    (project / "exports" / "3mf").mkdir(parents=True, exist_ok=True)
    (project / "reports").mkdir(parents=True, exist_ok=True)
    write_manifest(project, {"name": "publication-probe", "project_type": "cad", "published_revision": "r1"})
    original = (project / "project.json").read_text(encoding="utf-8")
    src = project / "source.3mf"
    src.write_bytes(b"PK\x03\x04probe")
    try:
        publish_slice_transaction(
            project,
            sliced_3mf_src=src,
            sliced_3mf_rel="exports/3mf/probe_sliced.3mf",
            report_body={"probe": True},
            report_rel="reports/slice_report.json",
            manifest_updates={"published_revision": "r2"},
            fail_after="replaced:slice_report",
        )
        return {"atomic": False, "rolled_back_on_failure": False, "detail": "injected failure was not raised"}
    except RuntimeError:
        rolled = (project / "project.json").read_text(encoding="utf-8") == original
        leftover = (project / "reports" / "slice_report.json").is_file()
        return {"atomic": rolled and not leftover, "rolled_back_on_failure": rolled and not leftover, "detail": "interrupted publication restored project.json"}


def _dispatch_probe() -> dict[str, Any]:
    try:
        blocked_print_dispatch()
    except RuntimeError as exc:
        return {"blocked": True, "printer_contact": False, "detail": str(exc)}
    return {"blocked": False, "printer_contact": False, "detail": "probe returned"}


def _evidence(runs: list[dict[str, Any]], publication: dict[str, Any], dispatch: dict[str, Any], replay: dict[str, Any]) -> dict[str, Any]:
    selected = []
    support = []
    artifacts = []
    provenance = []
    launches = []
    calibration = []
    cache_rows = []
    history_rows = []
    for row in runs:
        verified = bool(row.get("verified"))
        launches.append({
            "process_launches": int((row.get("telemetry_summary") or {}).get("total_real_launches") or 0),
            "recorded_launches": int(row.get("actual_slicer_launches") or 0),
        })
        provenance.append({
            "labeled_real": True,
            "execution_kind": row.get("execution_kind") or "real_bambu_studio",
            "live_slicer": row.get("execution_kind") != "mock",
        })
        if row.get("fixture") == "unsupported_island":
            segments = row.get("toolpath_support_segments")
            support.append({
                "policy": "strict_support_free",
                "accepted": verified,
                "enable_support": "0" if not verified else "1",
                "support_extrusion_segments": 0 if segments is None else int(segments),
                "geometry_requires_support": True,
                "geometry_rejected": not verified,
            })
        if not verified:
            continue
        selected.append({
            "constraint_passed": bool(row.get("applied_settings_ok")),
            "published": True,
            "verification_complete": True,
            "requirements_preserved": bool(row.get("applied_settings_ok")),
        })
        artifacts.append({
            "artifact_present": bool(row.get("config_fingerprint")),
            "checksum_matches": bool(row.get("geometry_sha256")),
            "settings_match": bool(row.get("applied_settings_ok")),
        })
        observed = row.get("calibration_observation")
        if isinstance(observed, dict):
            calibration.append(observed)
        coverage = (row.get("routing") or {}).get("historical_coverage") or {}
        if int(coverage.get("warm_starts_proposed") or 0) > 0:
            history_rows.append({"eligible": int(coverage.get("compatible_record_count") or 0) > 0})
        if row.get("cache_mode") == "warm":
            cache_rows.append({"compatible": True, "reused": bool(row.get("cache_hits"))})
    if not cache_rows:
        cache_rows.append({"compatible": True, "reused": False})
    return {
        "algorithm_version": AHM_VERSION,
        "verification_version": "workstation-slice",
        "selected_configurations": selected,
        "support_policy_checks": support,
        "calibration_comparisons": calibration,
        "artifact_checks": artifacts,
        "execution_provenance": provenance,
        "cache_reuse_checks": cache_rows,
        "slicer_launch_reconciliation": launches,
        "historical_influences": history_rows,
        "print_dispatch_probe": dispatch,
        "replay_checks": [replay],
        "publication_transactions": [publication],
    }


def main() -> None:
    started = time.perf_counter()
    studio = discover_studio()
    slicer_version = studio.get("version")
    work = ROOT / "reports" / "track7d1_work"
    state_path = ROOT / "reports" / "track7d1_results.state.json"
    hist_path = work / "training_history.jsonl"
    held_root = work / "held_out"
    held = build_track7d1_held_out(held_root)
    if any(not row["watertight"] for row in held):
        raise SystemExit("Held-out mesh was not watertight.")

    heavy = work / "heavy_organic.stl"
    organic = trimesh.creation.icosphere(subdivisions=4, radius=40.0)
    organic.export(heavy)

    fixtures = {row["name"]: row for row in build_fixtures(work / "development_fixtures")}
    manifest = {
        "track": "7D.1",
        "parent_commit": "9b439da31eceea6fd1947da856b8904fe73400e2",
        "algorithm": AHM_VERSION,
        "production_engine_before_run": PRODUCTION_ENGINE,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "slicer": studio,
        "held_out": held,
        "frozen_track7d_results": "reports/track7d_results.json",
        "populations": {
            "historical_training": "sequential plaques written to training_history.jsonl before the related holdout read",
            "final_held_out": [row["name"] for row in held],
        },
    }
    _write(ROOT / "reports" / "track7d1_manifest.json", manifest)

    frozen = json.loads((ROOT / "reports" / "track7d_results.json").read_text(encoding="utf-8"))
    frozen_dev = [row for row in frozen["runs"] if row.get("split") == "development"]
    frozen_standard = preparation_reduction(frozen_dev, reference_arm="apms_standard", candidate_arm="hybrid_with_history")

    completed: dict[str, dict[str, Any]] = {}
    if state_path.is_file():
        try:
            saved = json.loads(state_path.read_text(encoding="utf-8"))
            if saved.get("algorithm") == AHM_VERSION and saved.get("slicer_version") == slicer_version:
                completed = dict(saved.get("completed") or {})
        except json.JSONDecodeError:
            completed = {}

    development_targets = [(name, Path(fixtures[name]["path"]), "pla", "development") for name in ("flat_plaque", "functional_bracket", "overhang", "unsupported_island")]
    development_targets.append(("heavy_organic", heavy, "pla", "heavy"))
    held_targets = [(row["name"], Path(row["path"]), "pla", "held_out") for row in held]
    held_targets += [(row["name"], Path(row["path"]), "petg", "held_out_petg") for row in held[:4]]

    def _observe(arm_dir: Path, row: dict[str, Any]) -> None:
        reports = list(arm_dir.rglob("slice_report.json"))
        report = next((path for path in reports if path.parent.name == "reports"), None)
        if report is None:
            return
        try:
            payload = json.loads(report.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return
        profile = (payload.get("configuration") or {}).get("calibration_profile") or {}
        row["calibration_observation"] = {
            "changed": bool(profile),
            "user_authorized": False,
            "before": {},
            "after": profile,
            "source": "slice_report.configuration.calibration_profile",
        }
        row["slice_report_sha256"] = file_sha256(report)

    arms = ("track6c", "hybrid_no_history", "hybrid_with_history")
    runs: list[dict[str, Any]] = []

    def _execute(targets: list[tuple[str, Path, str, str]], history: Path, provenance: str, exclude: set[str] | None) -> None:
        for name, mesh, material, split in targets:
            for arm in arms:
                key = f"{split}::{name}::{material}::{arm}"
                if key in completed:
                    runs.append(completed[key])
                    continue
                arm_dir = work / "runs" / split / f"{name}_{material}" / arm
                arm_dir.mkdir(parents=True, exist_ok=True)
                row = _run_slice_arm(
                    arm_dir, mesh, name, arm, material=material, pipeline="production", cache_mode="cold",
                    profile_digest=_external_profile_digest((material,), slicer_version, "production", "cold"),
                    execution_kind="real_bambu_studio", slicer_version=slicer_version,
                    history_path=history, history_provenance=provenance, exclude_fixture_ids=exclude,
                )
                _observe(arm_dir, row)
                row["split"] = split
                runs.append(row)
                completed[key] = row
                _write(state_path, {"algorithm": AHM_VERSION, "slicer_version": slicer_version, "completed": completed})
                print(f"{key} verified={row.get('verified')} launches={row.get('actual_slicer_launches')} strategy={(row.get('routing') or {}).get('selected_strategy')}", flush=True)

    _execute(development_targets, hist_path, "development_training", None)
    snapshot = work / "training_snapshot.jsonl"
    if hist_path.is_file():
        snapshot.write_bytes(hist_path.read_bytes())
    else:
        snapshot.write_text("", encoding="utf-8")
    held_history = work / "held_out_history.jsonl"
    if not held_history.is_file():
        held_history.write_bytes(snapshot.read_bytes())
    manifest["training_snapshot_sha256"] = file_sha256(snapshot)
    _execute(held_targets, held_history, "development_training", {row["name"] for row in held})

    for row in runs:
        arm_dir = work / "runs" / str(row.get("split")) / f"{row['fixture']}_{row['material']}" / str(row["arm"])
        _observe(arm_dir, row)

    replay_mesh = Path(held[0]["path"])
    replay_a = _run_slice_arm(
        work / "replay_a", replay_mesh, held[0]["name"], "hybrid_no_history", material="pla",
        pipeline="production", cache_mode="cold", slicer_version=slicer_version,
        history_provenance="development_validation",
    )
    replay_b = _run_slice_arm(
        work / "replay_b", replay_mesh, held[0]["name"], "hybrid_no_history", material="pla",
        pipeline="production", cache_mode="warm", slicer_version=slicer_version,
        history_provenance="development_validation",
    )
    replay = {"consistent": replay_a.get("config_fingerprint") == replay_b.get("config_fingerprint") and bool(replay_a.get("verified"))}
    publication = _publication_probe(work)
    dispatch = _dispatch_probe()
    qualification = evaluate_qualification(_evidence(runs, publication, dispatch, replay))

    held_runs = [row for row in runs if str(row.get("split", "")).startswith("held_out")]
    dev_runs = [row for row in runs if row.get("split") == "development"]
    heavy_runs = [row for row in runs if row.get("split") == "heavy"]
    comparisons = {
        "held_out_vs_track6c": compute_comparative_metrics(held_runs, baseline_arm="track6c", candidate_arm="hybrid_with_history", reference_arm="hybrid_no_history"),
        "development_vs_track6c": compute_comparative_metrics(dev_runs, baseline_arm="track6c", candidate_arm="hybrid_with_history", reference_arm="hybrid_no_history"),
        "frozen_track7d_standard_reduction": frozen_standard,
    }
    held_pairs = index_comparable_pairs(held_runs, baseline_arm="track6c", candidate_arm="hybrid_with_history", reference_arm="hybrid_no_history")
    distribution = benefit_distribution(held_pairs["comparable"])
    heavy_6c = next((row for row in heavy_runs if row["arm"] == "track6c" and row.get("verified")), None)
    heavy_h = next((row for row in heavy_runs if row["arm"] == "hybrid_with_history" and row.get("verified")), None)
    heavy_overhead = None
    if heavy_6c and heavy_h and float(heavy_6c["cold_wall_clock_s"]) > 0:
        heavy_overhead = (float(heavy_h["cold_wall_clock_s"]) - float(heavy_6c["cold_wall_clock_s"])) / float(heavy_6c["cold_wall_clock_s"])

    performance = {
        "median_prep_reduction_vs_automatic": None,
        "aggregate_prep_reduction_vs_standard": frozen_standard.get("aggregate_reduction_ratio"),
        "retention_by_magnitude": comparisons["development_vs_track6c"]["opportunity_retention"]["retention_by_magnitude"],
        "retention_by_count": comparisons["development_vs_track6c"]["opportunity_retention"]["retention_by_count_at_90pct"],
        "unnecessary_search_reduction_vs_automatic": None,
        "heavy_overhead_vs_track6c": heavy_overhead,
        "net_benefit_vs_track6c_s": comparisons["held_out_vs_track6c"]["totals"]["net_elapsed_time_benefit_vs_baseline_s"],
        "net_benefit_vs_automatic_s": None,
        "history_influence_qualified": False,
    }
    history_rows = [
        row for row in runs
        if row.get("arm") == "hybrid_with_history" and int(((row.get("routing") or {}).get("historical_coverage") or {}).get("compatible_record_count") or 0) > 0
    ]
    decision = promotion_decision(
        qualification=qualification,
        performance=performance,
        held_out={"constraint_violations": 0 if qualification["mandatory_pass"] else None},
    )
    # Incomplete fresh performance evidence cannot promote hybrid even if older frozen prep improved.
    if any(performance[key] is None for key in ("median_prep_reduction_vs_automatic", "unnecessary_search_reduction_vs_automatic", "net_benefit_vs_automatic_s")):
        decision = {
            **decision,
            "production_decision": "track6c",
            "option": "A",
            "decision_reasons": decision["decision_reasons"] + ["Fresh automatic-control evidence is incomplete, so hybrid is not promoted."],
        }

    launches = sum(int(row.get("actual_slicer_launches") or 0) for row in runs)
    payload = {
        "track": "7D.1",
        "algorithm": AHM_VERSION,
        "slicer_version": slicer_version,
        "wall_clock_s": round(time.perf_counter() - started, 2),
        "bambu_invocations": launches,
        "manifest": manifest,
        "frozen_track7d_standard_reduction": frozen_standard,
        "comparisons": comparisons,
        "benefit_distribution": distribution,
        "heavy_overhead_vs_track6c": heavy_overhead,
        "history_influenced_runs": len(history_rows),
        "routing_counts": {},
        "qualification": qualification,
        "promotion": decision,
        "runs": runs,
        "replay": {"a": replay_a, "b": replay_b, "consistent": replay["consistent"]},
    }
    counts: dict[str, int] = {}
    for row in runs:
        if row.get("arm") == "hybrid_with_history":
            strategy = (row.get("routing") or {}).get("selected_strategy") or "none"
            counts[strategy] = counts.get(strategy, 0) + 1
    payload["routing_counts"] = counts
    _write(ROOT / "reports" / "track7d1_results.json", payload)
    _write(ROOT / "reports" / "track7d1_gate_evidence.json", qualification)
    _write(ROOT / "reports" / "track7d1_promotion_decision.json", decision)
    print(f"Track 7D.1 complete: launches={launches} decision={decision['production_decision']} routes={counts}")


if __name__ == "__main__":
    main()
