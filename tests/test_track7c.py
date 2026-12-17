"""Track 7C regression & acceptance tests: cost-aware optimization, relevance, capabilities, history, cache, and parity."""

from __future__ import annotations

import json
import time
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
import trimesh

from studio.intent import DesignBrief, normalize_manufacturing_effort
from studio.optimizer.capabilities import (
    CAPABILITY_MATRIX,
    PRODUCTION_VERIFIED,
    REAL_SLICER_VERIFIED,
    SUPPORTED_AND_VERIFIED,
    UNSUPPORTED,
    should_search_ironing,
)
from studio.optimizer.compiler import compile_configuration
from studio.optimizer.contract import effort_budget
from studio.optimizer.cost_model import estimate_evaluation_cost_s, recommend_automatic_effort, screen_candidate_multifidelity
from studio.optimizer.flags import APMS_VERSION, PRODUCTION_ENGINE, TRACK7A_APMS_VERSION
from studio.optimizer.geometry import analyze_mesh, classify_manufacturing_behavior, classify_parameter_relevance
from studio.optimizer.history import append_history_record, load_history_records, query_compatible_history, sanitize_history_record
from studio.optimizer.search import run_apms
from studio.optimizer.space import propose_candidates
from studio.workstation import _external_profile_digest, run_harness


def _cfg(**updates) -> dict:
    raw = {
        "material": "pla",
        "nozzle_mm": 0.4,
        "layer_height_mm": 0.20,
        "wall_loops": 4,
        "top_shell_layers": 5,
        "bottom_shell_layers": 4,
        "infill_density_pct": 20,
        "infill_pattern": "gyroid",
        "seam_position": "aligned",
        "brim_type": "auto_brim",
        "support_strategy": "none",
        "supports": False,
        "support_policy": "automatic",
        "objective": "balanced",
        "locked_structural": None,
        "advanced_settings": {
            "overrides": {
                "ironing_type": "no ironing",
                "enable_wrapping_detection": "1",
                "interlocking_beam": "0",
                "wall_generator": "classic",
            }
        },
        "process_settings": [
            {"key": "layer_height", "value": "0.20", "status": "supported"},
            {"key": "wall_loops", "value": "4", "status": "supported"},
            {"key": "top_shell_layers", "value": "5", "status": "supported"},
            {"key": "sparse_infill_density", "value": "20%", "status": "supported"},
        ],
    }
    raw.update(updates)
    c = compile_configuration(raw, {"family": "baseline", "name": "baseline"})
    c["baseline_shell_thickness_mm"] = dict(c["shell_thickness_mm"])
    return c


def test_effort_selection_automatic_and_cli_normalization() -> None:
    assert normalize_manufacturing_effort("automatic") == "automatic"
    assert normalize_manufacturing_effort("auto") == "automatic"
    b = effort_budget("automatic")
    assert b["max_trials"] == 18
    assert b["dynamic"] is True
    assert PRODUCTION_ENGINE == "track6c"


def test_geometry_features_behavior_classification_and_relevance() -> None:
    plaque = trimesh.creation.box(extents=(80.0, 50.0, 4.0))
    plaque.apply_translation((0.0, 0.0, 2.0))
    feats = analyze_mesh(plaque)
    inf = feats["inferred"]
    assert inf["largest_contiguous_top_area_mm2"] >= 3900.0
    assert inf["build_height_mm"] == pytest.approx(4.0)
    assert "inclination_distribution" in inf

    brief = DesignBrief(description="Decorative display plaque", manufacturing_objective="balanced")
    beh = classify_manufacturing_behavior(feats, brief)
    assert "flat_decorative_object" in beh["classifications"]
    assert "large_horizontal_finish_surface" in beh["classifications"]

    rel = classify_parameter_relevance(_cfg(), brief, feats)
    assert rel["ironing_type"]["relevance"] == "HIGH_RELEVANCE"
    assert rel["nozzle_temperature"]["relevance"] == "LOCKED"
    assert rel["variable_layer_height"]["relevance"] == "INAPPLICABLE"


def test_cost_prediction_automatic_effort_and_adaptive_stopping() -> None:
    # Expensive dragon-like heavy mesh (~45s baseline) -> automatic stops early (EVALUATION_COST_TOO_HIGH or cap <= 2)
    heavy_feats = {
        "inferred": {
            "triangle_count": 120000,
            "extents_mm": [100.0, 100.0, 180.0],
            "build_height_mm": 180.0,
            "overhang_severity_ratio": 0.25,
            "curved_surface_pct": 60.0,
            "top_horizontal_area_mm2": 10.0,
            "largest_contiguous_top_area_mm2": 10.0,
        },
        "semantic": {},
    }
    brief = DesignBrief(description="Dragon sculpture", manufacturing_objective="balanced")
    base = _cfg(supports=True, support_strategy="tree_auto")
    rec_heavy = recommend_automatic_effort(brief, heavy_feats, base, observed_baseline_s=45.0)
    assert rec_heavy["max_trials"] <= 2

    # Fast plaque (~5s baseline) -> automatic allows broader exploration
    plaque_feats = {
        "inferred": {
            "triangle_count": 12,
            "extents_mm": [80.0, 50.0, 4.0],
            "build_height_mm": 4.0,
            "overhang_severity_ratio": 0.0,
            "curved_surface_pct": 0.0,
            "top_horizontal_area_mm2": 4000.0,
            "largest_contiguous_top_area_mm2": 4000.0,
        },
        "semantic": {},
    }
    rec_fast = recommend_automatic_effort(brief, plaque_feats, _cfg(), observed_baseline_s=5.0)
    assert rec_fast["max_trials"] >= 5

    # Run APMS with automatic budget on expensive evaluator -> stops early
    proposals = propose_candidates(base, brief, heavy_feats)["proposals"]

    def slow_eval(c: dict) -> dict:
        return {
            "verified": True,
            "eval_seconds": 45.0,
            "stats": {"prediction_seconds": 33869.0, "filament_grams": 184.2},
            "applied_settings": {"ok": True, "missing": [], "mismatches": []},
            "toolpath_inspection": {"support_extrusion_segments": 17000},
        }

    res = run_apms(proposals, slow_eval, objective="balanced", budget=effort_budget("automatic"), brief=brief, features=heavy_feats)
    assert res["budget"]["new_trials"] <= 2
    assert res["stopping_reason"] in {"EVALUATION_COST_TOO_HIGH", "BASELINE_SUFFICIENT"}
    assert "optimization_summary" in res


def test_capability_matrix_and_geometry_aware_ironing() -> None:
    assert CAPABILITY_MATRIX["ironing_type"]["status"] in {SUPPORTED_AND_VERIFIED, REAL_SLICER_VERIFIED, PRODUCTION_VERIFIED}
    assert CAPABILITY_MATRIX["ironing_type"]["legacy_status"] == SUPPORTED_AND_VERIFIED
    assert CAPABILITY_MATRIX["variable_layer_height"]["status"] == UNSUPPORTED
    ok, _ = should_search_ironing({"inferred": {"largest_contiguous_top_area_mm2": 30.0}}, DesignBrief(description="box"), _cfg())
    assert ok is False
    ok2, _ = should_search_ironing({"inferred": {"largest_contiguous_top_area_mm2": 400.0}}, DesignBrief(description="plaque"), _cfg())
    assert ok2 is True


def test_history_db_sanitization_and_leakage_prevention(tmp_path: Path) -> None:
    hpath = tmp_path / "hist.jsonl"
    rec1 = sanitize_history_record(
        fixture_id="held_out_1",
        material="petg",
        nozzle_mm=0.4,
        objective="balanced",
        slicer_version="02.09.02.65",
        prediction_seconds=1200.0,
        filament_grams=15.0,
        verified=True,
        selected=True,
    )
    rec2 = sanitize_history_record(
        fixture_id="train_plaque",
        material="petg",
        nozzle_mm=0.4,
        objective="balanced",
        slicer_version="02.09.02.65",
        prediction_seconds=1400.0,
        filament_grams=11.0,
        verified=True,
        selected=True,
    )
    append_history_record(rec1, history_path=hpath)
    append_history_record(rec2, history_path=hpath)
    loaded = load_history_records(history_path=hpath)
    assert len(loaded) == 2
    filtered = query_compatible_history(loaded, material="petg", nozzle_mm=0.4, exclude_fixture_ids={"held_out_1"})
    assert [r["fixture_id"] for r in filtered] == ["train_plaque"]


def test_cold_cache_isolation_and_profile_digest_invalidation(tmp_path_factory, monkeypatch) -> None:
    tmp_path = tmp_path_factory.mktemp("t7c")
    d1 = _external_profile_digest(("pla",), "02.09.02.65", "production", "cold")
    d2 = _external_profile_digest(("pla", "petg"), "02.09.02.65", "production", "cold")
    assert d1 != d2

    def mock_slicer(project_dir: Path, *, artifact_path: Path, manufacturing_config: dict, **kwargs) -> dict:
        if artifact_path.stem == "unsupported_island":
            raise RuntimeError("strict_support_free geometry review required: floating_region")
        return {
            "verified": True,
            "stats": {"prediction_seconds": 100.0, "filament_grams": 10.0},
            "applied_settings": {"ok": True, "missing": [], "mismatches": []},
            "toolpath_inspection": {"support_extrusion_segments": 0},
        }

    report_path = tmp_path / "iso.json"
    rep = run_harness(report_path, budget=3, mode="smoke", pipeline="isolated", cache_mode="cold", slicer=mock_slicer)
    assert rep["exit_code"] == 0
    # Mutate saved profile_content_digest -> resume MUST invalidate checkpoint
    state_path = report_path.with_suffix(".state.json")
    st = json.loads(state_path.read_text(encoding="utf-8"))
    st["profile_content_digest"] = "stale_digest"
    state_path.write_text(json.dumps(st), encoding="utf-8")
    resumed = run_harness(report_path, budget=3, mode="smoke", resume=True, pipeline="isolated", cache_mode="cold", slicer=mock_slicer)
    assert resumed["resumed_from_checkpoint"] is False
    assert "profile_content_digest" in str(resumed.get("checkpoint_invalidated_reason"))
