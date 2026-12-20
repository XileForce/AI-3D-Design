"""Track 8C adaptive search challengers and cost-aware sequential stopping.

Implemented with pure numpy (no scikit-learn dependency required).
All challengers operate strictly on feasible finite candidate pools and preserve
the best verified incumbent.
"""

from __future__ import annotations

import math
from typing import Any, Callable

import numpy as np


def _encode_pool(pool: list[dict[str, Any]], keys: list[str]) -> np.ndarray:
    """Encode mixed categorical/numeric candidate pools deterministically."""
    if not pool or not keys:
        return np.zeros((len(pool), 1), dtype=np.float64)
    cols = []
    for k in keys:
        vals = [row.get(k) for row in pool]
        if all(isinstance(v, (int, float, bool)) and v is not None for v in vals):
            arr = np.array([float(v) for v in vals], dtype=np.float64)
            span = float(arr.max() - arr.min())
            cols.append((arr - arr.min()) / span if span > 0 else np.zeros_like(arr))
        else:
            uniq = sorted({str(v) for v in vals})
            idx = {u: i for i, u in enumerate(uniq)}
            denom = max(1, len(uniq) - 1)
            cols.append(np.array([idx[str(v)] / denom for v in vals], dtype=np.float64))
    return np.column_stack(cols)


def _pairwise_coverage_order(pool: list[dict[str, Any]], keys: list[str], budget: int) -> list[int]:
    """Deterministic baseline-first greedy pairwise covering selection."""
    if not pool or budget <= 0:
        return []
    n = len(pool)
    selected = [0]
    used = {0}
    covered: set[tuple[int, Any, int, Any]] = set()
    m = len(keys)
    for a in range(m):
        for b in range(a + 1, m):
            covered.add((a, pool[0].get(keys[a]), b, pool[0].get(keys[b])))
    while len(selected) < min(budget, n):
        best_i = -1
        best_gain = -1
        for i in range(n):
            if i in used:
                continue
            gain = 0
            row = pool[i]
            for a in range(m):
                va = row.get(keys[a])
                for b in range(a + 1, m):
                    if (a, va, b, row.get(keys[b])) not in covered:
                        gain += 1
            if gain > best_gain:
                best_gain = gain
                best_i = i
        if best_i < 0:
            break
        selected.append(best_i)
        used.add(best_i)
        row = pool[best_i]
        for a in range(m):
            va = row.get(keys[a])
            for b in range(a + 1, m):
                covered.add((a, va, b, row.get(keys[b])))
    return selected


def select_pairwise(pool: list[dict[str, Any]], keys: list[str], evaluate: Callable[[int], float], budget: int) -> dict[str, Any]:
    if not pool or budget <= 0:
        return {"algorithm": "pairwise", "selected": None, "best_value": None, "evaluated": [], "eval_count": 0,
                "stopping_reason": "evaluation_budget_exhausted"}
    order = _pairwise_coverage_order(pool, keys, budget)
    results = [(i, float(evaluate(i))) for i in order]
    feasible = [(i, y) for i, y in results if y < 1.0e6]
    if not feasible:
        return {"algorithm": "pairwise", "selected": None, "best_value": None, "evaluated": order, "eval_count": len(order),
                "stopping_reason": "no_feasible_configuration_observed"}
    best_i, best_y = min(feasible, key=lambda x: x[1])
    return {"algorithm": "pairwise", "selected": best_i, "best_value": best_y, "evaluated": order, "eval_count": len(order)}


def select_hierarchical_pairwise(
    pool: list[dict[str, Any]],
    keys: list[str],
    evaluate: Callable[[int], float],
    budget: int,
    *,
    cost_fn: Callable[[int], float] | None = None,
) -> dict[str, Any]:
    """Pairwise ordering with stage-aware priority and optional cost weighting."""
    if not pool or budget <= 0:
        return {"algorithm": "hierarchical_pairwise", "selected": None, "best_value": None, "evaluated": [], "eval_count": 0,
                "stopping_reason": "evaluation_budget_exhausted"}
    n = len(pool)
    selected = [0]
    used = {0}
    covered: set[tuple[int, Any, int, Any]] = set()
    m = len(keys)
    stage_bonus = {"A_baseline": 2.0, "B_single_change": 1.2, "C_pairwise_interaction": 1.0, "D_higher_order": 0.9, "F_pareto_alternative": 1.1}

    def _mark(i: int) -> None:
        row = pool[i]
        for a in range(m):
            va = row.get(keys[a])
            for b in range(a + 1, m):
                covered.add((a, va, b, row.get(keys[b])))

    _mark(0)
    while len(selected) < min(budget, n):
        best_i = -1
        best_score = -1.0
        for i in range(n):
            if i in used:
                continue
            row = pool[i]
            gain = 0
            for a in range(m):
                va = row.get(keys[a])
                for b in range(a + 1, m):
                    if (a, va, b, row.get(keys[b])) not in covered:
                        gain += 1
            stage = row.get("stage") or row.get("interaction_order_stage")
            bonus = stage_bonus.get(str(stage or ""), 1.0)
            denom = max(0.1, float(cost_fn(i))) if cost_fn else 1.0
            score = ((gain + 0.5) * bonus) / denom
            if score > best_score:
                best_score = score
                best_i = i
        if best_i < 0:
            break
        selected.append(best_i)
        used.add(best_i)
        _mark(best_i)

    results = [(i, float(evaluate(i))) for i in selected]
    feasible = [(i, y) for i, y in results if y < 1.0e6]
    algorithm = "cost_aware_hierarchical_pairwise" if cost_fn else "hierarchical_pairwise"
    if not feasible:
        return {
            "algorithm": algorithm,
            "selected": None,
            "best_value": None,
            "evaluated": selected,
            "eval_count": len(selected),
            "stopping_reason": "no_feasible_configuration_observed",
        }
    best_i, best_y = min(feasible, key=lambda x: x[1])
    return {
        "algorithm": algorithm,
        "selected": best_i,
        "best_value": best_y,
        "evaluated": selected,
        "eval_count": len(selected),
    }


def _extra_trees_predict(
    X_train: np.ndarray,
    y_train: np.ndarray,
    X_cand: np.ndarray,
    *,
    n_trees: int = 24,
    rng: np.random.Generator,
) -> tuple[np.ndarray, np.ndarray]:
    """Lightweight pure-numpy ExtraTrees-style ensemble (mean and std across random splits)."""
    n_samples, n_features = X_train.shape
    preds = np.zeros((n_trees, X_cand.shape[0]), dtype=np.float64)
    for t in range(n_trees):
        if n_samples <= 2:
            preds[t, :] = float(np.mean(y_train))
            continue
        feat = int(rng.integers(0, n_features))
        lo = float(X_train[:, feat].min())
        hi = float(X_train[:, feat].max())
        if hi <= lo:
            preds[t, :] = float(np.mean(y_train))
            continue
        thr = float(rng.uniform(lo, hi))
        left_mask = X_train[:, feat] <= thr
        right_mask = ~left_mask
        if not left_mask.any() or not right_mask.any():
            preds[t, :] = float(np.mean(y_train))
            continue
        left_val = float(np.mean(y_train[left_mask]))
        right_val = float(np.mean(y_train[right_mask]))
        cand_left = X_cand[:, feat] <= thr
        preds[t, :] = np.where(cand_left, left_val, right_val)
    return preds.mean(axis=0), preds.std(axis=0) + 1e-6


def _expected_improvement(best_y: float, mean: np.ndarray, std: np.ndarray) -> np.ndarray:
    """Closed-form EI for minimization using normal approximation."""
    z = (best_y - mean) / np.maximum(std, 1e-9)
    pdf = np.exp(-0.5 * z * z) / math.sqrt(2.0 * math.pi)
    cdf = 0.5 * (1.0 + np.vectorize(math.erf)(z / math.sqrt(2.0)))
    return np.maximum(0.0, (best_y - mean) * cdf + std * pdf)


def select_extra_trees_smbo(
    pool: list[dict[str, Any]],
    keys: list[str],
    evaluate: Callable[[int], float],
    budget: int,
    *,
    seed: int = 0,
    cost_fn: Callable[[int], float] | None = None,
    cold_start: int = 4,
    early_stop_ei: float | None = None,
) -> dict[str, Any]:
    """Uncertainty-aware sequential challenger using ExtraTrees + cost-aware EI."""
    n = len(pool)
    if n == 0 or budget <= 0:
        return {"algorithm": "extra_trees_smbo", "selected": None, "best_value": None, "evaluated": [], "eval_count": 0, "stopping_reason": "empty_pool_or_budget"}

    X = _encode_pool(pool, keys)
    rng = np.random.default_rng(seed)
    init_n = min(budget, n, max(2, int(cold_start)))
    init_order = _pairwise_coverage_order(pool, keys, init_n)
    evaluated: list[int] = []
    values: list[float] = []
    used: set[int] = set()
    stopping_reason = "budget_exhausted"

    for i in init_order:
        evaluated.append(i)
        values.append(float(evaluate(i)))
        used.add(i)

    while len(evaluated) < min(budget, n):
        remaining = [i for i in range(n) if i not in used]
        if not remaining:
            stopping_reason = "pool_exhausted"
            break
        X_tr = X[evaluated]
        y_tr = np.array(values, dtype=np.float64)
        X_rem = X[remaining]
        mu, sd = _extra_trees_predict(X_tr, y_tr, X_rem, n_trees=24, rng=rng)
        best_y = float(y_tr.min())
        ei = _expected_improvement(best_y, mu, sd)
        if cost_fn:
            costs = np.array([max(0.1, float(cost_fn(i))) for i in remaining], dtype=np.float64)
            acq = ei / costs
        else:
            acq = ei
        best_pos = int(np.argmax(acq))
        if early_stop_ei is not None and float(ei[best_pos]) < early_stop_ei:
            stopping_reason = "low_expected_improvement"
            break
        chosen = remaining[best_pos]
        evaluated.append(chosen)
        values.append(float(evaluate(chosen)))
        used.add(chosen)

    feasible_obs = [(idx, values[idx]) for idx in range(len(values)) if values[idx] < 1.0e6]
    if not feasible_obs:
        return {
            "algorithm": "extra_trees_smbo",
            "selected": None,
            "best_value": None,
            "evaluated": evaluated,
            "eval_count": len(evaluated),
            "stopping_reason": "no_feasible_configuration_observed",
        }
    best_pos_obs, best_value = min(feasible_obs, key=lambda item: item[1])
    return {
        "algorithm": "extra_trees_smbo",
        "selected": evaluated[best_pos_obs],
        "best_value": best_value,
        "evaluated": evaluated,
        "eval_count": len(evaluated),
        "stopping_reason": stopping_reason,
    }


def evaluate_stopping_decision(
    *,
    remaining_budget: int,
    expected_improvement_s: float,
    eval_cost_s: float,
    quantity: int = 1,
    coverage_ratio: float = 0.0,
) -> dict[str, Any]:
    """Cost-aware stopping rationale preserving the verified incumbent."""
    if remaining_budget <= 0:
        return {"stop": True, "reason": "budget_exhausted"}
    expected_gain_total = max(0.0, float(expected_improvement_s)) * max(1, int(quantity))
    if expected_gain_total < max(0.0, float(eval_cost_s)) and coverage_ratio >= 0.75:
        return {
            "stop": True,
            "reason": "value_of_information_below_eval_cost",
            "expected_gain_total_s": round(expected_gain_total, 2),
            "eval_cost_s": round(float(eval_cost_s), 2),
        }
    return {
        "stop": False,
        "reason": "continue_exploration",
        "expected_gain_total_s": round(expected_gain_total, 2),
        "eval_cost_s": round(float(eval_cost_s), 2),
    }
