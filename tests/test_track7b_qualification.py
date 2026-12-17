"""Track 7B.1 qualification defect regression tests."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from studio.optimizer.track7a_bench import _compute_regret
from studio.qualification.fixtures import optional_local_projects
from studio.workstation import _check_expected_outcomes, _statuses, run_harness


def _ok_slice(time_s: float = 45.0, grams: float = 11.0) -> dict:
    return {
        "verified": True,
        "stats": {"prediction_seconds": time_s, "filament_grams": grams},
        "applied_settings": {"ok": True, "missing": [], "mismatches": []},
        "toolpath_inspection": {"support_extrusion_segments": 0, "ironing_extrusion_segments": 0},
        "sliced_3mf": "fake.3mf",
        "artifact_sha256": "sha123",
        "settings_fingerprint": "fp123",
    }


def test_canonical_effort_caps_preserved_when_budget_none(tmp_path_factory) -> None:
    tmp_path = tmp_path_factory.mktemp("t7b")
    def mock_slicer(project_dir: Path, *, artifact_path: Path, manufacturing_config: dict, **kwargs) -> dict:
        if artifact_path.stem == "unsupported_island" and manufacturing_config.get("support_policy") == "strict_support_free":
            raise RuntimeError("strict_support_free geometry review required: floating_region")
        return _ok_slice(time_s=round(20.0 / float(manufacturing_config.get("layer_height_mm", 0.20)), 2))

    rep = run_harness(
        tmp_path / "caps.json",
        budget=None,
        mode="full",
        pipeline="isolated",
        slicer=mock_slicer,
    )
    assert rep["exit_code"] == 0
    caps = {r["arm"]: r["max_trials"] for r in rep["slicing_runs"]}
    assert caps["track6c"] == 1
    assert caps["apms_quick"] == 3
    assert caps["apms_standard"] == 8
    assert caps["apms_exceptional"] == 18


def test_production_pipeline_uses_planner_and_assess_for_pla_and_petg(tmp_path_factory) -> None:
    tmp_path = tmp_path_factory.mktemp("t7b")
    seen_materials: set[str] = set()
    seen_variants: set[str] = set()

    def mock_slicer(project_dir: Path, *, artifact_path: Path, manufacturing_config: dict, **kwargs) -> dict:
        seen_materials.add(str(manufacturing_config.get("material")))
        seen_variants.add(str(manufacturing_config.get("filament_variant")))
        return _ok_slice()

    rep = run_harness(
        tmp_path / "prod.json",
        budget=3,
        mode="smoke",
        pipeline="production",
        materials=("pla", "petg"),
        slicer=mock_slicer,
    )
    assert rep["exit_code"] == 0
    assert seen_materials == {"pla", "petg"}
    assert "Generic PETG" in seen_variants
    # Production mode detects floating_region on unsupported_island via real assess()
    island_rows = [r for r in rep["slicing_runs"] if r["fixture"] == "unsupported_island"]
    assert island_rows
    assert all(r["rejection_code"] == "floating_region" for r in island_rows)
    assert all(any("floating_region" in b for b in (r.get("geometry_blockers") or [])) for r in island_rows)


def test_mock_checkpoint_rejected_by_real_resume_and_status_guard(tmp_path_factory, monkeypatch) -> None:
    tmp_path = tmp_path_factory.mktemp("t7b")
    def mock_slicer(project_dir: Path, *, artifact_path: Path, manufacturing_config: dict, **kwargs) -> dict:
        if artifact_path.stem == "unsupported_island":
            raise RuntimeError("strict_support_free geometry review required: floating_region")
        return _ok_slice()

    report_path = tmp_path / "res.json"
    mock_rep = run_harness(report_path, budget=3, mode="smoke", pipeline="isolated", slicer=mock_slicer)
    assert mock_rep["statuses"]["slicer_run"] == "MOCK_VERIFIED"
    assert mock_rep["statuses"]["real_slicer_verified"] is False

    # Simulate resuming in real mode (no mock slicer): checkpoint must be invalidated, never reused
    monkeypatch.setattr("studio.workstation.discover_studio", lambda: {"executable": __file__, "version": "02.09.02.65"})
    with patch("studio.workstation.slice_artifact", return_value=_ok_slice()) as real_mock:
        real_rep = run_harness(report_path, budget=3, mode="smoke", resume=True, pipeline="isolated")
    assert real_rep["resumed_from_checkpoint"] is False
    assert "execution_kind mismatch" in str(real_rep.get("checkpoint_invalidated_reason"))
    assert real_mock.called

    # Also test _statuses refuses REAL_SLICER_VERIFIED if any row is contaminated
    contaminated = [{"fixture": "flat_plaque", "arm": "track6c", "verified": True, "execution_kind": "mock", "slicer_version": "02.09.02.65"}]
    st = _statuses("smoke", True, False, True, contaminated, {"apms_beats_legacy_on_held_out_families": True}, slicer_version="02.09.02.65")
    assert st["real_slicer_verified"] is False


def test_negative_regret_fails_loudly_and_allows_tiny_float_tolerance() -> None:
    assert _compute_regret(10.0, 10.0, context="exact") == 0.0
    assert _compute_regret(10.0 - 5e-7, 10.0, context="float_noise") == 0.0
    with pytest.raises(ValueError, match="Benchmark integrity failure"):
        _compute_regret(9.5, 10.0, context="broken_reference")


def test_expected_failure_requires_specific_rejection_code() -> None:
    bad_exc = [{"fixture": "unsupported_island", "verified": False, "rejection_code": "slicer_exception"}]
    assert _check_expected_outcomes(bad_exc) is False
    bad_missing = [{"fixture": "unsupported_island", "verified": False, "rejection_code": "missing_profile"}]
    assert _check_expected_outcomes(bad_missing) is False
    good = [{"fixture": "unsupported_island", "verified": False, "rejection_code": "floating_region"}]
    assert _check_expected_outcomes(good) is True


def test_optional_local_projects_reports_saturn_and_f1_when_present() -> None:
    rows = {r["name"]: r for r in optional_local_projects()}
    assert "saturn_v_rocket_body" in rows
    assert "original_f1_engine_cluster" in rows
    assert "corrected_f1_engine_cluster" in rows
    assert "dragon" in rows
