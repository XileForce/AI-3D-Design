import json
from itertools import product

import numpy as np
import pytest

from benchmarks.track7e2.experiment import instance
from benchmarks.track7e2.problems import Problem, cache_compatibility_witness, quality_floor_witness
from benchmarks.track7e2.summarize import summarize
from studio.optimizer.diversity import Acquisition, MixedDistance, Parameter, relevance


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
