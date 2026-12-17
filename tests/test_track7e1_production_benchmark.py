import pytest

from benchmarks.track7e1.benchmark import evaluate_arm
from benchmarks.track7e1.problems import Problem
from studio.optimizer.search import _interactions
from studio.optimizer.space import propose_candidates


@pytest.mark.parametrize("budget", [1, 3, 5, 8, 12, 18, 32])
def test_production_hybrid_honors_explicit_total_budget(budget):
    problem = Problem("conditional", 2000)
    configs = {problem.key(c): c for c in problem.domain()}
    domain = {key: problem.score(c) for key, c in configs.items()}
    proposals = propose_candidates(problem.base, problem.brief, problem.features)["proposals"]
    result = evaluate_arm(problem, proposals, domain, "hybrid_7e", budget)
    assert 1 <= result["evaluations"] <= budget
    assert result["selected"] is not None
    assert not result["incorrect_acceptance"]


def test_interaction_reserve_changes_production_generation():
    from studio.optimizer.compiler import compile_configuration

    problem = Problem("dominated_pair", 2000)
    baseline = problem.baseline
    changes = [{"layer_height_mm": .24}, {"infill_density_pct": 15}, {"infill_pattern": "cubic"}, {"infill_pattern": "grid"}]
    pool = [compile_configuration(problem.base, {**change, "family": "single"}) for change in changes]
    evaluated = [
        {"family": "single", "full_config": cfg, "verified": True, "objectives": {"time_s": {"value": 700 + i}}}
        for i, cfg in enumerate(pool)
    ]
    enabled = _interactions(baseline, evaluated, 2, pool=pool, reserve=True)
    disabled = _interactions(baseline, evaluated, 2, pool=pool, reserve=False)
    assert [p["configuration_fingerprint"] for p in enabled] != [p["configuration_fingerprint"] for p in disabled]


def test_reference_rejects_unsupported_success_and_cancellation():
    for family, arm in (("none_feasible", "hybrid_7e"), ("cancel", "apms_standard")):
        problem = Problem(family, 2000)
        domain = {problem.key(c): problem.score(c) for c in problem.domain()}
        proposals = propose_candidates(problem.base, problem.brief, problem.features)["proposals"]
        result = evaluate_arm(problem, proposals, domain, arm, 8)
        assert result["evaluations"] == 1
        assert result["selected"] is None if family == "none_feasible" else result["stopping_reason"] == "cancelled"
