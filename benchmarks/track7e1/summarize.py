"""Aggregate saved synthetic runs without invoking an optimizer."""

import argparse
import json
from collections import defaultdict
from pathlib import Path
from random import Random
from statistics import mean, median

from benchmarks.track7e.harness import _write
from benchmarks.track7e.independent_audit import reconcile_fresh_production
from benchmarks.track7e1.audit import audit_synthetic
from benchmarks.track7e1.benchmark import ABLATIONS, ARMS, read_checkpoint
from benchmarks.track7e1.problems import BUDGETS
from benchmarks.track7e1.semantics import semantic_acceptance


def clustered_interval(observations):
    blocks = defaultdict(list)
    for seed, value in observations:
        if value is not None:
            blocks[seed].append(value)
    if not blocks:
        return None
    if len(blocks) < 2:
        return None
    totals = [(sum(values), len(values)) for _, values in sorted(blocks.items())]
    rng = Random(701)
    estimates = []
    for _ in range(1000):
        sample = rng.choices(totals, k=len(totals))
        estimates.append(sum(s for s, _ in sample) / sum(n for _, n in sample))
    estimates.sort()
    return [estimates[25], estimates[974]]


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
            "held_out_seed_cluster_bootstrap_95": clustered_interval((row["seed"], regret) for row, regret, _ in rows),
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
    ablations = []
    for arm in ABLATIONS:
        variant = paired[arm, 8]
        control = paired["hybrid_7e", 8]
        both = sorted(variant.keys() & control.keys())
        deltas = [(variant[k]["seed"], variant[k]["normalized_regret"] - control[k]["normalized_regret"]) for k in both
                  if variant[k]["normalized_regret"] is not None and control[k]["normalized_regret"] is not None]
        ablations.append({
            **metrics[arm, 8], "paired_regret_observations": len(deltas),
            "mean_paired_regret_difference": mean(delta for _, delta in deltas) if deltas else None,
            "bootstrap_percentile_95": clustered_interval(deltas),
            "changed_evaluation_trace_count": sum(variant[k]["trace"] != control[k]["trace"] for k in both),
        })
    return metrics, ablations, missing


def summarize_frozen(path):
    payload = json.loads(path.read_text(encoding="utf-8"))
    report = {"revision": payload["revision"], "runs": len(payload["rows"]), "budgets": []}
    for budget in BUDGETS:
        rows = [row for row in payload["rows"] if row[2] == budget]
        eligible = [row[4] for row in rows if row[4] is not None]
        within = [row[4] for row in rows if row[3] <= budget and row[4] is not None]
        report["budgets"].append({
            "budget": budget, "runs": len(rows), "exceeded_requested_budget": sum(row[3] > budget for row in rows),
            "eligible_regret": len(eligible), "native_mean_regret": mean(eligible) if eligible else None,
            "within_budget_observed_mean_regret": mean(within) if within else None,
            "native_regret_bootstrap_95": clustered_interval((row[1], row[4]) for row in rows),
        })
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("--reports", type=Path, default=Path("reports"))
    parser.add_argument("--frozen", type=Path)
    args = parser.parse_args()
    state = read_checkpoint(args.checkpoint)
    metrics, ablations, missing = summarize(state)
    semantics = semantic_acceptance(state["seeds"], state)
    accepted_instances = {key: row for key, row in state["instances"].items()
                          if semantics["families"][key.rsplit(":", 1)[0]]["status"] == "PASS"}
    accepted_metrics, _, _ = summarize({**state, "instances": accepted_instances})
    root = args.reports
    identity = {"evidence_class": "synthetic_not_slicer", "benchmark_identity": state["identity"]}
    n = len(state["instances"])
    rows = sum(len(i["runs"]) for i in state["instances"].values())
    comparisons = {
        **identity, "comparisons": [m for (a, _), m in metrics.items() if a in ARMS],
        "verified_distinct_cohort": {
            "instances": len(accepted_instances),
            "excluded_families": [family for family, row in semantics["families"].items() if row["status"] != "PASS"],
            "comparisons": [m for (a, _), m in accepted_metrics.items() if a in ARMS],
        },
        "unavailable": ["unmodified_7e_reference", "surrogate_challenger"],
    }
    if args.frozen:
        comparisons["frozen_7d3_hybrid_native_budget_policy"] = summarize_frozen(args.frozen)
    else:
        comparisons["unavailable"].append("frozen_7d3_hybrid")
    _write(root / "track7e1_algorithm_comparison.json", comparisons)
    _write(root / "track7e1_ablation.json", {
        **identity, "control": metrics["hybrid_7e", 8], "variants": ablations,
        "notes": {
            "history": "History is enabled only in the two synthetic transfer scenarios, never by production default.",
            "opportunity_filter": "Disables APMS Level 1/2 filtering; it does not disable Hybrid routing.",
            "geometry": "Omits geometry-conditioned ranking features only; all verification inputs are retained.",
            "quantity": "Routes as one unit without changing the candidate or outcome domain.",
        },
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
        "checkpoint": "Atomic per-instance shards; completed shards are not rewritten on resume.",
    })
    audit = audit_synthetic(args.checkpoint)
    _write(root / "track7e1_semantic_acceptance.json", {**identity, **semantics})
    _write(root / "track7e1_audit_reconciliation.json", {
        **identity, "synthetic_trace_audit": audit,
        "missing_comparison_groups": missing, "optimizer_failures": len(state["failures"]),
        "production_reconciliation": reconcile_fresh_production(),
    })
    print(f"{n} instances, {rows} runs, {len(missing)} incomplete comparison groups, {len(state['failures'])} failures")
    print(f"Independent synthetic audit: {audit['status']}; {semantics['verified_distinct_family_count']} distinct family witnesses passed")
    return int(bool(missing or state["failures"] or audit["errors"]))


if __name__ == "__main__":
    raise SystemExit(main())
