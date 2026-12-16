"""Research challengers for the synthetic benchmark.

These are not production selectors. The Bayesian challenger is a small
NumPy surrogate, not BoTorch qNEHVI, and categories are one-hot encoded
rather than treated as magnitudes.
"""

from __future__ import annotations

import time
from typing import Any

import numpy as np

from studio.optimizer.objectives import nondominated


def _record(name: str, evaluations: list[dict[str, Any]], started: float, overhead_s: float) -> dict[str, Any]:
    feasible = [row for row in evaluations if row.get("feasible") and not row.get("failed")]
    return {
        "optimizer": name,
        "evaluations": len(evaluations),
        "feasible": len(feasible),
        "failed": sum(1 for row in evaluations if row.get("failed")),
        "invalid": sum(1 for row in evaluations if not row.get("feasible") and not row.get("failed")),
        "unique": len({row["fingerprint"] for row in evaluations}),
        "elapsed_s": time.perf_counter() - started,
        "overhead_s": overhead_s,
        "rows": evaluations,
    }


def run_legacy(problem: Any, budget: int) -> dict[str, Any]:
    """First feasible member of a fixed list. This mirrors the Track 6C screen."""
    started = time.perf_counter()
    rows = []
    overhead = 0.0
    for candidate in problem.legacy_order():
        if len(rows) >= budget:
            break
        t0 = time.perf_counter()
        rows.append(problem.evaluate(candidate))
        overhead += 0.0
        t0 = t0
        if rows[-1].get("feasible") and not rows[-1].get("failed"):
            break
    return _record("track6c_first_feasible", rows, started, overhead)


def run_random(problem: Any, budget: int, seed: int) -> dict[str, Any]:
    started = time.perf_counter()
    rng = np.random.default_rng(seed)
    pool = problem.grid()
    order = rng.permutation(len(pool))
    rows = []
    seen = set()
    for index in order:
        if len(rows) >= budget:
            break
        candidate = pool[int(index)]
        if candidate["fingerprint"] in seen:
            continue
        seen.add(candidate["fingerprint"])
        rows.append(problem.evaluate(candidate))
    return _record("seeded_random", rows, started, 0.0)


def run_exhaustive(problem: Any, budget: int) -> dict[str, Any]:
    started = time.perf_counter()
    rows = []
    for candidate in problem.grid():
        if len(rows) >= budget:
            break
        rows.append(problem.evaluate(candidate))
    return _record("exhaustive_capped", rows, started, 0.0)


def run_coordinate(problem: Any, budget: int) -> dict[str, Any]:
    """One pass that changes a single parameter at a time and keeps the best time."""
    started = time.perf_counter()
    current = dict(problem.baseline())
    rows = [problem.evaluate(current)]
    best = rows[0]
    for name in problem.parameter_names:
        if len(rows) >= budget:
            break
        for value in problem.domain(name):
            if len(rows) >= budget:
                break
            trial = dict(current)
            trial[name] = value
            if not problem.applicable(trial):
                rows.append(problem.rejected(trial, "conditional parameter is inactive"))
                continue
            if trial == current:
                continue
            row = problem.evaluate(trial)
            rows.append(row)
            if row.get("feasible") and not row.get("failed") and row["time_s"] < best.get("time_s", 1e18):
                best = row
                current = dict(trial)
    return _record("coordinate", rows, started, 0.0)


def run_nsga2(problem: Any, budget: int, seed: int) -> dict[str, Any]:
    started = time.perf_counter()
    rng = np.random.default_rng(seed)
    population = []
    rows = []
    pool = [row for row in problem.grid() if problem.applicable(row)]
    while len(population) < min(6, budget) and pool:
        pick = pool[int(rng.integers(0, len(pool)))]
        population.append(pick)
        rows.append(problem.evaluate(pick))
    while len(rows) < budget and population:
        parent = population[int(rng.integers(0, len(population)))]
        child = dict(parent)
        name = problem.parameter_names[int(rng.integers(0, len(problem.parameter_names)))]
        domain = problem.domain(name)
        child[name] = domain[int(rng.integers(0, len(domain)))]
        if not problem.applicable(child):
            rows.append(problem.rejected(child, "conditional parameter is inactive"))
            continue
        row = problem.evaluate(child)
        rows.append(row)
        if row.get("feasible") and not row.get("failed"):
            population.append(child)
            population = _truncate(population, rows, limit=6)
    return _record("nsga2_challenger", rows, started, time.perf_counter() - started - sum(r.get("eval_seconds") or 0 for r in rows))


def _truncate(population: list[dict[str, Any]], rows: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    feasible_fp = {row["fingerprint"] for row in rows if row.get("feasible") and not row.get("failed")}
    kept = [item for item in population if item["fingerprint"] in feasible_fp]
    return kept[:limit] or population[:limit]


def _encode(problem: Any, candidate: dict[str, Any]) -> np.ndarray:
    values: list[float] = []
    for name in problem.parameter_names:
        domain = problem.domain(name)
        value = candidate[name]
        if problem.kind(name) == "categorical":
            for option in domain:
                values.append(1.0 if option == value else 0.0)
        else:
            lo, hi = float(min(domain)), float(max(domain))
            span = hi - lo or 1.0
            values.append((float(value) - lo) / span)
    return np.asarray(values, dtype=float)


def run_mixed_bo(problem: Any, budget: int, seed: int) -> dict[str, Any]:
    """A tiny one-hot Gaussian-process challenger. It is not qNEHVI."""
    started = time.perf_counter()
    rng = np.random.default_rng(seed)
    pool = [row for row in problem.grid() if problem.applicable(row)]
    rows: list[dict[str, Any]] = []
    observed_x: list[np.ndarray] = []
    observed_y: list[float] = []
    overhead = 0.0
    while len(rows) < budget and pool:
        fit_started = time.perf_counter()
        if len(observed_y) >= 2:
            choice = _acquire(problem, pool, observed_x, observed_y, rng)
        else:
            choice = pool[int(rng.integers(0, len(pool)))]
        overhead += time.perf_counter() - fit_started
        pool = [row for row in pool if row["fingerprint"] != choice["fingerprint"]]
        row = problem.evaluate(choice)
        rows.append(row)
        if row.get("feasible") and not row.get("failed"):
            observed_x.append(_encode(problem, choice))
            observed_y.append(float(row["time_s"]) + 0.15 * float(row["material_g"]))
    return _record("mixed_variable_bo", rows, started, overhead)


def _acquire(problem: Any, pool: list[dict[str, Any]], xs: list[np.ndarray], ys: list[float], rng: np.random.Generator) -> dict[str, Any]:
    x = np.vstack(xs)
    y = np.asarray(ys, dtype=float)
    y = (y - y.mean()) / (y.std() or 1.0)
    kernel = _rbf(x, x)
    jitter = kernel + np.eye(len(y)) * 1e-6
    try:
        weights = np.linalg.solve(jitter, y)
    except np.linalg.LinAlgError:
        return pool[int(rng.integers(0, len(pool)))]
    best = float(np.min(y))
    scores = []
    for candidate in pool:
        encoded = _encode(problem, candidate)
        k = np.asarray(_rbf(encoded.reshape(1, -1), x)).reshape(-1)
        mean = float(k @ weights)
        scores.append(best - mean)
    return pool[int(np.argmax(scores))]


def _rbf(left: np.ndarray, right: np.ndarray) -> np.ndarray:
    diff = left[:, None, :] - right[None, :, :]
    return np.exp(-0.5 * np.sum(diff * diff, axis=2))


def pareto_points(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    feasible = [row for row in rows if row.get("feasible") and not row.get("failed") and row.get("time_s") is not None]
    wrapped = []
    for row in feasible:
        wrapped.append({
            "fingerprint": row["fingerprint"],
            "verified": True,
            "constraints": {"passed": True},
            "objectives": {
                "time_s": {"known": True, "value": row["time_s"], "direction": "minimize"},
                "material_g": {"known": True, "value": row["material_g"], "direction": "minimize"},
            },
            "source": row,
        })
    return nondominated(wrapped, ["time_s", "material_g"])
