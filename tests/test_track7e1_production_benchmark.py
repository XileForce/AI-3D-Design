import json

import pytest

from benchmarks.track7e1.audit import audit_synthetic
from benchmarks.track7e1.benchmark import evaluate_arm, run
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


def test_sharded_resume_and_independent_corruption_checks(tmp_path, monkeypatch):
    from benchmarks.track7e1 import benchmark
    from benchmarks.track7e.harness import run_harness

    monkeypatch.setattr(benchmark, "FAMILIES", ("separable",))
    checkpoint = tmp_path / "other-checkpoint"
    state = run(checkpoint, [0])
    assert list(state["instances"]) == ["separable:0"]
    shard = checkpoint / "separable-0.json"
    original = shard.read_text(encoding="utf-8")
    mtime = shard.stat().st_mtime_ns
    assert run(checkpoint, [0]) == state
    assert shard.stat().st_mtime_ns == mtime
    with pytest.raises(ValueError, match="Incompatible"):
        run(checkpoint, [1])
    assert audit_synthetic(checkpoint)["status"] == "PASS"
    assert run_harness(tmp_path / "audit.json", "audit", audit_input=checkpoint)["status"] == "INDEPENDENT_AUDIT_PASSED"
    for field, bad, expected in [
        ("trace", ["unknown-configuration"], "outside domain"),
        ("selected_time_s", 1, "incorrect selection metrics"),
        ("budget", 999, "incorrect run identity"),
        ("eligible_evaluations", 999, "incorrect eligibility"),
    ]:
        raw = json.loads(original)
        raw["runs"][0][field] = bad
        shard.write_text(json.dumps(raw), encoding="utf-8")
        assert any(expected in error for error in audit_synthetic(checkpoint)["errors"])
    shard.unlink()
    result = audit_synthetic(checkpoint)
    assert result["status"] == "FAILED"
    assert any("Population mismatch" in error for error in result["errors"])
    assert run_harness(tmp_path / "audit.json", "audit", audit_input=checkpoint)["status"] == "INDEPENDENT_AUDIT_FAILED"


def test_recorded_release_reconciles_from_arbitrary_path(tmp_path):
    from shutil import copyfile

    from benchmarks.track7e.independent_audit import REPORTS, reconcile_fresh_production

    path = tmp_path / "historical.json"
    copyfile(REPORTS / "track7d3_results.json", path)
    result = reconcile_fresh_production(path)
    assert result["fresh_release_count"] > 0
    assert [metric["metric_name"] for metric in result["same_population"] if metric["comparison_status"] != "AGREE"] == [
        "aggregate_prep_reduction_vs_standard",
    ]
    assert any(metric["comparison_status"] == "DISAGREE" for metric in result["published_different_population"])
    assert result["excluded_pairs"]["agree"]
    assert result["opportunity_eligibility_and_retention"]["agree"]


def test_semantic_witnesses_are_sensitive_to_missing_behavior():
    from benchmarks.track7e1.semantics import witness

    problem = Problem("dominated_pair", 2000)
    assert witness(problem)
    baseline = problem.score(problem.baseline)
    problem.score = lambda config: baseline
    assert not witness(problem)
    assert witness(Problem("support_policy", 2000))
    assert witness(Problem("cache_incompatible", 2000)) is None
