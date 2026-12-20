"""Track 8C.4A optimizer isolation: pool membership, expansion log, and config copies."""
from __future__ import annotations

import copy

import pytest

from benchmarks.track7e2.problems import Problem
from benchmarks.track8c3.evaluation_service import build_sealed_problem, create_service


def _three():
    problem = Problem("separable", 0)
    sealed = build_sealed_problem(problem)
    service = create_service(problem, trial_budget=8, expense_budget_s=1e6, sealed=sealed)
    ids = [row["candidate_id"] for row in service.available_candidates()[:3]]
    assert len(ids) == 3
    return problem, sealed, service, ids


def test_restricted_pool_rejects_outside_candidate_before_evaluation():
    _problem, _sealed, service, ids = _three()
    a, b, _c = ids
    service.restrict_search_pool([a])
    before = service.ledger()
    with pytest.raises(KeyError):
        service.evaluate(b)
    with pytest.raises(KeyError):
        service.evaluate({"candidate_id": b})
    assert service.ledger() == before
    assert service.summary().eval_count == 0
    service.close()


def test_restrict_cannot_widen_pool():
    _problem, _sealed, service, ids = _three()
    a, b, _c = ids
    service.restrict_search_pool([a])
    with pytest.raises(ValueError, match="widen"):
        service.restrict_search_pool([a, b])
    assert [row["candidate_id"] for row in service.available_candidates()] == [a]
    service.close()


def test_expansion_log_nested_list_is_immutable():
    _problem, _sealed, service, ids = _three()
    a, b, c = ids
    service.restrict_search_pool([a])
    service.evaluate(a)
    added = service.expand_search_pool([b], parent_candidate_id=a, rationale="test")
    assert added == [b]
    log = service.expansion_log()
    log[0]["added"].append(c)
    assert service.expansion_log()[0]["added"] == [b]
    service.close()


def test_returned_configuration_mutation_does_not_affect_sealed_or_second_service():
    problem, sealed, service, ids = _three()
    cid = ids[0]
    cfg = service.config_for(cid)
    original = copy.deepcopy(cfg)
    cfg["layer_height_mm"] = 0.99
    nested = cfg.get("advanced_settings")
    if isinstance(nested, dict):
        nested["overrides"] = {"mutated": True}
    public = service.available_candidates()[0]["config"]
    public["wall_loops"] = 99
    second = create_service(problem, trial_budget=2, expense_budget_s=1e6, sealed=sealed)
    assert service.config_for(cid)["layer_height_mm"] == original["layer_height_mm"]
    assert second.config_for(cid)["layer_height_mm"] == original["layer_height_mm"]
    assert sealed.candidates[0]["config"]["layer_height_mm"] == original["layer_height_mm"]
    service.close()
    second.close()


def test_legal_neighbor_lookup_does_not_require_active_pool_membership():
    _problem, _sealed, service, ids = _three()
    a, b, _c = ids
    service.restrict_search_pool([a])
    assert service.candidate_id_for_config(service.config_for(b)) == b
    assert b not in {row["candidate_id"] for row in service.available_candidates()}
    service.close()
