"""Experimental Adaptive Manufacturing Search (AMS).

This is a research strategy. It is not the production manufacturing engine.
Track 6C remains the production default. AMS uses only observable candidate
features, observed outcomes, predicted costs, geometry features, and quantity.
It never reads hidden family labels or oracle optima.
"""
from __future__ import annotations

from typing import Any, Callable

import numpy as np

from studio.optimizer.challengers_8c import _encode_pool, _extra_trees_predict, select_hierarchical_pairwise
from studio.optimizer.diversity import Acquisition, MixedDistance, Parameter, relevance

ORDERED = {"layer_height_mm", "infill_density_pct", "wall_loops"}
SURROGATE_MIN_OBSERVATIONS = 4


def characterize_problem(pool: list[dict[str, Any]], keys: list[str], features: dict[str, Any] | None,
                         brief: Any, quantity: int) -> dict[str, Any]:
    features = features or {}
    inferred = features.get("inferred") or {}
    active = []
    for key in keys:
        values = {row.get(key) for row in pool}
        if len(values) > 1:
            active.append(key)
    extents = inferred.get("extents_mm") or [0, 0, 0]
    height = float(extents[2] if len(extents) > 2 else inferred.get("height_mm") or 0.0)
    triangles = float(inferred.get("triangle_count") or 0.0)
    top_area = float(inferred.get("top_horizontal_area_mm2") or 0.0)
    contact = float(inferred.get("contact_ratio") or 0.0)
    uncertainty = 1.0 if not inferred else 0.0
    constraint_density = 0.0
    if str(getattr(brief, "support_policy", "") or "") == "strict_support_free":
        constraint_density += 0.35
    if features.get("thin_features"):
        constraint_density += 0.2
    if getattr(brief, "expected_loads", ""):
        constraint_density += 0.2
    complexity = (
        0.25 * min(1.0, len(active) / 8.0)
        + 0.20 * min(1.0, len(pool) / 500.0)
        + 0.15 * min(1.0, height / 80.0)
        + 0.10 * min(1.0, triangles / 4000.0)
        + 0.10 * (1.0 if top_area >= 50 else 0.0)
        + 0.10 * constraint_density
        + 0.10 * uncertainty
    )
    return {
        "active_parameters": active,
        "active_parameter_count": len(active),
        "pool_size": len(pool),
        "constraint_density": round(constraint_density, 4),
        "geometry_uncertainty": uncertainty,
        "contact_ratio": contact,
        "quantity": int(quantity),
        "complexity": round(float(complexity), 4),
        "material": str(getattr(brief, "material", "") or ""),
    }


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


def run_adaptive_manufacturing_search(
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
    hyperparameters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Bounded adaptive search over a finite observable candidate pool."""
    hp = {
        "surrogate_min_observations": SURROGATE_MIN_OBSERVATIONS,
        "patience": 6,
        "min_improvement_s": 2.0,
        "explore_complexity_threshold": 0.42,
        "quantity_extra_trials": True,
        "execution_mode": "FIXED_BUDGET",
        "use_full_budget": True,
        **(hyperparameters or {}),
    }
    mode = str(hp.get("execution_mode") or "FIXED_BUDGET").upper()
    if mode == "ADAPTIVE_BUDGET":
        hp["use_full_budget"] = False
    elif mode == "FIXED_BUDGET":
        hp["use_full_budget"] = True
    n = len(pool)
    if n == 0 or trial_budget <= 0:
        return {"algorithm": "ams_experimental", "selected": None, "evaluated": [], "eval_count": 0,
                "stopping_reason": "empty_pool_or_budget", "characterization": {}}

    characterization = characterize_problem(pool, keys, features, brief, quantity)
    assignments, parameters = _parameters(pool, keys)
    weights = relevance(parameters, features or {}, brief) if brief is not None else None
    distance = MixedDistance(assignments, parameters, weights=weights)
    acquisition = Acquisition(distance)
    encoded = _encode_pool(pool, keys)
    rng = np.random.default_rng(int(seed) + 17)

    evaluated: list[int] = []
    values: list[float] = []
    used: set[int] = set()
    stopping_reason = "budget_exhausted"
    no_improve = 0
    incumbent_value = None

    budget = int(trial_budget)
    # Adaptive mode may spend fewer trials than the allowance. It never exceeds
    # the registered trial budget. Quantity changes the value of information,
    # not a silent budget increase.
    budget = min(budget, int(trial_budget), n)

    def _observe(index: int) -> float:
        value = float(evaluate(index))
        evaluated.append(index)
        values.append(value)
        used.add(index)
        acquisition.observe(index)
        return value

    # Baseline establishment.
    baseline_value = _observe(0)
    if baseline_value < 1.0e6:
        incumbent_value = baseline_value
    baseline_feasible = baseline_value < 1.0e6

    def _best_feasible_index() -> int | None:
        feasible = [(evaluated[i], values[i]) for i in range(len(values)) if values[i] < 1.0e6]
        if not feasible:
            return None
        return min(feasible, key=lambda item: item[1])[0]

    def _predicted_cost(index: int) -> float:
        if cost_fn is None:
            return 1.0
        return max(0.05, float(cost_fn(index)))

    # If baseline is infeasible, prioritize finding any feasible candidate.
    if not baseline_feasible:
        remaining = [i for i in range(n) if i not in used]
        remaining.sort(key=lambda i: (_predicted_cost(i), i))
        for index in remaining:
            if len(evaluated) >= budget:
                break
            value = _observe(index)
            if value < 1.0e6:
                incumbent_value = value
                break

    pairwise_plan = None
    while len(evaluated) < budget:
        remaining = [i for i in range(n) if i not in used]
        if not remaining:
            stopping_reason = "pool_exhausted"
            break
        feasible_count = sum(1 for value in values if value < 1.0e6)
        observations = len(evaluated)

        # Adaptive stopping: uncomplicated feasible baseline with no remaining
        # opportunity after a short confirmation probe.
        if (
            not hp.get("use_full_budget")
            and baseline_feasible
            and characterization["complexity"] < hp["explore_complexity_threshold"]
            and quantity <= 5
            and observations >= 1
            and no_improve >= 1
            and observations >= min(3, budget)
        ):
            stopping_reason = "adaptive_stop_uncomplicated"
            break
        if (not hp.get("use_full_budget")) and no_improve >= int(hp["patience"]) and feasible_count > 0 and observations >= 3:
            stopping_reason = "no_improvement_patience"
            break
        if (not hp.get("use_full_budget")) and feasible_count > 0 and observations >= 3 and incumbent_value is not None:
            remaining_costs = [_predicted_cost(i) for i in remaining]
            cheapest = min(remaining_costs) if remaining_costs else 1.0
            # Conservative remaining opportunity: observed spread, haircut, scaled by quantity.
            observed_feasible = [value for value in values if value < 1.0e6]
            spread = (max(observed_feasible) - min(observed_feasible)) if len(observed_feasible) >= 2 else 0.0
            expected_gain = 0.35 * spread * max(1, int(quantity))
            if expected_gain < cheapest and characterization["complexity"] < 0.50 and quantity <= 10 and no_improve >= 2:
                stopping_reason = "quantity_aware_voi_stop"
                break

        choice = None
        if feasible_count == 0:
            remaining.sort(key=lambda i: (_predicted_cost(i), i))
            choice = remaining[0]
        elif observations < int(hp["surrogate_min_observations"]) or characterization["complexity"] >= hp["explore_complexity_threshold"]:
            if pairwise_plan is None and observations <= 2:
                plan = select_hierarchical_pairwise(pool, keys, lambda i: 0.0, min(budget, 6), cost_fn=cost_fn)
                pairwise_plan = [i for i in plan.get("evaluated") or [] if i not in used]
            if pairwise_plan:
                choice = pairwise_plan.pop(0)
            if choice is None:
                allowed = np.ones(n, dtype=bool)
                for idx in used:
                    allowed[idx] = False
                center = _best_feasible_index()
                choice = acquisition.choose(allowed, center=center if observations >= 3 else None)
        else:
            X_tr = encoded[evaluated]
            y_tr = np.array(values, dtype=np.float64)
            X_rem = encoded[remaining]
            mu, sd = _extra_trees_predict(X_tr, y_tr, X_rem, n_trees=16, rng=rng)
            best_y = float(min(y for y in values if y < 1.0e6))
            # Conservative acquisition: predicted improvement plus uncalibrated
            # dispersion, divided by predicted cost. Dispersion is not treated
            # as calibrated confidence.
            improvement = np.maximum(0.0, best_y - mu) + 0.35 * sd
            costs = np.array([_predicted_cost(i) for i in remaining], dtype=np.float64)
            score = improvement / costs
            choice = remaining[int(np.argmax(score))]
            predicted_gain = float(np.max(improvement)) * max(1, int(quantity))
            predicted_cost = _predicted_cost(choice)
            if remaining_expense_fn is not None and predicted_cost > remaining_expense_fn() + 1e-9 and observations >= 1:
                stopping_reason = "expense_budget_exhausted"
                break
            # Conservative VOI: quantity scales manufacturing benefit; uncertainty
            # haircut prevents treating uncalibrated surrogate gain as measured.
            voi = 0.55 * predicted_gain - predicted_cost
            if (not hp.get("use_full_budget")) and voi < 0.0 and observations >= 3:
                stopping_reason = "value_of_information_below_cost"
                break
            if (not hp.get("use_full_budget")) and predicted_gain < float(hp["min_improvement_s"]) and observations >= 4 and characterization["complexity"] < 0.55 and quantity <= 5:
                stopping_reason = "value_of_information_below_cost"
                break

        if choice is None:
            stopping_reason = "no_remaining_candidate"
            break
        value = _observe(choice)
        if value < 1.0e6 and (incumbent_value is None or value < incumbent_value - 1e-9):
            if incumbent_value is not None and incumbent_value - value < float(hp["min_improvement_s"]):
                no_improve += 1
            else:
                no_improve = 0
            incumbent_value = value
        else:
            no_improve += 1

    selected = _best_feasible_index()
    return {
        "algorithm": "ams_experimental",
        "selected": selected,
        "best_value": None if selected is None else float(min(v for v in values if v < 1.0e6)),
        "evaluated": evaluated,
        "eval_count": len(evaluated),
        "stopping_reason": stopping_reason,
        "characterization": characterization,
        "baseline_feasible": baseline_feasible,
        "surrogate_activated": len(evaluated) >= int(hp["surrogate_min_observations"]),
    }
