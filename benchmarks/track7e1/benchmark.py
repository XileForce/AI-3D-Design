"""Run production searches against finite, simulated manufacturing outcomes."""

import argparse
import json
from pathlib import Path
from random import Random
from threading import Event
from time import perf_counter
from unittest.mock import patch

from benchmarks.track7e.harness import _write
from benchmarks.track7e1.problems import BUDGETS, FAMILIES, FINAL_SEEDS, Problem
from studio.optimizer.baseline import track6c_prepare
from studio.optimizer.contract import effort_budget, fingerprint
from studio.optimizer.router import run_adaptive_hybrid
from studio.optimizer.search import run_apms
from studio.optimizer.space import propose_candidates
from studio import slicer

ARMS = ("track6c", "hybrid_7e", "apms_automatic", "apms_standard", "random", "coordinate", "maximin", "pairwise", "cost_threshold")
ABLATIONS = {
    "no_interaction_reserve": {"disable_interaction_reserve": True},
    "no_cost_ranking": {"disable_cost_ranking": True},
    "no_adaptive_stopping": {"disable_adaptive_stopping": True},
    "no_neighborhood": {"disable_neighborhood": True},
}


def evaluate_arm(problem, proposals, domain, arm, budget, *, ablate=None):
    start = perf_counter()
    calls = []
    cancelled = Event()
    selection = None
    baseline_key = problem.key(problem.baseline)

    def evaluate(cfg):
        key = problem.key(cfg)
        if key not in domain:
            raise ValueError(f"Out-of-domain evaluation: {key!r}")
        seconds, grams, cost, feasible, verified = domain[key]
        calls.append((key, seconds, grams, cost, feasible, verified))
        if problem.family == "cancel":
            cancelled.set()
        support = int(cfg["supports"])
        ironing = int(key[5] != "no ironing")
        return {
            "verified": verified and feasible,
            "stats": {"prediction_seconds": seconds, "filament_grams": grams, "plate_count": 1},
            "toolpath_inspection": {"support_extrusion_segments": support, "ironing_extrusion_segments": ironing},
            "applied_settings": {"ok": True, "mismatches": [], "missing": []} if verified else None,
            "eval_seconds": cost,
        }

    def checked(cfg):
        try:
            return evaluate(cfg)
        except ValueError as exc:
            domain_errors.append(str(exc))
            raise

    domain_errors = []
    common = {"brief": problem.brief, "features": problem.features, "objective": "fastest", "cancel_event": cancelled}
    if arm == "track6c":
        def simulated_slice(project, *, manufacturing_config, **kwargs):
            return checked(manufacturing_config)

        with patch.object(slicer, "slice_artifact", simulated_slice):
            picked, _ = track6c_prepare(None, problem.brief, [problem.baseline])
        if picked:
            selection = problem.key(picked[0])
        stopping = "BASELINE_POLICY"
    elif arm.startswith("apms_") or arm == "hybrid_7e":
        if arm == "hybrid_7e":
            result = run_adaptive_hybrid(proposals, checked, **common, max_trials=budget, max_seconds=900,
                                         enable_history=False, persist_history=False, ablate=ablate)
        else:
            limits = effort_budget(arm.removeprefix("apms_"), max_trials=budget)
            result = run_apms(proposals, checked, **common, budget=limits, ablate=ablate)
        selected = result["selected"]
        if selected:
            selection = problem.key(result["registry"][selected["fingerprint"]])
        stopping = result["stopping_reason"]
    else:
        remaining = [key for key in domain if key != baseline_key]
        Random(problem.seed).shuffle(remaining)
        key = baseline_key
        by_key = {problem.key(cfg): cfg for cfg in proposals}
        by_key.update(problem.domain_configs)
        distance = lambda a, b: sum(x != y for x, y in zip(a, b))
        for _ in range(budget):
            report = checked(by_key[key])
            if report["verified"] and (selection is None or domain[key][0] < domain[selection][0]):
                selection = key
            if cancelled.is_set() or not remaining:
                break
            if arm == "coordinate":
                key = min(remaining, key=lambda candidate: distance(candidate, selection or baseline_key))
            elif arm == "maximin":
                key = max(remaining, key=lambda candidate: min(distance(candidate, c[0]) for c in calls))
            elif arm == "pairwise":
                key = min(remaining, key=lambda candidate: abs(distance(candidate, baseline_key) - 2))
            elif arm == "cost_threshold" and domain[baseline_key][2] > 8:
                break
            else:
                key = remaining[0]
            remaining.remove(key)
        stopping = "cancelled" if cancelled.is_set() else "CHALLENGER_STOP"
    if domain_errors:
        raise ValueError(domain_errors)
    if len(calls) > budget:
        raise ValueError(f"{arm} exceeded budget {budget}: {len(calls)}")
    selected = domain.get(selection)
    return {
        "arm": arm, "budget": budget, "family": problem.family, "seed": problem.seed,
        "selected": selection, "selected_time_s": selected[0] if selected else None,
        "incorrect_acceptance": bool(selected and not all(selected[3:])),
        "evaluations": len(calls), "eligible_evaluations": sum(feasible and verified for *_, feasible, verified in calls),
        "simulated_cost_s": sum(c[3] for c in calls), "wall_seconds": perf_counter() - start,
        "trace": [fingerprint(c[0])[:16] for c in calls], "stopping_reason": stopping,
    }


def run(output, seeds):
    import studio.optimizer.router as router
    import studio.optimizer.search as search

    identity = fingerprint({
        "seeds": seeds, "families": FAMILIES, "arms": ARMS, "budgets": BUDGETS, "ablations": ABLATIONS,
        "source": [Path(path).read_text(encoding="utf-8") for path in (__file__, router.__file__, search.__file__,
                                                                      Path(__file__).with_name("problems.py"))],
    })
    state = {"identity": identity, "instances": {}, "failures": {}, "elapsed_seconds": 0}
    if output.exists():
        state = json.loads(output.read_text(encoding="utf-8"))
        if state["identity"] != identity:
            raise ValueError("Incompatible benchmark checkpoint")
    started = perf_counter()
    prior = state["elapsed_seconds"]
    for seed in seeds:
        for family in FAMILIES:
            name = f"{family}:{seed}"
            if name in state["instances"]:
                continue
            problem = Problem(family, seed)
            stamp = perf_counter()
            problem.domain_configs = {problem.key(cfg): cfg for cfg in problem.domain()}
            domain = {key: problem.score(cfg) for key, cfg in problem.domain_configs.items()}
            exact = min((metrics[0] for metrics in domain.values() if all(metrics[3:])), default=None)
            minimum_grams = min((metrics[1] for metrics in domain.values() if all(metrics[3:])), default=None)
            baseline = domain[problem.key(problem.baseline)][0]
            proposals = propose_candidates(problem.base, problem.brief, problem.features)["proposals"]
            rows = []
            variants = [(arm, budget, arm, None) for arm in ARMS for budget in BUDGETS]
            variants.extend((name, 8, "hybrid_7e", variant) for name, variant in ABLATIONS.items())
            for variant, budget, arm, ablate in variants:
                key = f"{name}:{variant}:{budget}"
                try:
                    row = evaluate_arm(problem, proposals, domain, arm, budget, ablate=ablate)
                except ValueError as exc:
                    state["failures"][key] = str(exc)
                    continue
                row["arm"] = variant
                selected = row["selected_time_s"]
                row["normalized_regret"] = (selected - exact) / exact if selected is not None and exact is not None else None
                if row["normalized_regret"] is not None and row["normalized_regret"] < -1e-9:
                    raise ValueError(f"Invalid exact regret: {key}: {row['normalized_regret']}")
                rows.append(row)
            state["instances"][name] = {
                "tier": problem.tier, "reference_domain_size": len(domain), "minimum_time_s": exact,
                "minimum_material_g": minimum_grams, "baseline_time_s": baseline,
                "elapsed_seconds": perf_counter() - stamp, "runs": rows,
            }
            state["elapsed_seconds"] = prior + perf_counter() - started
            _write(output, state)
    return state


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--instances", type=int, default=1, choices=range(1, 101))
    args = parser.parse_args()
    result = run(args.output, list(FINAL_SEEDS[:args.instances]))
    print(json.dumps({"instances": len(result["instances"]), "failures": result["failures"],
                      "elapsed_seconds": result["elapsed_seconds"]}))
    return int(bool(result["failures"]))


if __name__ == "__main__":
    raise SystemExit(main())
