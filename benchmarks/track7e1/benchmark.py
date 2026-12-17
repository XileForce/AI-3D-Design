"""Run production searches against finite, simulated manufacturing outcomes."""

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path
from random import Random
from threading import Event
from time import perf_counter
from unittest.mock import patch

from benchmarks.track7e.harness import _write
from benchmarks.track7e1.problems import BUDGETS, FAMILIES, FINAL_SEEDS, Problem
from studio import slicer
from studio.optimizer.baseline import track6c_prepare
from studio.optimizer.compiler import compile_configuration
from studio.optimizer.contract import effort_budget, fingerprint
from studio.optimizer.history import sanitize_history_record
from studio.optimizer.router import run_adaptive_hybrid
from studio.optimizer.search import run_apms
from studio.optimizer.space import propose_candidates

ARMS = ("track6c", "hybrid_7e", "apms_automatic", "apms_standard", "random", "coordinate", "maximin", "pairwise", "cost_threshold")
ABLATIONS = {
    "no_interaction_reserve": {"disable_interaction_reserve": True},
    "no_cost_ranking": {"disable_cost_ranking": True},
    "no_adaptive_stopping": {"disable_adaptive_stopping": True},
    "no_neighborhood": {"disable_neighborhood": True},
    "no_geometry_ranking": {"disable_geometry_ranking": True},
    "no_diversity_ranking": {"disable_diversity_ranking": True},
    "no_opportunity_filter": {"disable_cost_screening": True},
    "no_quantity_economics": {"single_unit": True},
    "no_history": {"disable_history": True},
}


def historical_records(problem):
    if problem.family not in {"warm_start", "misleading_history"}:
        return []
    winner = compile_configuration(problem.base, {"layer_height_mm": .24, "infill_pattern": "cubic"})
    return [
        sanitize_history_record(
            fixture_id=f"previous-{i}", geometry_sha256=f"historical-fixture-{i}",
            geometry_features={**problem.features["inferred"], "extents_mm": [80 + i, 40, problem.features["inferred"]["extents_mm"][2]]},
            material=problem.base["material"], nozzle_mm=.4, objective="fastest",
            provenance="development_experiment", verified=True, selected=True,
            config_fingerprint=winner["configuration_fingerprint"], effective_config=winner,
            baseline_config=problem.baseline, improvement_vs_baseline_s=100, timestamp=i,
            optimization_runtime_s=.7,
        )
        for i in (1, 2, 3)
    ]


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
    ablate = dict(ablate or {})
    brief = replace(problem.brief, expected_production_quantity=1) if ablate.pop("single_unit", False) else problem.brief
    common = {"brief": brief, "features": problem.features, "objective": "fastest", "cancel_event": cancelled}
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
            history = historical_records(problem)
            result = run_adaptive_hybrid(proposals, checked, **common, max_trials=budget, max_seconds=900,
                                         enable_history=bool(history), history_records=history,
                                         history_provenance="development_experiment", persist_history=False, ablate=ablate)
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
        distances = dict.fromkeys(remaining, float("inf")) if arm == "maximin" else None
        for index in range(budget):
            report = checked(by_key[key])
            if report["verified"] and (selection is None or domain[key][0] < domain[selection][0]):
                selection = key
            if cancelled.is_set() or not remaining or index + 1 == budget:
                break
            if arm == "coordinate":
                key = min(remaining, key=lambda candidate: distance(candidate, selection or baseline_key))
            elif arm == "maximin":
                for candidate in remaining:
                    distances[candidate] = min(distances[candidate], distance(candidate, key))
                key = max(remaining, key=distances.__getitem__)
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


def _instance(task):
    family, seed, destination = task
    problem = Problem(family, seed)
    stamp = perf_counter()
    problem.domain_configs = {problem.key(cfg): cfg for cfg in problem.domain()}
    domain = {key: problem.score(cfg) for key, cfg in problem.domain_configs.items()}
    exact = min((metrics[0] for metrics in domain.values() if all(metrics[3:])), default=None)
    minimum_grams = min((metrics[1] for metrics in domain.values() if all(metrics[3:])), default=None)
    baseline = domain[problem.key(problem.baseline)][0]
    proposals = propose_candidates(problem.base, problem.brief, problem.features)["proposals"]
    rows, failures = [], {}
    variants = [(arm, budget, arm, None) for arm in ARMS for budget in BUDGETS]
    variants.extend((name, 8, "hybrid_7e", variant) for name, variant in ABLATIONS.items())
    for variant, budget, arm, ablate in variants:
        key = f"{family}:{seed}:{variant}:{budget}"
        try:
            row = evaluate_arm(problem, proposals, domain, arm, budget, ablate=ablate)
        except ValueError as exc:
            failures[key] = str(exc)
            continue
        row["arm"] = variant
        selected = row["selected_time_s"]
        row["normalized_regret"] = (selected - exact) / exact if selected is not None and exact is not None else None
        if row["normalized_regret"] is not None and row["normalized_regret"] < -1e-9:
            raise ValueError(f"Invalid exact regret: {key}: {row['normalized_regret']}")
        rows.append(row)
    shard = {"tier": problem.tier, "reference_domain_size": len(domain), "minimum_time_s": exact,
             "minimum_material_g": minimum_grams, "baseline_time_s": baseline,
             "elapsed_seconds": perf_counter() - stamp, "runs": rows, "failures": failures}
    _write(destination, shard)
    return shard["elapsed_seconds"]


def read_checkpoint(output):
    if output.is_file():
        return json.loads(output.read_text(encoding="utf-8"))
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    state = {**manifest, "instances": {}, "failures": {}}
    for seed in manifest["seeds"]:
        for family in manifest["families"]:
            shard = output / f"{family}-{seed}.json"
            if shard.is_file():
                row = json.loads(shard.read_text(encoding="utf-8"))
                state["failures"].update(row.pop("failures"))
                state["instances"][f"{family}:{seed}"] = row
    return state


def run(output, seeds, *, workers=1):
    import studio.optimizer.router as router

    settings = {
        "seeds": seeds, "families": FAMILIES, "arms": ARMS, "budgets": BUDGETS, "ablations": ABLATIONS,
        "source": {path.name: fingerprint(path.read_text(encoding="utf-8"))
                   for path in (Path(__file__), Path(__file__).with_name("problems.py"),
                                *sorted(Path(router.__file__).parent.glob("*.py")))},
    }
    identity = fingerprint(settings)
    manifest_path = output / "manifest.json"
    manifest = {**settings, "identity": identity, "elapsed_seconds": 0, "schema": 2}
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest["identity"] != identity:
            raise ValueError("Incompatible benchmark checkpoint")
    else:
        _write(manifest_path, manifest)
    started = perf_counter()
    pending = [(family, seed, path) for seed in seeds for family in FAMILIES
               if not (path := output / f"{family}-{seed}.json").is_file()]
    if pending:
        try:
            if workers == 1:
                for task in pending:
                    _instance(task)
            else:
                with ProcessPoolExecutor(max_workers=workers) as pool:
                    for _ in pool.map(_instance, pending):
                        pass
        finally:
            manifest["elapsed_seconds"] += perf_counter() - started
            _write(manifest_path, manifest)
    return read_checkpoint(output)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--instances", type=int, default=1, choices=range(1, 101))
    parser.add_argument("--workers", type=int, default=1, choices=range(1, 33))
    args = parser.parse_args()
    result = run(args.output, list(FINAL_SEEDS[:args.instances]), workers=args.workers)
    print(json.dumps({"instances": len(result["instances"]), "failures": result["failures"],
                      "elapsed_seconds": result["elapsed_seconds"]}))
    return int(bool(result["failures"]))


if __name__ == "__main__":
    raise SystemExit(main())
