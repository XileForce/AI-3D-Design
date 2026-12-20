"""Genuine candidate-universe generators for Track 8C.3B comparison."""
from __future__ import annotations

import time
from typing import Any

from studio.optimizer.compiler import compile_configuration
from studio.optimizer.generator import generate_hierarchical_candidates
from studio.optimizer.space import propose_candidates

CAPACITIES = (4, 8, 12, 18, 32, 64)
UNIVERSES = (
    "SHARED_FINITE_DOMAIN",
    "FROZEN_PRODUCTION",
    "PREVIOUS_EXPANDED",
    "HIERARCHICAL_INITIAL",
    "HIERARCHICAL_REFINED",
)


def _compile_pool(problem: Any, proposals: list[dict[str, Any]]) -> list[dict[str, Any]]:
    compiled = []
    seen = set()
    for proposal in proposals:
        try:
            cfg = compile_configuration(problem.base, proposal)
        except (KeyError, TypeError, ValueError):
            continue
        key = problem.key(cfg)
        if key in seen:
            continue
        seen.add(key)
        compiled.append(cfg)
    return compiled


def generate_universe(problem: Any, universe: str, capacity: int | None = None) -> dict[str, Any]:
    t0 = time.perf_counter()
    requested = capacity
    if universe == "SHARED_FINITE_DOMAIN":
        configs = list(problem.domain())
        if capacity is not None:
            configs = configs[: max(1, int(capacity))]
        raw = len(list(problem.domain())) if capacity is None else len(configs)
    elif universe == "FROZEN_PRODUCTION":
        proposed = propose_candidates(problem.base, problem.brief, problem.features)
        configs = _compile_pool(problem, list(proposed.get("proposals") or []))
        raw = len(proposed.get("proposals") or [])
        if capacity is not None:
            configs = configs[: max(1, int(capacity))]
    elif universe == "PREVIOUS_EXPANDED":
        proposed = propose_candidates(problem.base, problem.brief, problem.features)
        extras = list(proposed.get("proposals") or [])
        # Previous expanded generator: legacy proposals plus bounded single-factor
        # alternatives drawn from the compiled finite domain, without granting
        # the entire shared reference domain.
        domain = list(problem.domain())
        for cfg in domain:
            if len(extras) >= (capacity or 18):
                break
            extras.append(cfg)
        configs = _compile_pool(problem, extras)
        raw = len(extras)
        if capacity is not None:
            configs = configs[: max(1, int(capacity))]
    elif universe in {"HIERARCHICAL_INITIAL", "HIERARCHICAL_REFINED"}:
        cap = int(capacity or 32)
        generated = generate_hierarchical_candidates(problem.base, problem.brief, problem.features, capacity=cap)
        configs = _compile_pool(problem, list(generated.get("proposals") or []))
        raw = int((generated.get("accounting") or {}).get("raw_proposals") or len(configs))
        if universe == "HIERARCHICAL_REFINED" and configs:
            configs = sequential_expand(problem, configs, capacity=cap)
    else:
        raise KeyError(universe)
    elapsed = time.perf_counter() - t0
    unique_keys = [problem.key(cfg) for cfg in configs]
    scored = [problem.score(cfg) for cfg in configs]
    feasible = [row for row in scored if row[3] and row[4]]
    best = min((row[0] for row in feasible), default=None)
    return {
        "universe": universe,
        "requested_capacity": requested,
        "generated_count": len(configs),
        "raw_count": raw,
        "unique_effective": len(set(unique_keys)),
        "duplicate_rate": 0.0 if not configs else round(1.0 - (len(set(unique_keys)) / max(1, raw)), 6),
        "eligible_count": len(feasible),
        "eligibility_rate": 0.0 if not configs else round(len(feasible) / len(configs), 6),
        "generation_s": round(elapsed, 6),
        "best_seconds": best,
        "configs": configs,
    }


def sequential_expand(problem: Any, initial: list[dict[str, Any]], *, capacity: int) -> list[dict[str, Any]]:
    """Create genuinely new candidates after the initial hierarchical pool."""
    seen = {problem.key(cfg) for cfg in initial}
    expanded = list(initial)
    if not initial:
        return expanded
    incumbent = initial[0]
    layer = float(incumbent.get("layer_height_mm") or 0.2)
    neighbors = [
        {"layer_height_mm": round(layer + 0.04, 2)},
        {"layer_height_mm": round(max(0.12, layer - 0.04), 2)},
        {"infill_density_pct": int(incumbent.get("infill_density_pct") or 20) + 5},
        {"wall_loops": int(incumbent.get("wall_loops") or 3) + 1},
        {"infill_pattern": "cubic"},
    ]
    for assignment in neighbors:
        if len(expanded) >= capacity:
            break
        cfg = compile_configuration(problem.base, assignment)
        key = problem.key(cfg)
        if key in seen:
            continue
        seen.add(key)
        expanded.append(cfg)
    return expanded[:capacity]


def generation_regret(problem: Any, configs: list[dict[str, Any]]) -> dict[str, Any]:
    domain = list(problem.domain())
    domain_feasible = [problem.score(cfg)[0] for cfg in domain if all(problem.score(cfg)[3:])]
    pool_feasible = [problem.score(cfg)[0] for cfg in configs if all(problem.score(cfg)[3:])]
    oracle = min(domain_feasible) if domain_feasible else None
    best = min(pool_feasible) if pool_feasible else None
    regret = None if oracle is None or best is None else max(0.0, best - oracle)
    baseline = problem.score(problem.baseline)[0]
    return {
        "oracle_seconds": oracle,
        "best_generated_seconds": best,
        "generation_regret_s": regret,
        "baseline_seconds": baseline,
        "domain_feasible": len(domain_feasible),
        "pool_feasible": len(pool_feasible),
    }
