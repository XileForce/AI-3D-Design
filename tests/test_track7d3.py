"""Track 7D.3 regression tests for the qualification repairs."""

from __future__ import annotations

from pathlib import Path

import trimesh

from benchmarks.track7d2.held_out_geometries import build_hinged_retaining_clip
from studio.assessment import assess
from studio.optimizer.evidence_collector import resolve_authorized_filament_calibration
from studio.optimizer.metrics import (
    classify_unnecessary_search,
    compute_opportunity_retention,
    total_slicer_launch_reduction,
    unnecessary_search_reduction,
)
from studio.optimizer.qualification import promotion_decision
from studio.optimizer.flags import PRODUCTION_ENGINE, resolve_engine
from studio.slicer import compile_brim_type, resolve_filament_preset


def test_generic_and_hf_petg_profiles_stay_distinct(tmp_path: Path):
    filament = tmp_path / "filament"
    filament.mkdir()
    (filament / "Generic PETG @BBL H2D.json").write_text('{"filament_flow_ratio": "0.95", "name": "Generic PETG"}', encoding="utf-8")
    (filament / "Bambu PETG HF @BBL H2D 0.4 nozzle.json").write_text('{"filament_flow_ratio": "0.95", "name": "Bambu PETG HF"}', encoding="utf-8")
    bare = resolve_filament_preset("petg", nozzle_mm=0.4, system_dir=tmp_path)
    generic = resolve_filament_preset("petg", filament_variant="Generic PETG", nozzle_mm=0.4, system_dir=tmp_path)
    hf = resolve_filament_preset("petg", filament_variant="Bambu PETG HF", nozzle_mm=0.4, system_dir=tmp_path)
    missing = resolve_filament_preset("petg", filament_variant="Bambu PETG Does Not Exist", nozzle_mm=0.4, system_dir=tmp_path)
    assert bare["resolved"] is True
    assert bare["preset"] == "Generic PETG @BBL H2D.json"
    assert bare["substitution"] is None
    assert generic["preset"] == bare["preset"]
    assert hf["resolved"] is True
    assert "PETG HF" in hf["preset"]
    assert hf["preset"] != bare["preset"]
    assert missing["resolved"] is False
    assert missing["substitution"] == "explicit_variant_unavailable"


def test_embedded_petg_hf_calibration_matches_the_nozzle_preset(tmp_path: Path):
    filament = tmp_path / "filament"
    filament.mkdir()
    (filament / "Bambu PETG HF @BBL H2D 0.4 nozzle.json").write_text(
        '{"filament_flow_ratio": "0.95", "name": "Bambu PETG HF"}',
        encoding="utf-8",
    )
    cal = resolve_authorized_filament_calibration(
        "petg",
        nozzle_mm=0.4,
        embedded_preset="Bambu PETG HF @BBL H2D 0.4 nozzle",
        system_dir=tmp_path,
    )
    assert cal["resolved"] is True
    assert cal["identity_source"] == "embedded_profile"
    assert cal["values"]["filament_flow_ratio"] == "0.95"
    assert cal["substitution"] is None


def test_outer_brim_compiles_to_supported_outer_only_and_unknown_values_do_not():
    compiled = compile_brim_type("outer_brim")
    assert compiled["status"] == "supported"
    assert compiled["applied"] == "outer_only"
    rejected = compile_brim_type("outer_brim_custom")
    assert rejected["status"] == "unsupported"
    assert rejected["applied"] is None


def test_saturn_body_tall_contact_does_not_block_support_free(tmp_path: Path):
    rocket = Path("projects/saturn_v_180_petg/exports/stl/rocket_body.stl")
    if not rocket.is_file():
        return
    report = assess(
        tmp_path,
        rocket,
        "saturn-7d3",
        {"material": "petg", "nozzle_mm": 0.4, "layer_height_mm": 0.2, "support_policy": "strict_support_free", "objective": "balanced"},
    )
    assert not any("bed_contact_stability" in item for item in report["blockers"])


def test_hinged_clip_is_not_a_floating_shell_and_still_has_a_real_lip(tmp_path: Path):
    mesh = build_hinged_retaining_clip()
    path = tmp_path / "clip.stl"
    mesh.export(path)
    report = assess(
        tmp_path,
        path,
        "clip-7d3",
        {"material": "pla", "nozzle_mm": 0.4, "layer_height_mm": 0.2, "support_policy": "strict_support_free", "objective": "balanced"},
    )
    joined = " ".join(report["blockers"])
    assert "floating_region" not in joined
    assert "horizontal_lip" in joined


def test_launch_reduction_is_not_the_unnecessary_search_metric():
    assert total_slicer_launch_reduction(68, 38) == round((68 - 38) / 68, 6)
    reference = [{"verified": True, "actual_slicer_launches": 5, "cold_wall_clock_s": 16.0, "routing": {}}]
    candidate = [{
        "verified": True,
        "actual_slicer_launches": 4,
        "cold_wall_clock_s": 10.0,
        "routing": {"selected_strategy": "TARGETED_SEARCH", "expected_net_benefit_s": 40.0, "highest_opportunity": "MODERATE_VALUE"},
    }]
    reduction = unnecessary_search_reduction(reference, candidate)
    assert reduction["unknown_decision_justification"] is True
    assert reduction["unnecessary_launch_reduction"] is None
    assert classify_unnecessary_search(reference[0])["decision_justification"] == "UNKNOWN"
    assert classify_unnecessary_search(candidate[0])["decision_time_justified"] is True


def test_ironing_removal_is_not_a_required_opportunity():
    baseline = {"prediction_seconds": 2800.0, "toolpath_ironing_segments": 4000, "cold_wall_clock_s": 5.0, "verified": True}
    reference = {"prediction_seconds": 1800.0, "toolpath_ironing_segments": 0, "cold_wall_clock_s": 12.0, "verified": True}
    candidate = {"prediction_seconds": 2700.0, "toolpath_ironing_segments": 4000, "cold_wall_clock_s": 8.0, "verified": True}
    retention = compute_opportunity_retention([{
        "fixture": "panel",
        "material": "pla",
        "baseline": baseline,
        "candidate": candidate,
        "reference": reference,
    }])
    assert retention["opportunity_count"] == 0


def test_unspecified_engine_uses_the_conservative_production_default_and_hybrid_stays_selectable():
    assert PRODUCTION_ENGINE == "track6c"
    assert resolve_engine(None, "") == "track6c"
    assert resolve_engine("hybrid", "") == "hybrid"
    assert resolve_engine("track6c", "hybrid") == "track6c"
    assert resolve_engine(None, "hybrid") == "hybrid"


def test_incomplete_performance_evidence_cannot_promote_hybrid():
    decision = promotion_decision(
        qualification={"mandatory_pass": True},
        performance={"median_prep_reduction_vs_automatic": 0.4},
        held_out={"constraint_violations": 0},
    )
    assert decision["production_decision"] == "track6c"
    assert decision["option"] == "A"
