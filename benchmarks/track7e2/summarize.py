"""Summarize completed candidate-space checkpoints without running optimizers."""

import argparse
import json
from collections import defaultdict
from itertools import product
from pathlib import Path
from statistics import mean, median

from benchmarks.track7e.harness import _write
from benchmarks.track7e1.problems import FAMILIES
from benchmarks.track7e1.summarize import clustered_interval
from benchmarks.track7e2.population import audit_checkpoint
from benchmarks.track7e2.replay import PROTOCOL


def average(values):
    values = [value for value in values if value is not None]
    return mean(values) if values else None


def delta(row, a, b):
    left, right = row.get(a), row.get(b)
    return left - right if left is not None and right is not None else None


def metrics(rows):
    regrets = sorted(row["regret"] for row in rows if row["regret"] is not None)
    retention = [row["retention"] for row in rows if row.get("retention") is not None]
    return {
        "runs": len(rows),
        "eligible_selections": len(regrets),
        "eligible_selection_rate": len(regrets) / len(rows),
        "incorrect_acceptances": sum(bool(row.get("invalid_selection")) for row in rows) if not rows[0].get("native") else None,
        "mean_regret": average(regrets),
        "median_regret": median(regrets) if regrets else None,
        "p90_regret": regrets[int(.9 * (len(regrets) - 1))] if regrets else None,
        "worst_regret": max(regrets, default=None),
        "regret_95_interval": clustered_interval((row["seed"], row["regret"]) for row in rows),
        "opportunities": len(retention),
        "mean_opportunity_retention": average(retention),
        "opportunity_retention_count_fraction": average(v >= .9 for v in retention),
        "mean_evaluations": mean(row["evaluations"] for row in rows),
        "mean_expense_s": mean(row["expense"] for row in rows),
        "mean_algorithm_wall_s": mean(row["overhead"] for row in rows),
        "mean_generation_regret_s": average(delta(row, "generated", "reference") for row in rows),
        "mean_scheduling_regret_s": average(delta(row, "evaluated", "generated") for row in rows),
        "mean_selection_regret_s": average(delta(row, "selected_seconds", "evaluated") for row in rows),
        "mean_net_elapsed_benefit_s": average(row.get("net_elapsed_benefit_s") for row in rows),
        "mean_candidate_coverage": average(row.get("candidate_coverage") for row in rows),
        "interaction_generation_rate": average(row.get("interaction_generated") for row in rows),
        "interaction_evaluation_rate": average(row.get("interaction_evaluated") for row in rows),
        "interaction_discovery_rate": average(row.get("interaction_discovered") for row in rows),
        "mean_unsuccessful_interaction_cost_s": average(row.get("unsuccessful_interaction_cost_s") for row in rows),
        "interaction_selections": sum(bool(row.get("interaction_selected")) for row in rows) if not rows[0].get("native") else None,
    }


def paired(challenger, control):
    values = [(identity[1], delta({"test": row["regret"], "control": control[identity]["regret"]}, "test", "control"))
              for identity, row in challenger.items() if identity in control]
    differences = [value for _, value in values if value is not None]
    return {
        "pairs": len(differences),
        "mean_regret_difference": average(differences),
        "exploratory_paired_95_interval": clustered_interval(values),
        "improvement_frequency": average(value < -1e-9 for value in differences),
        "worst_regression": max(differences, default=None),
    }


def summarize(root, *, allow_incomplete=False):
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    population = tuple(product(manifest["families"], manifest["seeds"]))
    expected_groups = {(pool, budget, expense, arm) for pool, budget, expense, arms in manifest["suites"] for arm in arms}
    grouped = defaultdict(dict)
    incomplete = []
    elapsed = []
    for identity in population:
        family, seed = identity
        path = root / f"{family}-{seed}.json"
        if not path.is_file():
            incomplete.append(identity)
            continue
        shard = json.loads(path.read_text(encoding="utf-8"))
        if (shard["family"], shard["seed"]) != identity:
            raise ValueError(f"Wrong shard identity: {path}")
        elapsed.append(shard["wall_seconds"])
        groups = set()
        for row in shard["rows"]:
            group = (row["universe"], row["budget"], row["expense_budget"], row["arm"])
            if group in groups or group not in expected_groups:
                raise ValueError(f"Unexpected or duplicate run: {path}: {group}")
            groups.add(group)
            if row["evaluations"] > row["budget"] or (row["expense_budget"] is not None and row["expense"] > row["expense_budget"] + 1e-9):
                raise ValueError(f"Budget violation: {path}: {group}")
            grouped[group][identity] = {**row, "seed": seed, "tier": shard["tier"]}
        if groups != expected_groups:
            raise ValueError(f"Missing runs in {path}: {expected_groups - groups}")
    protocol = json.loads(PROTOCOL.read_text(encoding="utf-8"))
    audit = audit_checkpoint(root, protocol, list(FAMILIES))
    if incomplete and not allow_incomplete:
        raise ValueError(f"Missing {len(incomplete)} population members")
    if not incomplete and audit["qualification"] != "QUALIFICATION_PASSED" and not allow_incomplete:
        raise ValueError(f"Population is not a complete qualification: {audit['problems'] or audit['account']['designation']}")
    if not grouped:
        raise ValueError("No completed runs")
    comparisons = []
    for (pool, budget, expense, arm), rows in grouped.items():
        result = metrics(list(rows.values()))
        comparisons.append({
            "universe": pool, "trial_budget": budget, "expense_budget_s": expense, "arm": arm,
            "native": bool(next(iter(rows.values())).get("native")),
            **result,
            "paired_vs_maximin": paired(rows, grouped.get((pool, budget, expense, "maximin"), {})),
            "paired_vs_adaptive": paired(rows, grouped.get((pool, budget, expense, "adaptive"), {})),
            "paired_vs_hybrid": paired(rows, grouped.get((pool, budget, expense, "hybrid_fixed_pool"), {})),
        })
    return {
        "evidence": "SYNTHETIC", "checkpoint": manifest["identity"], "split": manifest["split"],
        "expected_instances": len(population), "completed_instances": len(elapsed),
        "qualification": audit["qualification"], "population_audit": audit,
        "completed_design_cells": sum(len(rows) for rows in grouped.values()),
        "summed_instance_wall_s": sum(elapsed), "missing_instances": incomplete, "comparisons": comparisons,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--allow-incomplete", action="store_true")
    args = parser.parse_args()
    result = summarize(args.checkpoint, allow_incomplete=args.allow_incomplete)
    _write(args.report, result)
    print(f'{result["completed_instances"]}/{result["expected_instances"]} instances, '
          f'{result["completed_design_cells"]} design cells, {len(result["comparisons"])} comparisons')


if __name__ == "__main__":
    main()
