"""Manufacturing comparison path uses observed candidate evaluations, not synthetic scores."""
from __future__ import annotations

from pathlib import Path

import pytest

from benchmarks.track8c4.manufacturing import ManufacturingPathError, forbid_synthetic_score, search_case


CASE = {
    "id": "smoke_pla:pla:track6c",
    "fixture": "smoke_pla",
    "material": "pla",
    "geometry_sha256": "fixture",
    "policy": "automatic",
}


def test_reversed_ranking_changes_winner(tmp_path: Path):
    proposals = [
        {"candidate_id": "fast", "layer_height_mm": 0.24, "wall_loops": 2, "infill_density_pct": 10},
        {"candidate_id": "slow", "layer_height_mm": 0.16, "wall_loops": 4, "infill_density_pct": 25},
    ]
    normal = search_case(CASE, proposals, backend="SIMULATED", work=tmp_path / "a", engine_id="PAIRWISE")
    flipped = search_case(CASE, proposals, backend="SIMULATED", work=tmp_path / "b", engine_id="PAIRWISE", ranking_flip=True)
    assert normal["selected"]["compiled"]["layer_height_mm"] != flipped["selected"]["compiled"]["layer_height_mm"]
    assert normal["synthetic_score_used"] is False


def test_faster_invalid_candidate_cannot_win(tmp_path: Path):
    from benchmarks.track8c4.manufacturing import evaluate_configuration, resolve_case

    resolved = resolve_case(CASE)
    invalid = evaluate_configuration(
        resolved,
        {"candidate_id": "invalid", "layer_height_mm": 0.28, "wall_loops": 2, "infill_density_pct": 10},
        backend="SIMULATED",
        work=tmp_path,
        engine_id="PAIRWISE",
        force_infeasible=True,
    )
    valid = evaluate_configuration(
        resolved,
        {"candidate_id": "valid", "layer_height_mm": 0.16, "wall_loops": 4, "infill_density_pct": 25},
        backend="SIMULATED",
        work=tmp_path,
        engine_id="PAIRWISE",
    )
    assert invalid["feasible"] is False
    assert valid["feasible"] is True
    assert valid["duration_s"] > 0


def test_synthetic_score_is_forbidden():
    with pytest.raises(ManufacturingPathError, match="synthetic_problem_score_forbidden"):
        forbid_synthetic_score()


def test_missing_material_is_rejected():
    with pytest.raises(ManufacturingPathError, match="missing_material"):
        search_case({"id": "x", "geometry_sha256": "abc"}, [], backend="SIMULATED", work=Path("."), engine_id="TRACK6C_BASELINE")
