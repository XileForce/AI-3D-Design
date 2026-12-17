"""Comprehensive Track 7D regression and acceptance test suite (Phases 2-16)."""

from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

import pytest
import trimesh

from studio.intent import DesignBrief, DesignRequest, brief_from_request, interpret_quantity_intent, normalize_manufacturing_engine
from studio.optimizer.cache import decision_key, evaluation_key, load_report, store_report
from studio.optimizer.capabilities import CAPABILITY_MATRIX, UNSUPPORTED
from studio.optimizer.compiler import compile_configuration
from studio.optimizer.contract import effort_budget
from studio.optimizer.economics import break_even_quantity, effective_production_quantity, evaluate_batch_economics
from studio.optimizer.flags import AHM_TRACK7D_VERSION, AHM_VERSION, ENGINES, normalize_engine
from studio.optimizer.geometry import analyze_mesh
from studio.optimizer.history import (
    append_history_record,
    load_history_records,
    query_compatible_history,
    retrieve_historical_guidance,
    sanitize_history_record,
)
from studio.optimizer.metrics import compute_comparative_metrics, reconcile_track7c_results
from studio.optimizer.opportunity import assess_opportunities
from studio.optimizer.router import run_adaptive_hybrid
from studio.optimizer.search import run_apms
from studio.optimizer.similarity import extract_similarity_vector, geometry_similarity
from studio.optimizer.space import propose_candidates
from studio.physical_outcomes import append_physical_outcome, create_outcome_from_slice_report, load_physical_outcomes
from studio.slicer_telemetry import record_slicer_event, slicer_telemetry_scope


def _base_cfg(**overrides):
    raw = {
        "material": "pla",
        "filament_variant": "Bambu PLA Basic",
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
        "process_settings": [],
    }
    raw.update(overrides)
    compiled = compile_configuration(raw, {"family": "baseline", "name": "baseline"})
    compiled["baseline_shell_thickness_mm"] = dict(compiled["shell_thickness_mm"])
    return compiled


# --- Phase 2: Telemetry, Metrics Reconciliation & Cache Integrity ---

def test_slicer_telemetry_distinguishes_events():
    with slicer_telemetry_scope(request_id="req-test-1", purpose="unit_test") as sess:
        record_slicer_event("REAL_SLICER_INVOCATION", candidate_fingerprint="c1", runtime_s=2.5, exit_code=0)
        record_slicer_event("REAL_SLICER_RETRY", candidate_fingerprint="c1", retry_count=1, runtime_s=2.0, exit_code=0)
        record_slicer_event("CACHE_HIT", candidate_fingerprint="c2", artifact_identity="sha123")
        record_slicer_event("MOCK_EVALUATION", candidate_fingerprint="c3", runtime_s=0.01, exit_code=0)
        record_slicer_event("GEOMETRY_REJECTION", candidate_fingerprint="c4", error_class="floating_region")
        s = sess.summary()
    assert s["total_real_launches"] == 2
    assert s["real_slicer_invocations"] == 1
    assert s["real_slicer_retries"] == 1
    assert s["cache_hits"] == 1
    assert s["mock_evaluations"] == 1
    assert s["geometry_rejections"] == 1


def test_canonical_metrics_reconciles_track7c():
    rec = reconcile_track7c_results()
    assert rec["population"]["comparable_count"] == 27
    assert rec["totals"]["baseline_print_s"] == 95284.0
    assert rec["totals"]["candidate_print_s"] == 94716.0
    assert rec["totals"]["reference_print_s"] == 94648.0
    assert abs(rec["totals"]["baseline_prep_s"] - 125.79) < 0.05
    assert abs(rec["totals"]["candidate_prep_s"] - 335.23) < 0.05
    assert abs(rec["totals"]["reference_prep_s"] - 679.85) < 0.05
    assert rec["opportunity_retention"]["opportunity_count"] == 8
    assert rec["opportunity_retention"]["retained_count"] == 6
    assert abs(rec["opportunity_retention"]["retention_by_count"] - 0.75) < 1e-4
    assert len(rec["sensitivity"]) == 6


def test_cache_separates_physical_and_policy_and_blocks_mock(tmp_path: Path):
    ek1 = evaluation_key("geom1", "cand1", "02.09.02.65", "verified", execution_kind="real")
    ek_mock = evaluation_key("geom1", "cand1", "02.09.02.65", "verified", execution_kind="mock")
    assert ek1 != ek_mock
    dk1 = decision_key(ek1, "balanced", "k1", "o1", algorithm_version="7d.ahm.1")
    dk2 = decision_key(ek1, "balanced", "k1", "o1", algorithm_version="7c.apms.1")
    assert dk1 != dk2  # policy changed, physical slice key unchanged

    store_report(tmp_path, "fp_mock", {"verified": True, "live_slicer": False})
    assert load_report(tmp_path, "fp_mock", require_live_slicer=True) is None
    assert load_report(tmp_path, "fp_mock", require_live_slicer=False) is not None


# --- Phase 3 & 4: AHM Routing, Baseline Preservation & Opportunity Assessment ---

def test_ahm_routes_heavy_low_opportunity_to_baseline_only():
    brief = DesignBrief(description="detailed dragon sculpture", manufacturing_objective="balanced")
    mesh = trimesh.creation.icosphere(subdivisions=3, radius=35.0)
    feats = analyze_mesh(mesh)
    cfg = _base_cfg(supports=True, support_strategy="normal(auto)")
    props = propose_candidates(cfg, brief, feats)["proposals"]

    calls = 0
    def slow_eval(c):
        nonlocal calls
        calls += 1
        return {
            "verified": True,
            "eval_seconds": 45.0,
            "stats": {"prediction_seconds": 30000.0, "filament_grams": 180.0},
            "toolpath_inspection": {"support_extrusion_segments": 500, "model_extrusion_segments": 10000},
            "applied_settings": {"ok": True},
        }

    res = run_adaptive_hybrid(
        props, slow_eval, objective="balanced", effort="automatic", brief=brief,
        features=feats, mesh=mesh, persist_history=False, enable_history=False,
    )
    assert res["routing"]["selected_strategy"] == "BASELINE_ONLY"
    assert calls == 1  # Never re-slices baseline!
    assert res["selected"]["fingerprint"] == res["baseline_fingerprint"]


def test_ahm_preserves_baseline_when_challengers_fail_or_regress():
    brief = DesignBrief(description="flat plaque", manufacturing_objective="fastest")
    plaque = trimesh.creation.box(extents=(80.0, 50.0, 4.0))
    feats = analyze_mesh(plaque)
    cfg = _base_cfg(objective="fastest")
    props = propose_candidates(cfg, brief, feats)["proposals"]

    def eval_fn(c):
        if c.get("family") == "baseline":
            return {
                "verified": True, "eval_seconds": 1.8,
                "stats": {"prediction_seconds": 1200.0, "filament_grams": 12.0},
                "toolpath_inspection": {"support_extrusion_segments": 0, "model_extrusion_segments": 1000},
                "applied_settings": {"ok": True},
            }
        return {"verified": False, "error": "challenger failed", "eval_seconds": 1.5}

    res = run_adaptive_hybrid(
        props, eval_fn, objective="fastest", effort="automatic", brief=brief,
        features=feats, mesh=plaque, persist_history=False, enable_history=False,
    )
    assert res["status"] == "selected"
    assert res["selected"]["fingerprint"] == res["baseline_fingerprint"]


def test_ahm_rejects_invalid_baseline_with_manufacturing_review():
    brief = DesignBrief(description="strict part", support_policy="strict_support_free")
    cfg = _base_cfg(support_policy="strict_support_free", supports=False)

    def bad_eval(c):
        return {"verified": False, "error": "floating_region", "eval_seconds": 0.5}

    res = run_adaptive_hybrid(
        [cfg], bad_eval, objective="balanced", effort="automatic", brief=brief,
        features={}, persist_history=False, enable_history=False,
    )
    assert res["status"] == "constraints_unmet"
    assert res["routing"]["selected_strategy"] == "MANUFACTURING_REVIEW"
    assert res["selected"] is None


def test_opportunity_assessment_classifies_plaque_and_locks_strength():
    plaque = trimesh.creation.box(extents=(80.0, 50.0, 4.0))
    feats = analyze_mesh(plaque)
    brief_fast = DesignBrief(description="flat plaque", manufacturing_objective="fastest")
    opp_fast = assess_opportunities(_base_cfg(objective="fastest"), brief_fast, feats, observed_baseline_s=2.0, baseline_print_s=1400.0)
    assert opp_fast["opportunities"]["layer_height_mm"]["classification"] == "HIGH_VALUE"

    brief_str = DesignBrief(description="heavy bracket", manufacturing_objective="strength", expected_loads="20 kg")
    opp_str = assess_opportunities(_base_cfg(objective="strength"), brief_str, feats, observed_baseline_s=2.0, baseline_print_s=1400.0)
    assert opp_str["opportunities"]["wall_loops"]["classification"] == "LOCKED"
    assert opp_str["opportunities"]["infill_pattern"]["classification"] == "LOCKED"


# --- Phase 5: Batch Production Economics & Intent ---

def test_quantity_intent_and_batch_economics():
    req = DesignRequest(project_name="clips", description="Design a clip that I can print 50 copies of", filament_cost_per_kg=25.0)
    brief = brief_from_request(req)
    assert brief.print_quantity == 50
    qinfo = effective_production_quantity(brief)
    assert qinfo["effective_quantity"] == 50

    be = break_even_quantity(90.0, 15.0)
    assert be["break_even_quantity"] == 6

    econ_1 = evaluate_batch_economics(additional_prep_s=120.0, baseline_print_s=1000.0, selected_print_s=970.0, quantity=1)
    econ_5 = evaluate_batch_economics(additional_prep_s=120.0, baseline_print_s=1000.0, selected_print_s=970.0, quantity=5)
    econ_100 = evaluate_batch_economics(additional_prep_s=120.0, baseline_print_s=1000.0, selected_print_s=970.0, baseline_mass_g=20.0, selected_mass_g=19.0, quantity=100, filament_cost_per_kg=20.0)
    assert econ_1["net_time_benefit_s"] == -90.0
    assert econ_5["net_time_benefit_s"] == 30.0
    assert econ_100["net_time_benefit_s"] == 2880.0
    assert econ_100["estimated_material_cost_saved"] == 2.0


# --- Phase 6: Historical Learning, Similarity, Contamination & Genuine Learning ---

def test_similarity_prevents_organic_matching_mechanical_enclosure():
    box = trimesh.creation.box(extents=(80.0, 50.0, 40.0))
    sphere = trimesh.creation.icosphere(subdivisions=3, radius=30.0)
    f_mech = analyze_mesh(box)
    f_org = analyze_mesh(sphere)
    v_mech = extract_similarity_vector(f_mech, purpose_kind="precision", behaviors=["thin_wall_enclosure"])
    v_org = extract_similarity_vector(f_org, purpose_kind="decorative", behaviors=["curved_organic_sculpture"])
    sim = geometry_similarity(v_mech, v_org)
    assert sim["purpose_compatible"] is False
    assert sim["similarity"] < 0.6


def test_genuine_historical_learning_vs_control_and_incompatibility(tmp_path: Path):
    """Phase 6.7: Empty history -> optimize related objects -> persist -> new object retrieves & improves vs control."""
    hist_db = tmp_path / "hist.sqlite"
    plaque1 = trimesh.creation.box(extents=(80.0, 50.0, 4.0))
    plaque2 = trimesh.creation.box(extents=(90.0, 55.0, 4.5))
    plaque3 = trimesh.creation.box(extents=(85.0, 52.0, 4.2))
    brief = DesignBrief(description="decorative plaque", manufacturing_objective="fastest")

    def oracle_eval(c):
        lh = float(c.get("layer_height_mm") or 0.20)
        # 0.24mm is faster (1300s vs 1450s)
        t = 1300.0 if lh >= 0.24 else (1600.0 if lh <= 0.16 else 1450.0)
        return {
            "verified": True, "eval_seconds": 2.0,
            "stats": {"prediction_seconds": t, "filament_grams": 11.5},
            "toolpath_inspection": {"support_extrusion_segments": 0, "model_extrusion_segments": 1000},
            "applied_settings": {"ok": True},
        }

    # 1. Empty history run
    assert load_history_records(history_path=hist_db) == []
    for idx, m in enumerate((plaque1, plaque2)):
        feats = analyze_mesh(m)
        cfg = _base_cfg(geometry_sha256=f"sha_p{idx}", objective="fastest")
        props = propose_candidates(cfg, brief, feats)["proposals"]
        run_adaptive_hybrid(
            props, oracle_eval, objective="fastest", effort="standard", brief=brief,
            features=feats, mesh=m, history_path=hist_db, enable_history=True,
            persist_history=True, history_provenance="user_production", fixture_id=f"p{idx}",
        )

    # Also add an incompatible PETG record that must NOT contaminate PLA
    incompat = sanitize_history_record(
        fixture_id="petg_obj", geometry_sha256="sha_petg", geometry_features=analyze_mesh(plaque1),
        material="petg", nozzle_mm=0.4, objective="fastest", effective_config={"layer_height_mm": 0.12},
        verified=True, selected=True, improvement_vs_baseline_s=500.0, provenance="user_production",
    )
    append_history_record(incompat, history_path=hist_db, use_sqlite=True)

    # 2. Present new related PLA plaque3
    feats3 = analyze_mesh(plaque3)
    cfg3 = _base_cfg(geometry_sha256="sha_p3", objective="fastest")
    props3 = propose_candidates(cfg3, brief, feats3)["proposals"]

    trials_with_hist = []
    def tracked_eval_hist(c):
        trials_with_hist.append(c.get("family"))
        return oracle_eval(c)

    res_hist = run_adaptive_hybrid(
        props3, tracked_eval_hist, objective="fastest", effort="automatic", brief=brief,
        features=feats3, mesh=plaque3, history_path=hist_db, enable_history=True,
        persist_history=False, history_provenance="user_production",
    )
    res_ctrl = run_adaptive_hybrid(
        props3, oracle_eval, objective="fastest", effort="automatic", brief=brief,
        features=feats3, mesh=plaque3, enable_history=False, persist_history=False,
    )
    assert res_hist["routing"]["historical_coverage"]["relevant_geometry_count"] >= 2
    assert res_hist["routing"]["selected_strategy"] == "HISTORICAL_WARM_START"
    assert "historical_warm_start" in trials_with_hist
    assert res_hist["budget"]["new_trials"] <= res_ctrl["budget"]["new_trials"]
    assert res_hist["selected"]["objectives"]["time_s"]["value"] == 1300.0


def test_misleading_history_reduces_confidence():
    plaque = trimesh.creation.box(extents=(80.0, 50.0, 4.0))
    feats = analyze_mesh(plaque)
    cfg = _base_cfg()
    brief = DesignBrief(description="plaque")
    bad_recs = [
        sanitize_history_record(
            fixture_id=f"bad_{i}", geometry_sha256=f"sha_bad_{i}", geometry_features=feats,
            material="pla", nozzle_mm=0.4, objective="balanced", effective_config={"layer_height_mm": 0.16},
            verified=False, rejection_reason="failed", selected=False, provenance="user_production",
        )
        for i in range(3)
    ]
    g = retrieve_historical_guidance(feats, brief, cfg, bad_recs)
    assert g["misleading_risk"] is True
    assert g["confidence"] == 0.0


# --- Phase 7: Opportunity-Aware Stopping (Overhang Regression) ---

def test_opportunity_aware_stopping_does_not_miss_late_promising_family():
    brief = DesignBrief(description="overhang bracket", manufacturing_objective="balanced")
    cfg = _base_cfg()
    # Create proposals where first 3 non-baseline candidates do NOT improve,
    # and the 4th (infill_density_pct) saves 35s!
    p1 = compile_configuration(cfg, {"layer_height_mm": 0.16, "family": "diverse", "name": "lh_fine"})
    p2 = compile_configuration(cfg, {"wall_loops": 2, "family": "diverse", "name": "walls_2"})
    p3 = compile_configuration(cfg, {"infill_pattern": "cubic", "family": "diverse", "name": "pat_cubic"})
    p4 = compile_configuration(cfg, {"infill_density_pct": 15, "family": "diverse", "name": "infill_15"})
    for p in (p1, p2, p3, p4):
        p["baseline_shell_thickness_mm"] = dict(cfg["shell_thickness_mm"])

    def eval_fn(c):
        if c.get("infill_density_pct") == 15:
            t = 1457.0
        else:
            t = 1492.0
        return {
            "verified": True, "eval_seconds": 2.0,
            "stats": {"prediction_seconds": t, "filament_grams": 5.0},
            "toolpath_inspection": {"support_extrusion_segments": 0, "model_extrusion_segments": 500},
            "applied_settings": {"ok": True},
        }

    res = run_apms(
        [cfg, p1, p2, p3, p4], eval_fn, objective="balanced",
        budget=effort_budget("automatic"), brief=brief, features={},
    )
    assert res["selected"]["objectives"]["time_s"]["value"] == 1457.0


# --- Phase 8 & 13 & 15: Capabilities, Rollback & Track 8 Physical Outcomes ---

def test_capability_matrix_and_engine_rollback():
    assert CAPABILITY_MATRIX["variable_layer_height"]["status"] == UNSUPPORTED
    assert set(ENGINES) == {"track6c", "apms", "hybrid"}
    assert normalize_engine("hybrid") == "hybrid"
    assert normalize_manufacturing_engine("ahm") == "hybrid"
    assert AHM_VERSION == "7d2.ahm.1"
    assert AHM_TRACK7D_VERSION == "7d.ahm.1"


def test_track8_physical_outcome_stays_independent_from_slice_verification(tmp_path: Path):
    rep = {
        "project": "demo",
        "artifact_sha256": "abc123",
        "sliced_3mf_sha256": "def456",
        "settings_fingerprint": "set789",
        "stats": {"prediction_seconds": 1200.0, "filament_grams": 10.0},
        "configuration": {"nozzle_mm": 0.4, "layer_height_mm": 0.2},
    }
    out = create_outcome_from_slice_report(rep, print_completed=True, actual_print_duration_s=1310.0, user_satisfaction=5)
    assert out.actual_material_g is None  # Unknown preserved as None
    assert out.evidence_class == "physical_print_outcome"
    p = tmp_path / "phys.jsonl"
    append_physical_outcome(out, path=p)
    loaded = load_physical_outcomes(path=p)
    assert len(loaded) == 1
    assert loaded[0]["sliced_3mf_sha256"] == "def456"
