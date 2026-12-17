import json
from itertools import product

import numpy as np
import pytest

from benchmarks.track7e2.experiment import instance
from benchmarks.track7e2.policy import InteractionCoverage, Progress
from benchmarks.track7e2.problems import Problem, cache_compatibility_witness, quality_floor_witness
from benchmarks.track7e2.summarize import summarize
from benchmarks.track7e2.transfer import guidance, synthetic_history
from studio.optimizer.diversity import Acquisition, MixedDistance, Parameter, relevance
from studio.optimizer.search import _fixed_pool_maximin, _maximin


def test_mixed_distance_symmetry_activation_and_derived_identity():
    assignments = [
        {"layer": .1, "supports": False, "interface": "a", "derived": 3},
        {"layer": .1, "supports": False, "interface": "b", "derived": 4},
        {"layer": .3, "supports": True, "interface": "b", "derived": 5},
        {"layer": .2, "supports": True, "interface": None, "derived": 6},
    ]
    parameters = (
        Parameter("layer", "number", (.1, .2, .3), "mm"),
        Parameter("supports", "nominal", (False, True)),
        Parameter("interface", "nominal", ("a", "b"), active_when=("supports", (True,))),
        Parameter("derived", "rank", (3, 4, 5, 6), derived=True),
    )
    distance = MixedDistance(assignments, parameters)
    table = np.asarray([distance.to(i) for i in range(4)])
    np.testing.assert_allclose(table, table.T)
    np.testing.assert_allclose(np.diag(table), 0)
    assert np.isfinite(table).all()
    assert table[0, 1] == 0
    assert table[0, 2] == 1
    np.testing.assert_allclose(table[2, 3], .5)
    assert MixedDistance(assignments, parameters, conditional=False).to(0)[1] > 0


def test_rank_scaling_and_incremental_choice():
    params = [Parameter("x", "rank", (0, 2, 10)), Parameter("y", "nominal", ("a", "b"))]
    data = [dict(x=x, y=y) for x, y in product(params[0].values, params[1].values)]
    distance = MixedDistance(data, params)
    assert distance.to(0)[2] == .25
    acquisition = Acquisition(distance)
    visits = [0, 5]
    for visit in visits:
        acquisition.observe(visit)
    np.testing.assert_allclose(acquisition.nearest, np.minimum(distance.to(0), distance.to(5)))
    assert acquisition.choose(np.ones(6, dtype=bool)) == 1


def test_vectorized_apms_preserves_reference_order_and_missing_value_behavior():
    domains = {"layer_height_mm": [.08, .16, .20, .24], "rotation": [[0, 0, 0], [90, 0, 0]]}
    data = [{"layer_height_mm": height, "rotation": rotation} for height, rotation in
            product(domains["layer_height_mm"], [None, *domains["rotation"]])]
    assert _fixed_pool_maximin(data[1:], data[:1], domains, 8) == _maximin(data[1:], data[:1], domains, 8)


def test_geometry_relevance_is_a_bounded_prior():
    p = Parameter("wall_generator", "nominal", ("classic", "arachne"))
    problem = Problem("separable", 3000)
    assert relevance([p], {}, problem.brief)[p.name] == 1
    assert relevance([p], {"thin_features": True}, problem.brief)[p.name] > 1


def test_common_pool_and_expense_caps(tmp_path):
    path = tmp_path / "experiment.json"
    instance(("dominated_pair", 3000, path, [("production", 3, None, ("random", "maximin", "apms_fixed_pool", "hybrid_fixed_pool")),
                                             ("shared", 32, 1., ("maximin",))]))
    data = json.loads(path.read_text())
    assert len(data["rows"]) == 5
    for row in data["rows"]:
        assert row["evaluations"] <= row["budget"]
        assert not row["invalid_selection"]
        stages = [row[x] for x in ("reference", "generated", "evaluated", "selected_seconds")]
        assert all(a <= b + 1e-9 for a, b in zip(stages, stages[1:]) if a is not None and b is not None)
        assert len({candidate[0] for candidate in row["trace"]}) == row["evaluations"]
    assert data["rows"][-1]["expense"] <= 1
    assert data["rows"][2]["evaluations"] > 1


def test_summary_rejects_missing_population_and_budget_overruns(tmp_path):
    family, seed = "separable", 3000
    suites = [("shared", 3, None, ("maximin", "adaptive"))]
    (tmp_path / "manifest.json").write_text(json.dumps({
        "families": [family], "seeds": [seed, seed + 1], "suites": suites, "split": "development", "identity": "test",
    }))
    shard = tmp_path / f"{family}-{seed}.json"
    instance((family, seed, shard, suites))
    with pytest.raises(ValueError, match="Missing 1 population"):
        summarize(tmp_path)
    summary = summarize(tmp_path, allow_incomplete=True)
    assert summary["completed_design_cells"] == 2
    assert summary["completed_instances"] == 1
    assert summary["missing_instances"] == [(family, seed + 1)]
    data = json.loads(shard.read_text())
    data["rows"][0]["evaluations"] = 4
    shard.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="Budget violation"):
        summarize(tmp_path, allow_incomplete=True)


def test_quality_floor_repair_does_not_authorize_ineligible_coarse_layer():
    problem = Problem("quality_floor", 3000)
    witnesses = quality_floor_witness(problem)
    assert all(witnesses.values()), witnesses


def test_incompatible_slicer_cache_reassesses_same_geometry(tmp_path):
    problem = Problem("cache_incompatible", 3000)
    witnesses = cache_compatibility_witness(problem, tmp_path)
    assert all(witnesses.values()), witnesses


def test_interaction_reserve_keeps_pair_after_both_singles_fail():
    keys = [(0, 0), (0, 1), (1, 0), (1, 1)]
    coverage = InteractionCoverage(keys, ((0, 1),))
    for index in (0, 1, 2):
        coverage.observe(index)
    assert coverage.trials == 0
    assert coverage.novelty().tolist() == [0, 0, 0, 1]
    coverage.observe(3)
    assert coverage.trials == 1
    assert not coverage.novelty().any()


def test_cost_aware_stopping_respects_quantity_and_coverage():
    for quantity, should_stop in ((1, True), (100, False)):
        progress = Progress(quantity)
        for index in range(4):
            progress.observe(index, (500, 5, 20, True, True))
        assert not progress.stop("adaptive", 20, .5, 0)
        assert progress.stop("adaptive", 20, .5, 1) == should_stop
        assert progress.heuristic_value(20, .5) < 0 if should_stop else progress.heuristic_value(20, .5) > 0


def test_comparison_matches_hybrid_realized_trials(tmp_path):
    path = tmp_path / "experiment.json"
    instance(("expensive_low_value", 3000, path, [("shared", 8, None,
              ("hybrid_fixed_pool", "matched_maximin", "matched_random", "matched_adaptive"))]))
    hybrid, *matched = json.loads(path.read_text())["rows"]
    assert hybrid["evaluations"] < 8
    assert all(row["evaluations"] == row["matched_realized_trials"] == hybrid["evaluations"] for row in matched)


@pytest.mark.parametrize("scenario", ["conflicting", "sparse", "unknown_geometry", "variant", "calibration", "quality"])
def test_protected_history_rejects_unreliable_guidance(scenario):
    problem = Problem("warm_start", 3000)
    baseline = problem.key(problem.baseline)
    candidates = [baseline, *(problem.key(config) for config in problem.domain() if problem.key(config) != baseline)]
    target, records, identity = synthetic_history(problem, candidates, scenario)
    assert guidance(target, records, candidates, identity, protected=True) == (None, 0)


def test_history_shrinkage_preserves_reasonable_guidance():
    problem = Problem("warm_start", 3000)
    baseline = problem.key(problem.baseline)
    candidates = [baseline, *(problem.key(config) for config in problem.domain() if problem.key(config) != baseline)]
    target, records, identity = synthetic_history(problem, candidates, "relevant")
    candidate, influence = guidance(target, records, candidates, identity, protected=True)
    assert candidate[:3] == problem.targets
    assert 0 < influence < 1
    assert guidance(target, [records[0]] * 20, candidates, identity, protected=True) == (None, 0)
