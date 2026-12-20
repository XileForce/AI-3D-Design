"""SEQUENTIAL_REFINEMENT and EXTRA_TREES_STYLE_SMBO adapters."""
from __future__ import annotations

from typing import Any

import numpy as np

from studio.optimizer.challengers_8c import select_extra_trees_smbo
from studio.optimizer.diversity import Acquisition, MixedDistance
from studio.optimizer.generator import extract_active_features, refine_after_observations
from studio.optimizer.provenance import POOL_KEYS

from benchmarks.track8c3.adapters.base import best_observed_feasible, build_pool, evaluate_index, objective_value, select_result
from benchmarks.track8c3.adapters.maximin import _assignments_parameters
from benchmarks.track8c3.evaluation_service import EvaluationService


def _neighbor_ids(service: EvaluationService, incumbent_id: str, context: Any) -> list[str]:
    incumbent = service.observable_features(incumbent_id)
    observed = []
    for row in service.observed_history():
        if row["feasible"] and row["verified"]:
            features = dict(service.observable_features(row["candidate_id"]))
            features["objective"] = float(row["seconds"])
            observed.append(features)
    if not observed:
        return []
    domains = {}
    pool, keys = build_pool(service)
    # Domains from currently searchable pool plus remaining sealed candidates.
    all_rows = []
    # Use current searchable observables to infer legal neighbor values.
    for row in pool:
        all_rows.append(row)
    for key in keys:
        domains[key] = list(dict.fromkeys(item.get(key) for item in all_rows))
    brief = getattr(context, "brief", None)
    features = dict(getattr(context, "features", None) or {})
    incumbent_cfg = service.config_for(incumbent_id)
    active = extract_active_features(incumbent_cfg, brief, features)
    generated = refine_after_observations(observed, domains, active, max_new=6)
    ids = []
    for cand in generated:
        cid = service.candidate_id_for_config(cand)
        if cid and cid != incumbent_id:
            ids.append(cid)
    # Also consider unevaluated one-parameter neighbors already in the searchable pool.
    evaluated = {row["candidate_id"] for row in service.observed_history()}
    for row in pool:
        if row["candidate_id"] in evaluated:
            continue
        delta = sum(1 for key in POOL_KEYS if row.get(key) != incumbent.get(key))
        if delta == 1:
            ids.append(row["candidate_id"])
    return list(dict.fromkeys(ids))


def run_controlled_sequential(service: EvaluationService, context: Any, trial_budget: int, collector) -> dict[str, Any]:
    pool, _ = build_pool(service)
    assignments, parameters = _assignments_parameters(pool)
    distance = MixedDistance(assignments, parameters)
    acquisition = Acquisition(distance)
    ids = [row["candidate_id"] for row in pool]
    incumbent_index = 0
    best_value = None
    choice = 0
    expanded_after_observation = False
    for step in range(trial_budget):
        if choice is None:
            break
        if choice >= len(ids):
            break
        if not service.can_afford_predicted(ids[choice]):
            break
        value = objective_value(service.evaluate(ids[choice]))
        acquisition.observe(choice)
        if best_value is None or value < best_value:
            best_value = value
            incumbent_index = choice
        history = service.observed_history()
        feasible = [row for row in history if row["feasible"] and row["verified"]]
        if feasible:
            incumbent_id = min(feasible, key=lambda row: row["seconds"])["candidate_id"]
            neighbors = _neighbor_ids(service, incumbent_id, context)
            if neighbors:
                added = service.expand_search_pool(
                    neighbors,
                    parent_candidate_id=incumbent_id,
                    rationale="observation_conditioned_incumbent_neighborhood",
                )
                if added:
                    expanded_after_observation = True
                    pool, _ = build_pool(service)
                    ids = [row["candidate_id"] for row in pool]
                    assignments, parameters = _assignments_parameters(pool)
                    distance = MixedDistance(assignments, parameters)
                    acquisition = Acquisition(distance)
                    evaluated_ids = {row["candidate_id"] for row in service.observed_history()}
                    for idx, cid in enumerate(ids):
                        if cid in evaluated_ids:
                            acquisition.observe(idx)
                    incumbent_index = ids.index(incumbent_id) if incumbent_id in ids else incumbent_index
        center = incumbent_index if step >= 1 else None
        allowed = np.ones(len(ids), dtype=bool)
        evaluated_ids = {row["candidate_id"] for row in service.observed_history()}
        for idx, cid in enumerate(ids):
            if cid in evaluated_ids:
                allowed[idx] = False
        choice = acquisition.choose(allowed, center=center)
    selected = best_observed_feasible(service)
    stopping = "budget_or_pool" if selected is not None else "no_feasible_configuration_observed"
    return {
        "selected_candidate_id": selected,
        "stopping_reason": stopping,
        "expanded_after_observation": expanded_after_observation,
        "expansion_log": service.expansion_log(),
    }


def run_controlled_smbo(service: EvaluationService, context: Any, trial_budget: int, collector) -> dict[str, Any]:
    pool, keys = build_pool(service)
    result = select_extra_trees_smbo(
        pool, keys, evaluate_index(service, pool), trial_budget,
        seed=int(getattr(context, "seed", 0) or 0),
        cost_fn=lambda index: service.predict_cost(pool[index]["candidate_id"]),
    )
    return select_result(service, pool, result, stopping="budget_exhausted")
