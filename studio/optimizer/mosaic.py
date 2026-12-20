"""MOSAIC: Manufacturing Optimization through Sequential Adaptive Interaction and Coverage.

Experimental portfolio search. Experts propose candidates from shared observable
history. One shared evaluation is counted once. Hidden outcomes, family labels,
and oracle optima are never used.

Literature basis:
- Brochu, Hoffman, de Freitas, Portfolio Allocation for Bayesian Optimization
  (GP-Hedge): hedge among complementary acquisition policies rather than
  committing to one.
- Fialho-style adaptive operator selection: credit only observed improvements
  from the operator that actually proposed the evaluated candidate.
- Yoshikawa and Tanabe, algorithm portfolios in the fixed-budget setting:
  complementary optimizers matter more than a larger undifferentiated set.
- Dinu, Vermetten, Doerr: sequential portfolios can help even without parallel
  evaluation, which matches a single shared evaluation budget.

An eight-evaluation problem is too short for a conventional bandit to learn
from scratch, so MOSAIC uses observable cold-start structure plus conservative
within-problem credit.
"""
from __future__ import annotations

from typing import Any, Callable

import numpy as np

from studio.optimizer.challengers_8c import _encode_pool, _extra_trees_predict, _pairwise_coverage_order
from studio.optimizer.diversity import Acquisition, MixedDistance, Parameter, relevance
from studio.optimizer.provenance import hierarchical_stage_for_search

ORDERED = {"layer_height_mm", "infill_density_pct", "wall_loops"}
EXPERTS = (
    "geometry_weighted_maximin",
    "pairwise_coverage",
    "hierarchical_interaction",
    "cost_aware_exploration",
    "incumbent_refinement",
    "surrogate_acquisition",
)


def _parameters(pool: list[dict[str, Any]], keys: list[str]) -> tuple[list[dict[str, Any]], list[Parameter]]:
    assignments = []
    for row in pool:
        entry = dict(row)
        entry["supports"] = row.get("support_strategy") not in {None, "none"}
        assignments.append(entry)
    parameters = [
        Parameter(name, "number" if name in ORDERED else "nominal",
                  tuple(dict.fromkeys(row.get(name) for row in pool)),
                  active_when=("supports", (True,)) if name == "support_strategy" else None)
        for name in keys
    ]
    return assignments, parameters


def _rank_from_scores(scores: dict[int, float], remaining: list[int]) -> list[int]:
    return sorted(remaining, key=lambda i: (-float(scores.get(i, 0.0)), i))


def propose_pairwise(pool: list[dict[str, Any]], keys: list[str], used: set[int], remaining: list[int]) -> list[int]:
    covered: set[tuple[int, Any, int, Any]] = set()
    m = len(keys)
    for i in used:
        row = pool[i]
        for a in range(m):
            va = row.get(keys[a])
            for b in range(a + 1, m):
                covered.add((a, va, b, row.get(keys[b])))
    scores = {}
    for i in remaining:
        row = pool[i]
        gain = 0
        for a in range(m):
            va = row.get(keys[a])
            for b in range(a + 1, m):
                if (a, va, b, row.get(keys[b])) not in covered:
                    gain += 1
        scores[i] = float(gain)
    return _rank_from_scores(scores, remaining)


def propose_hierarchical(pool: list[dict[str, Any]], keys: list[str], used: set[int], remaining: list[int]) -> list[int]:
    covered: set[tuple[int, Any, int, Any]] = set()
    m = len(keys)
    stage_bonus = {
        "A_baseline": 2.0,
        "B_single_change": 1.25,
        "C_pairwise_interaction": 1.0,
        "D_higher_order": 0.9,
        "E_local_refinement": 1.15,
        "E_sequential_refinement": 1.15,
        "F_pareto_alternative": 1.1,
    }
    for i in used:
        row = pool[i]
        for a in range(m):
            va = row.get(keys[a])
            for b in range(a + 1, m):
                covered.add((a, va, b, row.get(keys[b])))
    scores = {}
    for i in remaining:
        row = pool[i]
        gain = 0
        for a in range(m):
            va = row.get(keys[a])
            for b in range(a + 1, m):
                if (a, va, b, row.get(keys[b])) not in covered:
                    gain += 1
        stage = hierarchical_stage_for_search(row)
        scores[i] = (gain + 0.5) * stage_bonus.get(str(stage or ""), 1.0)
    return _rank_from_scores(scores, remaining)


def propose_cost_aware(remaining: list[int], cost_fn: Callable[[int], float], pairwise_rank: list[int]) -> list[int]:
    rank_index = {idx: pos for pos, idx in enumerate(pairwise_rank)}
    return sorted(remaining, key=lambda i: (float(cost_fn(i)) * (1.0 + 0.05 * rank_index.get(i, len(remaining))), i))


def propose_maximin(acquisition: Acquisition, remaining: list[int], n: int, used: set[int], center: int | None) -> list[int]:
    """Rank remaining candidates by current maximin score. Linear in pool size."""
    allowed = np.ones(n, dtype=bool)
    for idx in used:
        allowed[idx] = False
    shadow = Acquisition(acquisition.distance)
    for idx in used:
        shadow.observe(idx)
    scores = {}
    nearest = shadow.nearest
    center_dist = shadow.distance.to(center) if center is not None else None
    for i in remaining:
        score = float(nearest[i])
        if center_dist is not None:
            score = 1.0 - float(center_dist[i]) + 0.15 * float(nearest[i])
        scores[i] = score
    return _rank_from_scores(scores, remaining)


def propose_refinement(pool: list[dict[str, Any]], keys: list[str], remaining: list[int], incumbent: int | None) -> list[int]:
    if incumbent is None:
        return list(remaining)
    base = pool[incumbent]
    def distance(i: int) -> tuple:
        row = pool[i]
        delta = sum(1 for key in keys if row.get(key) != base.get(key))
        return (delta, i)
    return sorted(remaining, key=distance)


def propose_surrogate(
    encoded: np.ndarray,
    evaluated: list[int],
    values: list[float],
    remaining: list[int],
    cost_fn: Callable[[int], float],
    rng: np.random.Generator,
) -> list[int]:
    if len(evaluated) < 3:
        return list(remaining)
    mu, sd = _extra_trees_predict(encoded[evaluated], np.array(values, dtype=np.float64), encoded[remaining], n_trees=16, rng=rng)
    feasible = [y for y in values if y < 1.0e6]
    best = min(feasible) if feasible else float(min(values))
    improvement = np.maximum(0.0, best - mu) + 0.30 * sd
    scores = {}
    for pos, idx in enumerate(remaining):
        scores[idx] = float(improvement[pos]) / max(0.05, float(cost_fn(idx)))
    return _rank_from_scores(scores, remaining)


def _borda(rankings: dict[str, list[int]], weights: dict[str, float], remaining: list[int]) -> list[tuple[int, float]]:
    scores = {i: 0.0 for i in remaining}
    for expert, ranking in rankings.items():
        weight = float(weights.get(expert, 1.0))
        for rank, idx in enumerate(ranking):
            if idx in scores:
                scores[idx] += weight * (len(ranking) - rank)
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))


def observable_cold_start_weights(pool: list[dict[str, Any]], keys: list[str], features: dict[str, Any] | None,
                                  quantity: int, trial_budget: int) -> dict[str, float]:
    features = features or {}
    inferred = features.get("inferred") or {}
    active = sum(1 for key in keys if len({row.get(key) for row in pool}) > 1)
    complexity = min(1.0, active / 8.0) + min(1.0, len(pool) / 400.0)
    geometry = 1.0 if inferred else 0.4
    weights = {name: 1.0 for name in EXPERTS}
    if trial_budget <= 2:
        weights["cost_aware_exploration"] += 0.8
        weights["pairwise_coverage"] += 0.4
    elif trial_budget <= 4:
        weights["pairwise_coverage"] += 0.7
        weights["cost_aware_exploration"] += 0.5
        weights["hierarchical_interaction"] += 0.3
    elif trial_budget <= 8:
        weights["hierarchical_interaction"] += 0.6
        weights["pairwise_coverage"] += 0.5
        weights["geometry_weighted_maximin"] += 0.3 * geometry
    else:
        weights["geometry_weighted_maximin"] += 0.8 * geometry
        weights["surrogate_acquisition"] += 0.4
        weights["incumbent_refinement"] += 0.3
    if complexity >= 0.6:
        weights["hierarchical_interaction"] += 0.3
        weights["geometry_weighted_maximin"] += 0.2
    if quantity >= 25:
        weights["cost_aware_exploration"] += 0.2
        weights["surrogate_acquisition"] += 0.2
    return weights


def run_mosaic(
    pool: list[dict[str, Any]],
    keys: list[str],
    evaluate: Callable[[int], float],
    trial_budget: int,
    *,
    features: dict[str, Any] | None = None,
    brief: Any = None,
    quantity: int = 1,
    cost_fn: Callable[[int], float] | None = None,
    remaining_expense_fn: Callable[[], float] | None = None,
    seed: int = 0,
    execution_mode: str = "FIXED_BUDGET",
    expert_subset: tuple[str, ...] | None = None,
    arbitration: str = "rank_aggregation",
) -> dict[str, Any]:
    n = len(pool)
    if n == 0 or trial_budget <= 0:
        return {"algorithm": "mosaic_experimental", "selected": None, "evaluated": [], "eval_count": 0,
                "stopping_reason": "empty_pool_or_budget", "expert_log": []}
    experts = tuple(expert_subset or EXPERTS)
    cost_fn = cost_fn or (lambda _i: 1.0)
    assignments, parameters = _parameters(pool, keys)
    weights_rel = relevance(parameters, features or {}, brief) if brief is not None else None
    distance = MixedDistance(assignments, parameters, weights=weights_rel)
    acquisition = Acquisition(distance)
    encoded = _encode_pool(pool, keys)
    rng = np.random.default_rng(int(seed) + 29)
    expert_weights = observable_cold_start_weights(pool, keys, features, quantity, trial_budget)
    evaluated: list[int] = []
    values: list[float] = []
    used: set[int] = set()
    expert_log: list[dict[str, Any]] = []
    stopping_reason = "budget_exhausted"
    incumbent_value = None
    no_improve = 0

    def _observe(index: int) -> float:
        value = float(evaluate(index))
        evaluated.append(index)
        values.append(value)
        used.add(index)
        acquisition.observe(index)
        return value

    baseline = _observe(0)
    if baseline < 1.0e6:
        incumbent_value = baseline

    while len(evaluated) < min(trial_budget, n):
        remaining = [i for i in range(n) if i not in used]
        if not remaining:
            stopping_reason = "pool_exhausted"
            break
        observations = len(evaluated)
        feasible_count = sum(1 for value in values if value < 1.0e6)
        incumbent = None
        feasible_obs = [(evaluated[i], values[i]) for i in range(len(values)) if values[i] < 1.0e6]
        if feasible_obs:
            incumbent = min(feasible_obs, key=lambda item: item[1])[0]

        if str(execution_mode).upper() == "ADAPTIVE_BUDGET" and feasible_count > 0 and observations >= 3:
            cheapest = min(float(cost_fn(i)) for i in remaining)
            spread_vals = [v for v in values if v < 1.0e6]
            spread = (max(spread_vals) - min(spread_vals)) if len(spread_vals) >= 2 else 0.0
            voi = 0.40 * spread * max(1, int(quantity)) - cheapest
            if voi < 0.0 and no_improve >= 2 and quantity <= 10:
                stopping_reason = "adaptive_voi_stop"
                break

        pairwise_rank = propose_pairwise(pool, keys, used, remaining)
        rankings = {}
        if "pairwise_coverage" in experts:
            rankings["pairwise_coverage"] = pairwise_rank
        if "hierarchical_interaction" in experts:
            rankings["hierarchical_interaction"] = propose_hierarchical(pool, keys, used, remaining)
        if "cost_aware_exploration" in experts:
            rankings["cost_aware_exploration"] = propose_cost_aware(remaining, cost_fn, pairwise_rank)
        if "geometry_weighted_maximin" in experts:
            rankings["geometry_weighted_maximin"] = propose_maximin(acquisition, remaining, n, used, incumbent)
        if "incumbent_refinement" in experts:
            rankings["incumbent_refinement"] = propose_refinement(pool, keys, remaining, incumbent)
        if "surrogate_acquisition" in experts:
            rankings["surrogate_acquisition"] = propose_surrogate(encoded, evaluated, values, remaining, cost_fn, rng)

        if arbitration == "random_expert":
            expert = experts[int(rng.integers(0, len(experts)))]
            choice = rankings[expert][0]
            agreement = 1
        elif arbitration == "deterministic_portfolio":
            # Cycle experts by observation count; still one shared evaluation.
            expert = experts[observations % len(experts)]
            choice = rankings[expert][0]
            agreement = sum(1 for ranking in rankings.values() if ranking and ranking[0] == choice)
        else:
            scored = _borda(rankings, expert_weights, remaining)
            choice = scored[0][0]
            tops = [ranking[0] for ranking in rankings.values() if ranking]
            agreement = sum(1 for top in tops if top == choice)
            expert = max(rankings, key=lambda name: (rankings[name][0] == choice, expert_weights.get(name, 1.0)))

        if remaining_expense_fn is not None and float(cost_fn(choice)) > remaining_expense_fn() + 1e-9 and observations >= 1:
            stopping_reason = "expense_budget_exhausted"
            break

        value = _observe(choice)
        improved = value < 1.0e6 and (incumbent_value is None or value < incumbent_value - 1e-9)
        if improved:
            incumbent_value = value
            no_improve = 0
            expert_weights[expert] = expert_weights.get(expert, 1.0) + 0.15
        else:
            no_improve += 1
            expert_weights[expert] = max(0.35, expert_weights.get(expert, 1.0) - 0.05)
        expert_log.append({
            "choice": choice,
            "candidate_id": pool[choice].get("candidate_id"),
            "credited_expert": expert,
            "agreement": agreement,
            "expert_tops": {name: (ranking[0] if ranking else None) for name, ranking in rankings.items()},
            "improved": improved,
            "value": value,
        })

    feasible_obs = [(evaluated[i], values[i]) for i in range(len(values)) if values[i] < 1.0e6]
    selected = None if not feasible_obs else min(feasible_obs, key=lambda item: item[1])[0]
    return {
        "algorithm": "mosaic_experimental",
        "selected": selected,
        "best_value": None if selected is None else float(min(v for v in values if v < 1.0e6)),
        "evaluated": evaluated,
        "eval_count": len(evaluated),
        "stopping_reason": stopping_reason if selected is not None or stopping_reason != "budget_exhausted" else "no_feasible_configuration_observed",
        "expert_log": expert_log,
        "expert_weights": expert_weights,
        "experts": list(experts),
        "arbitration": arbitration,
        "execution_mode": execution_mode,
    }
