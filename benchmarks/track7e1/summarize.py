"""Aggregate saved synthetic runs without invoking an optimizer."""

import argparse
import json
from collections import defaultdict
from pathlib import Path
from random import Random
from statistics import mean, median

from benchmarks.track7e.harness import _write
from benchmarks.track7e1.benchmark import ABLATIONS, ARMS
from benchmarks.track7e1.problems import BUDGETS


def summarize(state):
    grouped = defaultdict(list)
    paired = defaultdict(dict)
    for name, instance in state["instances"].items():
        exact, baseline = instance["minimum_time_s"], instance["baseline_time_s"]
        for row in instance["runs"]:
            selected = row["selected_time_s"]
            regret = None if exact is None or selected is None else (selected - exact) / exact
            if regret != row["normalized_regret"] or regret is not None and regret < -1e-9:
                raise ValueError(f"Invalid regret for {name}: {row['arm']}")
            retained = None if exact is None or baseline <= exact else max(0.0, baseline - selected) / (baseline - exact) if selected is not None else 0.0
            group = row["arm"], row["budget"]
            if name in paired[group]:
                raise ValueError(f"Duplicate run: {name}: {group}")
            paired[group][name] = row
            grouped[group].append((row, regret, retained))
    metrics = {}
    for (arm, budget), rows in sorted(grouped.items()):
        regrets = sorted(r for _, r, _ in rows if r is not None)
        retained = [o for _, _, o in rows if o is not None]
        evaluations = sum(row["evaluations"] for row, _, _ in rows)
        metrics[arm, budget] = {
            "arm": arm, "budget": budget, "instances": len(rows), "regret_observations": len(regrets),
            "median_normalized_regret": median(regrets) if regrets else None,
            "mean_normalized_regret": mean(regrets) if regrets else None,
            "p90_normalized_regret": regrets[int(.9 * (len(regrets) - 1))] if regrets else None,
            "worst_normalized_regret": max(regrets, default=None),
            "mean_opportunity_retention": mean(retained) if retained else None,
            "eligible_candidate_rate": sum(row["eligible_evaluations"] for row, _, _ in rows) / max(1, evaluations),
            "incorrect_acceptances": sum(row["incorrect_acceptance"] for row, _, _ in rows),
            "average_evaluations": evaluations / len(rows),
            "average_simulated_cost_s": mean(row["simulated_cost_s"] for row, _, _ in rows),
            "average_execution_wall_s": mean(row["wall_seconds"] for row, _, _ in rows),
        }
    expected = {(arm, budget) for arm in ARMS for budget in BUDGETS} | {(arm, 8) for arm in ABLATIONS}
    missing = sorted((arm, budget, len(state["instances"]) - len(paired[arm, budget]))
                     for arm, budget in expected if len(paired[arm, budget]) != len(state["instances"]))
    rng = Random(701)
    ablations = []
    for arm in ABLATIONS:
        variant = paired[arm, 8]
        control = paired["hybrid_7e", 8]
        both = sorted(variant.keys() & control.keys())
        deltas = [variant[k]["normalized_regret"] - control[k]["normalized_regret"] for k in both
                  if variant[k]["normalized_regret"] is not None and control[k]["normalized_regret"] is not None]
        estimates = sorted(mean(rng.choices(deltas, k=len(deltas))) for _ in range(1000)) if deltas else []
        ablations.append({
            **metrics[arm, 8], "paired_regret_observations": len(deltas),
            "mean_paired_regret_difference": mean(deltas) if deltas else None,
            "bootstrap_percentile_95": [estimates[25], estimates[974]] if estimates else None,
            "changed_evaluation_trace_count": sum(variant[k]["trace"] != control[k]["trace"] for k in both),
        })
    return metrics, ablations, missing


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("--reports", type=Path, default=Path("reports"))
    args = parser.parse_args()
    state = json.loads(args.checkpoint.read_text(encoding="utf-8"))
    metrics, ablations, missing = summarize(state)
    root = args.reports
    identity = {"evidence_class": "synthetic_not_slicer", "benchmark_identity": state["identity"]}
    n = len(state["instances"])
    rows = sum(len(i["runs"]) for i in state["instances"].values())
    _write(root / "track7e1_algorithm_comparison.json", {
        **identity, "comparisons": [m for (a, _), m in metrics.items() if a in ARMS],
        "unavailable": ["frozen_7d3_hybrid", "unmodified_7e_reference", "surrogate_challenger"],
    })
    _write(root / "track7e1_ablation.json", {
        **identity, "control": metrics["hybrid_7e", 8], "variants": ablations,
        "not_measured": ["geometry_conditioned_ranking", "history", "candidate_diversity", "opportunity_filter", "quantity_economics"],
    })
    _write(root / "track7e1_synthetic_results.json", {
        **identity, "instances": n, "evaluations_budgeted_runs": rows, "budgets": BUDGETS,
        "families": sorted({k.rsplit(":", 1)[0] for k in state["instances"]}),
        "references": {key: {k: v for k, v in row.items() if k != "runs"} for key, row in state["instances"].items()},
        "failures": state["failures"],
    })
    _write(root / "track7e1_performance.json", {
        **identity, "wall_seconds": state["elapsed_seconds"], "instances_per_second": n / state["elapsed_seconds"],
        "runs_per_second": rows / state["elapsed_seconds"], "full_target_instances": 3000,
        "linear_full_target_seconds": 3000 * state["elapsed_seconds"] / n,
        "limitation": "Checkpoint rewrites the complete accumulated state per instance; linear projection excludes growth in write cost.",
    })
    _write(root / "track7e1_audit_reconciliation.json", {
        **identity, "regret_recomputed": True, "duplicate_group_rows": 0,
        "missing_comparison_groups": missing, "optimizer_failures": len(state["failures"]),
        "production_reconciliation": "NOT_MEASURED_WITH_REAL_SLICER",
    })
    print(f"{n} instances, {rows} runs, {len(missing)} incomplete comparison groups, {len(state['failures'])} failures")
    return int(bool(missing or state["failures"]))


if __name__ == "__main__":
    raise SystemExit(main())
