"""Controlled trial- and expense-budget comparisons on canonical finite universes."""

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from threading import Event
from time import perf_counter

import numpy as np

from benchmarks.track7e.harness import _write
from benchmarks.track7e2.replay import PROTOCOL
from benchmarks.track7e1.benchmark import evaluate_arm
from benchmarks.track7e1.problems import FAMILIES
from benchmarks.track7e2.problems import Problem, cache_compatibility_witness, quality_floor_witness
from studio.optimizer.constraints import pre_slice_constraints, summarize_constraints
from studio.optimizer.contract import effort_budget, fingerprint
from studio.optimizer.diversity import Acquisition, MixedDistance, Parameter, relevance
from studio.optimizer.router import run_adaptive_hybrid
from studio.optimizer.search import run_apms
from studio.optimizer.space import propose_candidates

FIELDS = ("layer_height_mm", "infill_pattern", "infill_density_pct", "wall_loops", "wall_generator",
          "ironing_type", "brim_type", "support_strategy", "rotation_deg", "layout_mode")
ORDERED = {"layer_height_mm", "infill_density_pct", "wall_loops"}
PROJECTIONS = ((0, 1), (0, 2), (0, 3), (0, 4), (1, 2), (3, 2), (8, 7), (8, 6), (0, 1, 2))
INTERACTIONS = {tuple(sorted(pair)) for pair in PROJECTIONS}
ARMS = ("random", "coordinate", "cost_threshold", "maximin", "mixed", "geometry", "projection", "cost",
        "local", "adaptive", "apms_fixed_pool", "hybrid_fixed_pool")
ABLATIONS = {
    "no_numeric": {"numeric": False},
    "no_categorical": {"categorical": False},
    "no_conditional": {"conditional": False},
    "no_geometry": {"geometry": False},
    "no_projection": {"projection": False},
    "no_local": {"local": False},
    "no_cost": {"cost": False},
    "no_stopping": {"stopping": False},
    "no_quantity": {"quantity": False},
}


def expanded_keys(keys, baseline):
    by_signature = {}
    for key in keys:
        changed = tuple(i for i, value in enumerate(key) if value != baseline[i])
        if len(changed) == 1 or changed in INTERACTIONS:
            by_signature.setdefault(changed, []).append(key)
    return [key for level in range(1, max(map(len, by_signature), default=0) + 1)
            for group in by_signature.values() if len(group) >= level for key in group[level - 1:level]][:64]


class Oracle:
    def __init__(self, outcomes, limit, cancel, expense=None):
        self.outcomes = outcomes
        self.limit = limit
        self.expense = expense
        self.cancel = cancel
        self.trace = []
        self.spent = 0.
        self.blocked = False

    def __call__(self, key):
        if self.cancel.is_set() or self.blocked or len(self.trace) >= self.limit:
            return None
        metrics = self.outcomes[key]
        if self.expense is not None and self.spent + metrics[2] > self.expense + 1e-9:
            self.blocked = True
            return None
        if any(old == key for old, _ in self.trace):
            raise ValueError("Duplicate evaluation")
        self.trace.append((key, metrics))
        self.spent += metrics[2]
        return metrics


def schedule(problem, keys, possible, trial_budget, expense_budget, arm, *, variant=None, distance_cache=None):
    keys = tuple(keys)
    cancel = Event()
    oracle = Oracle(possible, trial_budget, cancel, expense=expense_budget)
    if arm in {"apms_fixed_pool", "hybrid_fixed_pool"}:
        universe = frozenset(keys)
        escaped = []

        def evaluate(cfg):
            key = problem.key(cfg)
            if key not in universe:
                escaped.append(key)
                raise RuntimeError("Outside the immutable candidate universe")
            outcome = oracle(key)
            if outcome is None:
                cancel.set()
                return {"verified": False}
            t, m, cost, feasible, verified = outcome
            if problem.family == "cancel":
                cancel.set()
            return {"verified": feasible and verified, "eval_seconds": cost,
                    "stats": {"prediction_seconds": t, "filament_grams": m, "plate_count": 1},
                    "applied_settings": {"ok": True, "missing": [], "mismatches": []} if verified else None,
                    "toolpath_inspection": {"support_extrusion_segments": int(cfg["supports"]),
                                            "ironing_extrusion_segments": int(key[5] != "no ironing")}}

        proposals = [{**problem.domain_configs[key], "family": "baseline" if index == 0 else "controlled"}
                     for index, key in enumerate(keys)]
        common = {"objective": "fastest", "brief": problem.brief, "features": problem.features,
                  "cancel_event": cancel, "ablate": {"fixed_candidate_universe": True}}
        if arm == "hybrid_fixed_pool":
            result = run_adaptive_hybrid(proposals, evaluate, **common, max_trials=trial_budget,
                                         enable_history=False, persist_history=False)
        else:
            result = run_apms(proposals, evaluate, **common, budget=effort_budget("standard", max_trials=trial_budget))
        if escaped:
            raise ValueError(f"Fixed-pool scheduler escaped: {escaped}")
        selected = result.get("selected")
        pick = problem.key(result["registry"][selected["fingerprint"]]) if selected else None
        return oracle, pick, result["stopping_reason"]
    options = {"numeric": arm not in {"maximin", "random", "coordinate", "cost_threshold"},
               "geometry": arm in {"geometry", "cost", "adaptive"}, "cost": arm in {"cost", "adaptive"},
               "projection": arm in {"projection", "adaptive"}, "local": arm in {"coordinate", "local", "adaptive"},
               "quantity": True, "stopping": arm in {"adaptive", "cost_threshold"}, **(variant or {})}
    distance_id = tuple(options.get(k, True) for k in ("numeric", "geometry", "categorical", "conditional"))
    if distance_cache is None:
        distance_cache = {}
    if distance_id not in distance_cache:
        assignments = [dict(zip(FIELDS, key)) | {"supports": key[7] != "none"} for key in keys]
        full_domain = getattr(problem, "distance_domain", keys)
        parameters = [Parameter(name, "number" if name in ORDERED else "nominal", tuple(dict.fromkeys(k[i] for k in full_domain)),
                                active_when=("supports", (True,)) if name == "support_strategy" else None)
                      for i, name in enumerate(FIELDS)]
        weights = relevance(parameters, problem.features, problem.brief) if options["geometry"] else None
        distance_cache[distance_id] = MixedDistance(assignments, parameters, weights=weights, numeric=options["numeric"],
                                                    categorical=options.get("categorical", True),
                                                    conditional=options.get("conditional", True))
    projections = tuple(tuple(tuple(key[i] for i in fields) for key in keys) for fields in PROJECTIONS) if options["projection"] else ()
    acquisition = Acquisition(distance_cache[distance_id], projections)
    allowed = np.ones(len(keys), dtype=bool)
    best, incumbent, choice = None, None, 0
    costs = None
    stale = 0
    quantity = problem.brief.expected_production_quantity if options["quantity"] else 1
    stopping = "BUDGET_OR_POOL"
    for index in range(trial_budget):
        if choice is None:
            break
        outcome = oracle(keys[choice])
        if outcome is None:
            stopping = "EXPENSE_BUDGET"
            break
        if all(outcome[3:]) and (best is None or outcome[0] < best):
            incumbent, best, stale = choice, outcome[0], 0
        else:
            stale += 1
        acquisition.observe(choice)
        if not index and options["cost"]:
            changes = acquisition.distance.to(0)
            costs = max(outcome[2], .05) * (1 + .5 * changes)
        if problem.family == "cancel":
            stopping = "CANCELLED"
            break
        if options["stopping"] and ((arm == "cost_threshold" and outcome[2] > 8)
                or (stale >= 4 and quantity * max(0, oracle.trace[0][1][0] - (best or oracle.trace[0][1][0])) < 2 * oracle.spent)):
            stopping = "HEURISTIC_LOW_VALUE"
            break
        if index + 1 == trial_budget:
            break
        center = incumbent if options["local"] and (arm == "coordinate" or index % 3 == 2) else None
        choice = int(np.argmax(acquisition.available)) if arm in {"random", "cost_threshold"} and acquisition.available.any() else (
            acquisition.choose(allowed, estimated_cost=costs, center=center, projection=options["projection"]))
    return oracle, keys[incumbent] if incumbent is not None else None, stopping


def summarize_run(oracle, pick, stopping, pool, exact, baseline, seconds, targets):
    eligible = [value[0] for _, value in oracle.trace if all(value[3:])]
    evaluated = min(eligible, default=None)
    selected = next((value[0] for key, value in oracle.trace if key == pick and all(value[3:])), None)
    return {
        "selected": pick, "selected_seconds": selected,
        "invalid_selection": pick is not None and selected is None,
        "regret": (selected - exact) / exact if selected is not None and exact is not None else None,
        "generated": pool, "evaluated": evaluated, "reference": exact, "baseline": baseline,
        "evaluations": len(oracle.trace), "expense": oracle.spent, "overhead": seconds, "stopping": stopping,
        "retention": min(1., max(0., (baseline - selected) / (baseline - exact))) if selected is not None and exact is not None and baseline - exact >= 5 else
                     (0. if exact is not None and baseline - exact >= 5 else None),
        "interaction_selected": tuple(pick[:len(targets)]) == targets if pick and targets else None,
        "trace": [[fingerprint(key)[:16], *outcome] for key, outcome in oracle.trace],
    }


def instance(job):
    (family, seed, output, suites) = job
    problem = Problem(family, seed)
    stamp = perf_counter()
    proposed = propose_candidates(problem.base, problem.brief, problem.features)
    configs = {problem.key(c): c for c in problem.domain()}
    baseline_key = problem.key(problem.baseline)
    for config in proposed["proposals"]:
        configs[problem.key(config)] = config
    problem.domain_configs = configs
    domain = {key: problem.score(cfg) for key, cfg in configs.items()}
    allowed = [key for key, cfg in configs.items() if key == baseline_key or summarize_constraints(
        pre_slice_constraints(cfg, problem.brief, geometry=problem.features))["passed"]]
    problem.distance_domain = tuple(allowed)
    production = [problem.key(c) for c in proposed["proposals"] if problem.key(c) in allowed]
    expanded = list(dict.fromkeys(production + expanded_keys(allowed, baseline_key)))
    shuffled = [k for k in allowed if k != baseline_key]
    Random(seed).shuffle(shuffled)
    pools = {"shared": [baseline_key, *shuffled], "production": production, "expanded": expanded}
    exact = min((domain[k][0] for k in allowed if all(domain[k][3:])), default=None)
    baseline = domain[baseline_key][0]
    targets = problem.targets[:3 if family == "three_way" else 2] if family in {"weak_pair", "strong_pair", "dominated_pair", "three_way"} else ()
    rows = []
    for universe, budget, expense, arms in suites:
        pool = pools[universe]
        attainable = min((domain[k][0] for k in pool if all(domain[k][3:])), default=None)
        caches = {}
        for name in arms:
            variant = ABLATIONS.get(name)
            start = perf_counter()
            if name in {"track6c", "apms_automatic", "apms_standard", "hybrid_7e"}:
                native = evaluate_arm(problem, proposed["proposals"], domain, name, budget)
                metrics = {"regret": (native["selected_time_s"] - exact) / exact if native["selected_time_s"] is not None and exact else None,
                           "evaluations": native["evaluations"], "expense": native["simulated_cost_s"],
                           "overhead": native["wall_seconds"], "selected_seconds": native["selected_time_s"], "native": True}
            else:
                oracle, pick, stop = schedule(problem, pool, domain, budget, expense, "adaptive" if variant else name,
                                              variant=variant, distance_cache=caches)
                metrics = summarize_run(oracle, pick, stop, attainable, exact, baseline, perf_counter() - start, targets)
                if metrics["invalid_selection"] or (metrics["regret"] is not None and metrics["regret"] < -1e-9):
                    raise ValueError(f"Invalid selection {family}:{seed}/{universe}/{name}")
            rows.append({"universe": universe, "budget": budget, "expense_budget": expense, "arm": name, **metrics})
    semantics = {}
    if family == "quality_floor":
        semantics = quality_floor_witness(problem)
    if family == "cache_incompatible":
        with TemporaryDirectory(prefix="t7cache") as temporary:
            semantics = cache_compatibility_witness(problem, Path(temporary))
    if semantics and not all(semantics.values()):
        raise ValueError(f"Semantic witness failed: {family}:{seed}: {semantics}")
    row = {"family": family, "seed": seed, "tier": problem.tier, "pool_sizes": {k: len(v) for k, v in pools.items()},
           "semantic_witness": semantics,
           "wall_seconds": perf_counter() - stamp, "rows": rows}
    _write(output, row)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--split", choices=("development", "validation", "final"), required=True)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--workers", type=int, choices=range(1, 7), default=1)
    args = parser.parse_args()
    protocol = json.loads(PROTOCOL.read_text(encoding="utf-8"))
    first, last = protocol["split_seeds"][args.split]
    seeds = list(range(first, last + 1))[:args.limit]
    suites = [(pool, budget, None, ARMS) for pool, budget in product(("shared", "production", "expanded"), protocol["trial_budgets"])]
    suites += [("shared", 32, cap, ("random", "maximin", "geometry", "cost", "adaptive")) for cap in protocol["expense_budgets_seconds"]]
    suites += [("shared", 8, None, tuple(ABLATIONS))]
    suites += [("production", budget, None, ("track6c", "apms_automatic", "apms_standard", "hybrid_7e")) for budget in protocol["trial_budgets"]]
    sources = [Path(__file__), Path(__file__).with_name("problems.py"), PROTOCOL,
               Path("studio/slicer.py"), Path("studio/assessment.py"),
               *sorted(Path("studio/optimizer").glob("*.py")), *sorted(Path("benchmarks/track7e1").glob("*.py"))]
    context = {"split": args.split, "seeds": seeds, "suites": suites, "families": FAMILIES,
               "sources": {p.resolve().relative_to(Path.cwd()).as_posix(): fingerprint(p.read_text(encoding="utf-8")) for p in sources}}
    identity = fingerprint(context)
    root = args.output
    manifest = root / "manifest.json"
    if manifest.is_file() and json.loads(manifest.read_text(encoding="utf-8"))["identity"] != identity:
        raise SystemExit("Incompatible experiment checkpoint")
    _write(manifest, {"identity": identity, **context})
    jobs = [(f, s, root / f"{f}-{s}.json", suites) for f, s in product(FAMILIES, seeds) if not (root / f"{f}-{s}.json").is_file()]
    started = perf_counter()
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        for _ in pool.map(instance, jobs):
            pass
    print(json.dumps({"split": args.split, "instances": len(FAMILIES) * len(seeds), "new": len(jobs),
                      "runs": len(FAMILIES) * len(seeds) * sum(len(arms) for *_, arms in suites),
                      "session_seconds": perf_counter() - started}))


if __name__ == "__main__":
    main()
