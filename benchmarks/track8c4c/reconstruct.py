"""Read-only reconstruction of Track 8C.4B workstation reports.

This module derives counts from raw per-case records. It does not rewrite
prior evidence and does not treat expected review numbers as acceptance
constants.
"""
from __future__ import annotations

import csv
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "reports"

ARMS_BUDGET8_IDENTICAL = (
    "PAIRWISE@8",
    "HIERARCHICAL_PAIRWISE@8",
    "COST_AWARE_HIERARCHICAL_PAIRWISE@8",
    "GEOMETRY_WEIGHTED_MAXIMIN@8",
)
THREE_CANDIDATE_INDICES = (0, 3, 10)


def _load(name: str) -> dict[str, Any]:
    path = REPORTS / name
    if not path.is_file():
        raise FileNotFoundError(name)
    return json.loads(path.read_text(encoding="utf-8"))


def _settings_key(compiled: dict[str, Any] | None) -> tuple[Any, ...]:
    compiled = compiled or {}
    return (
        compiled.get("layer_height_mm"),
        compiled.get("wall_loops"),
        compiled.get("infill_density_pct"),
        compiled.get("infill_pattern"),
        compiled.get("brim_type"),
        compiled.get("supports"),
    )


def reconstruct(reports_dir: Path | None = None) -> dict[str, Any]:
    reports = Path(reports_dir) if reports_dir else REPORTS
    comparison = json.loads((reports / "track8c4b_comparison.json").read_text(encoding="utf-8"))
    paired = json.loads((reports / "track8c4b_paired_summary.json").read_text(encoding="utf-8"))
    historical = json.loads((reports / "track8c4b_historical.json").read_text(encoding="utf-8"))
    smoke = json.loads((reports / "track8c4b_smoke.json").read_text(encoding="utf-8"))
    handle = json.loads((reports / "track8c4b_handle.json").read_text(encoding="utf-8"))
    f1 = json.loads((reports / "track8c4b_f1.json").read_text(encoding="utf-8"))

    cases = comparison.get("results") or []
    eval_status = Counter()
    cache_hits = 0
    uncached = 0
    logical = 0
    per_arm_cache: dict[str, Counter] = defaultdict(Counter)
    identical_settings = {arm: 0 for arm in ARMS_BUDGET8_IDENTICAL}
    identical_success_cases = 0
    ordered_index_agree = 0
    hierarchical_rows = []
    three_rows = []
    per_case_rows = []

    for case in cases:
        case_id = case.get("case_id")
        arms = case.get("arms") or {}
        baseline = arms.get("TRACK6C_BASELINE@1") or {}
        base_dur = ((baseline.get("selected") or {}).get("duration_s"))
        hier = arms.get("HIERARCHICAL_PAIRWISE@8") or {}
        pair = arms.get("PAIRWISE@8") or {}
        success_case = (baseline.get("status") == "SUCCEEDED")
        if success_case:
            identical_success_cases += 1
            ref = hier.get("selected") or {}
            agree = True
            for arm in ARMS_BUDGET8_IDENTICAL:
                selected = (arms.get(arm) or {}).get("selected") or {}
                if _settings_key(selected.get("compiled")) != _settings_key(ref.get("compiled")) or selected.get("duration_s") != ref.get("duration_s"):
                    agree = False
            if agree:
                for arm in ARMS_BUDGET8_IDENTICAL:
                    identical_settings[arm] += 1
        pair_idx = [row.get("index") for row in (pair.get("evaluations") or [])]
        hier_idx = [row.get("index") for row in (hier.get("evaluations") or [])]
        if pair_idx == hier_idx:
            ordered_index_agree += 1

        for arm_name, arm in arms.items():
            for ev in arm.get("evaluations") or []:
                logical += 1
                status = str(ev.get("status") or "UNKNOWN")
                eval_status[status] += 1
                if ev.get("cache_hit"):
                    cache_hits += 1
                    per_arm_cache[arm_name]["hits"] += 1
                else:
                    uncached += 1
                    per_arm_cache[arm_name]["uncached"] += 1
                per_case_rows.append({
                    "source_report": "reports/track8c4b_comparison.json",
                    "job_id": case_id,
                    "arm": arm_name,
                    "evaluation_index": ev.get("index"),
                    "status": status,
                    "duration_s": ev.get("duration_s"),
                    "elapsed_s": ev.get("elapsed_s"),
                    "cache_hit": bool(ev.get("cache_hit")),
                    "layer_height_mm": (ev.get("compiled") or {}).get("layer_height_mm"),
                    "wall_loops": (ev.get("compiled") or {}).get("wall_loops"),
                    "infill_density_pct": (ev.get("compiled") or {}).get("infill_density_pct"),
                    "infill_pattern": (ev.get("compiled") or {}).get("infill_pattern"),
                    "evidence_class": "slicer_prediction" if ev.get("duration_s") is not None else "preparation_or_rejection",
                })

        hier_evals = hier.get("evaluations") or []
        three = []
        for idx in THREE_CANDIDATE_INDICES:
            match = next((row for row in hier_evals if row.get("index") == idx), None)
            three.append(match)
        usable = [row for row in three if row and row.get("status") == "SUCCEEDED" and row.get("duration_s") is not None]
        winner = min(usable, key=lambda row: float(row["duration_s"])) if usable else None
        three_rows.append({
            "case_id": case_id,
            "baseline_duration_s": base_dur,
            "candidates": [
                None if row is None else {
                    "index": row.get("index"),
                    "status": row.get("status"),
                    "duration_s": row.get("duration_s"),
                    "infill_pattern": (row.get("compiled") or {}).get("infill_pattern"),
                    "layer_height_mm": (row.get("compiled") or {}).get("layer_height_mm"),
                    "wall_loops": (row.get("compiled") or {}).get("wall_loops"),
                    "infill_density_pct": (row.get("compiled") or {}).get("infill_density_pct"),
                }
                for row in three
            ],
            "winner_index": None if winner is None else winner.get("index"),
            "winner_pattern": None if winner is None else (winner.get("compiled") or {}).get("infill_pattern"),
            "winner_duration_s": None if winner is None else winner.get("duration_s"),
            "hier_duration_s": ((hier.get("selected") or {}).get("duration_s")),
        })
        hierarchical_rows.append({
            "case_id": case_id,
            "fixture": case.get("fixture"),
            "status": hier.get("status"),
            "selected": hier.get("selected"),
        })

    paired_rows = paired.get("paired_rows") or []
    unavailable = [row for row in paired_rows if row.get("unavailable")]
    hier_paired = [row for row in paired_rows if row.get("arm") == "HIERARCHICAL_PAIRWISE@8"]
    hier_comp = [row for row in hier_paired if row.get("quality_equivalent") and not row.get("unavailable")]
    hier_changed = [row for row in hier_paired if (not row.get("quality_equivalent")) and not row.get("unavailable")]
    hier_unavail = [row for row in hier_paired if row.get("unavailable")]
    nets = [float(row["net_seconds_saved"]) for row in hier_comp if row.get("net_seconds_saved") is not None]
    dragon = [row for row in hier_comp if str(row.get("fixture")) == "dragon"]
    other = [row for row in hier_comp if str(row.get("fixture")) != "dragon"]
    dragon_share = None
    if nets and sum(nets) != 0:
        dragon_share = sum(float(row["net_seconds_saved"]) for row in dragon) / sum(nets)

    usable_three = [row for row in three_rows if row.get("baseline_duration_s") is not None and row.get("winner_duration_s") is not None]
    improved = tied = 0
    pattern_wins = Counter()
    gross = []
    recovered = 0.0
    hier_gross = 0.0
    recovered_ex_dragon = 0.0
    hier_gross_ex_dragon = 0.0
    ties_old_comparable = 0
    old_comparable = 0
    for row in usable_three:
        base = float(row["baseline_duration_s"])
        win = float(row["winner_duration_s"])
        delta = base - win
        gross.append(delta)
        if delta > 0:
            improved += 1
        elif delta == 0:
            tied += 1
        pattern_wins[str(row.get("winner_pattern"))] += 1
        hier_d = row.get("hier_duration_s")
        if hier_d is not None:
            recovered += max(0.0, base - win)
            hier_gross += max(0.0, base - float(hier_d))
            if "dragon" not in str(row.get("case_id")):
                recovered_ex_dragon += max(0.0, base - win)
                hier_gross_ex_dragon += max(0.0, base - float(hier_d))
        paired_match = next((p for p in hier_paired if p.get("case_id") == row.get("case_id")), None)
        if paired_match and paired_match.get("quality_equivalent") and not paired_match.get("unavailable"):
            old_comparable += 1
            if hier_d is not None and abs(float(hier_d) - win) < 1e-9:
                ties_old_comparable += 1

    hist_jobs = historical.get("jobs") or []
    hist_eval = Counter()
    fallback = []
    for job in hist_jobs:
        gen = job.get("generation") or {}
        count = gen.get("eval_count")
        hist_eval[count] += 1
        if gen.get("reobserved_with_current_slicer") or count == 0:
            fallback.append({
                "id": job.get("id"),
                "status": job.get("status"),
                "eval_count": count,
                "reobserved": bool(gen.get("reobserved_with_current_slicer")),
            })

    payload = {
        "read_only": True,
        "cases": len(cases),
        "arms_per_case": sorted({len(case.get("arms") or {}) for case in cases}),
        "logical_evaluations": logical,
        "evaluation_status": dict(eval_status),
        "cache_hits": cache_hits,
        "uncached_evaluations": uncached,
        "paired_rows": len(paired_rows),
        "unavailable_paired_rows": len(unavailable),
        "identical_budget8_success_cases": identical_success_cases,
        "identical_budget8_settings": identical_settings,
        "pairwise_hierarchical_ordered_indices_agree": ordered_index_agree,
        "pairwise_cache": dict(per_arm_cache.get("PAIRWISE@8") or {}),
        "hierarchical_cache": dict(per_arm_cache.get("HIERARCHICAL_PAIRWISE@8") or {}),
        "hierarchical_quality": {
            "comparable": len(hier_comp),
            "changed": len(hier_changed),
            "unavailable": len(hier_unavail),
            "mean_net_s": (sum(nets) / len(nets)) if nets else None,
            "median_net_s": (sorted(nets)[len(nets) // 2] if nets else None),
            "dragon_share_of_net": dragon_share,
            "other_mean_net_s": (sum(float(r["net_seconds_saved"]) for r in other) / len(other)) if other else None,
            "other_median_net_s": (sorted(float(r["net_seconds_saved"]) for r in other)[len(other) // 2] if other else None),
        },
        "three_candidate_replay": {
            "usable_cases": len(usable_three),
            "improved": improved,
            "tied": tied,
            "pattern_wins": dict(pattern_wins),
            "median_gross_s": (sorted(gross)[len(gross) // 2] if gross else None),
            "ties_old_comparable": ties_old_comparable,
            "old_comparable": old_comparable,
            "recovered_gross_s": recovered,
            "hierarchical_gross_s": hier_gross,
            "recovery_ratio": (recovered / hier_gross) if hier_gross else None,
            "recovery_ratio_excluding_dragon": (recovered_ex_dragon / hier_gross_ex_dragon) if hier_gross_ex_dragon else None,
            "retrospective_subset": True,
            "timed_three_trial_execution": False,
        },
        "historical": {
            "jobs": len(hist_jobs),
            "eval_count_histogram": {str(k): v for k, v in hist_eval.items()},
            "fallback_rows": fallback,
        },
        "smoke_jobs": len(smoke.get("jobs") or []),
        "handle_cases": handle.get("count"),
        "f1_original_rejected": f1.get("original_rejected"),
        "f1_corrected_succeeded": f1.get("corrected_succeeded"),
        "physical_evidence": False,
        "three_candidate_rows": three_rows,
        "per_case_evaluations": per_case_rows,
    }
    return payload


def write_outputs(payload: dict[str, Any], out_dir: Path) -> dict[str, str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    analysis = dict(payload)
    rows = analysis.pop("per_case_evaluations")
    analysis.pop("three_candidate_rows", None)
    json_path = out_dir / "track8c4c_reconstruction.json"
    csv_path = out_dir / "track8c4c_per_case.csv"
    json_path.write_text(json.dumps(analysis, indent=2) + "\n", encoding="utf-8")
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()) if rows else ["job_id"])
        writer.writeheader()
        writer.writerows(rows)
    three_path = out_dir / "track8c4c_three_candidate_replay.json"
    three_path.write_text(json.dumps(payload.get("three_candidate_rows") or [], indent=2) + "\n", encoding="utf-8")
    return {"analysis": str(json_path), "csv": str(csv_path), "three_candidate": str(three_path)}


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--reports", default=str(REPORTS))
    parser.add_argument("--out", default=str(REPORTS))
    args = parser.parse_args()
    payload = reconstruct(Path(args.reports))
    paths = write_outputs(payload, Path(args.out))
    summary = {k: payload[k] for k in payload if k not in {"per_case_evaluations", "three_candidate_rows"}}
    print(json.dumps({"summary": summary, "outputs": paths}, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
