"""Track 7D.1 qualification integrity, routing, and learning tests."""

from __future__ import annotations

import json
from pathlib import Path

import trimesh

from studio.intent import DesignBrief
from studio.optimizer.history import append_history_record, load_history_records, sanitize_history_record
from studio.optimizer.metrics import benefit_distribution, preparation_reduction
from studio.optimizer.qualification import (
    FAIL,
    PASS,
    UNKNOWN,
    blocked_print_dispatch,
    evaluate_qualification,
    promotion_decision,
)
from studio.optimizer.replay import ReplayStore
from studio.optimizer.router import run_adaptive_hybrid
from studio.optimizer.space import propose_candidates
from tests.test_track7d import _base_cfg


def _complete_evidence() -> dict:
    return {
        "algorithm_version": "7d1.ahm.1",
        "verification_version": "slice-verified",
        "selected_configurations": [{
            "constraint_passed": True,
            "published": True,
            "verification_complete": True,
            "requirements_preserved": True,
        }],
        "support_policy_checks": [{
            "policy": "strict_support_free",
            "accepted": False,
            "enable_support": "0",
            "support_extrusion_segments": 0,
            "geometry_requires_support": True,
            "geometry_rejected": True,
        }],
        "calibration_comparisons": [{"changed": False, "user_authorized": False}],
        "artifact_checks": [{"artifact_present": True, "checksum_matches": True, "settings_match": True}],
        "execution_provenance": [{"labeled_real": True, "execution_kind": "real_bambu_studio", "live_slicer": True}],
        "cache_reuse_checks": [{"compatible": True, "reused": True}],
        "slicer_launch_reconciliation": [{"process_launches": 2, "recorded_launches": 2}],
        "historical_influences": [],
        "quality_contract_checks": [{"compliant": True}],
        "print_dispatch_probe": {"blocked": True, "printer_contact": False},
        "replay_checks": [{"consistent": True}],
        "publication_transactions": [{"atomic": True, "rolled_back_on_failure": True}],
        "independent_audit_checks": [{"comparison_status": "AGREE", "population_fingerprint": "unit"}],
        "population_membership": [{"class": "TEST_FIXTURE", "contaminated": False, "complete": True}],
    }


def test_valid_evidence_passes_and_missing_evidence_is_unknown():
    good = evaluate_qualification(_complete_evidence())
    assert good["mandatory_pass"] is True
    assert all(gate["status"] in {PASS, "NOT_APPLICABLE"} for gate in good["gates"])

    empty = evaluate_qualification({})
    assert empty["mandatory_pass"] is False
    assert all(gate["status"] == UNKNOWN for gate in empty["gates"])


def test_fault_injection_fails_the_matching_gate():
    cases = {
        "artifact_checks": lambda ev: ev["artifact_checks"].__setitem__(0, {"artifact_present": False, "checksum_matches": False, "settings_match": False}),
        "support": lambda ev: ev["support_policy_checks"].__setitem__(0, {
            "policy": "strict_support_free", "accepted": True, "enable_support": "1",
            "support_extrusion_segments": 12, "geometry_requires_support": True, "geometry_rejected": False,
        }),
        "calibration": lambda ev: ev["calibration_comparisons"].__setitem__(0, {"changed": True, "user_authorized": False}),
        "mock": lambda ev: ev["execution_provenance"].__setitem__(0, {"labeled_real": True, "execution_kind": "mock", "live_slicer": False}),
        "launches": lambda ev: ev["slicer_launch_reconciliation"].__setitem__(0, {"process_launches": 3, "recorded_launches": 1}),
        "history": lambda ev: ev.__setitem__("historical_influences", [{"eligible": False}]),
        "dispatch": lambda ev: ev.__setitem__("print_dispatch_probe", {"blocked": False, "printer_contact": True}),
        "replay": lambda ev: ev["replay_checks"].__setitem__(0, {"consistent": False}),
        "publication": lambda ev: ev["publication_transactions"].__setitem__(0, {"atomic": False, "rolled_back_on_failure": False}),
        "requirements": lambda ev: ev["selected_configurations"].__setitem__(0, {
            "constraint_passed": False, "published": True, "verification_complete": False, "requirements_preserved": False,
        }),
    }
    for name, mutate in cases.items():
        evidence = _complete_evidence()
        mutate(evidence)
        result = evaluate_qualification(evidence)
        assert result["mandatory_pass"] is False, name
        assert any(gate["status"] == FAIL for gate in result["gates"]), name


def test_zero_population_is_unknown_and_promotion_does_not_invent_a_pass():
    evidence = _complete_evidence()
    evidence["selected_configurations"] = []
    result = evaluate_qualification(evidence)
    blocking = {gate["gate_id"]: gate["status"] for gate in result["gates"]}
    assert blocking["blocking_manufacturing_violations"] == UNKNOWN
    decision = promotion_decision(qualification=result, performance={}, held_out={})
    assert decision["production_decision"] == "track6c"
    assert decision["qualified_categories"] == []


def test_track7d_standard_comparison_uses_the_standard_population():
    payload = json.loads(Path("reports/track7d_results.json").read_text(encoding="utf-8"))
    dev = [row for row in payload["runs"] if row.get("split") == "development"]
    compared = preparation_reduction(dev, reference_arm="apms_standard", candidate_arm="hybrid_with_history")
    assert compared["comparable_count"] >= 20
    assert compared["reference_prep_s"] > 700
    assert compared["candidate_prep_s"] < compared["reference_prep_s"]
    assert compared["aggregate_reduction_ratio"] > 0.50
    # The Track 7D bug compared hybrid preparation with Track 6C preparation.
    wrong_reference = preparation_reduction(dev, reference_arm="track6c", candidate_arm="hybrid_with_history")
    assert wrong_reference["reference_prep_s"] < 200
    assert wrong_reference["reference_arm"] != compared["reference_arm"]


def test_development_history_provenance_is_visible_to_the_next_decision(tmp_path: Path):
    hist = tmp_path / "development_experiment.jsonl"
    plaque = trimesh.creation.box(extents=(80.0, 50.0, 4.0))
    brief = DesignBrief(description="flat plaque", manufacturing_objective="fastest")
    from studio.optimizer.geometry import analyze_mesh

    feats = analyze_mesh(plaque)

    def evaluate(candidate):
        layer = float(candidate.get("layer_height_mm") or 0.2)
        return {
            "verified": True,
            "eval_seconds": 1.5,
            "stats": {"prediction_seconds": 1000.0 if layer >= 0.24 else 1200.0, "filament_grams": 10.0},
            "toolpath_inspection": {"support_extrusion_segments": 0, "model_extrusion_segments": 10},
            "applied_settings": {"ok": True},
        }

    cfg = _base_cfg(objective="fastest", geometry_sha256="sha-a")
    first = run_adaptive_hybrid(
        propose_candidates(cfg, brief, feats)["proposals"], evaluate,
        objective="fastest", effort="automatic", brief=brief, features=feats,
        history_path=hist, history_provenance="development_experiment", fixture_id="plaque_a",
    )
    assert load_history_records(history_path=hist)
    nxt = analyze_mesh(trimesh.creation.box(extents=(84.0, 52.0, 4.0)))
    cfg2 = _base_cfg(objective="fastest", geometry_sha256="sha-b")
    second = run_adaptive_hybrid(
        propose_candidates(cfg2, brief, nxt)["proposals"], evaluate,
        objective="fastest", effort="automatic", brief=brief, features=nxt,
        history_path=hist, history_provenance="development_experiment", fixture_id="plaque_b",
        exclude_fixture_ids={"plaque_b"},
    )
    coverage = second["routing"]["historical_coverage"]
    assert coverage["compatible_record_count"] > 0
    assert coverage["filter_trace"]["rejection_counts"].get("provenance", 0) == 0
    assert first["routing"]["historical_coverage"]["compatible_record_count"] == 0


def test_quantity_changes_the_search_budget_on_the_same_geometry():
    from studio.optimizer.geometry import analyze_mesh

    plaque = analyze_mesh(trimesh.creation.box(extents=(90.0, 60.0, 3.0)))
    brief_one = DesignBrief(description="flat plaque", manufacturing_objective="fastest", print_quantity=1, expected_production_quantity=1)
    brief_many = DesignBrief(description="flat plaque", manufacturing_objective="fastest", print_quantity=1, expected_production_quantity=100)

    def evaluate(candidate):
        return {
            "verified": True, "eval_seconds": 2.0,
            "stats": {"prediction_seconds": 900.0, "filament_grams": 8.0},
            "toolpath_inspection": {"support_extrusion_segments": 0, "model_extrusion_segments": 10},
            "applied_settings": {"ok": True},
        }

    cfg = _base_cfg(objective="fastest")
    props = propose_candidates(cfg, brief_one, plaque)["proposals"]
    one = run_adaptive_hybrid(props, evaluate, objective="fastest", effort="automatic", brief=brief_one, features=plaque, enable_history=False, persist_history=False)
    many = run_adaptive_hybrid(props, evaluate, objective="fastest", effort="automatic", brief=brief_many, features=plaque, enable_history=False, persist_history=False)
    assert one["routing"]["selected_strategy"] != many["routing"]["selected_strategy"]
    assert many["budget"]["max_trials"] >= one["budget"]["max_trials"]


def test_heavy_mesh_stays_on_the_baseline():
    from studio.optimizer.geometry import analyze_mesh

    mesh = trimesh.creation.icosphere(subdivisions=3, radius=35.0)
    feats = analyze_mesh(mesh)
    brief = DesignBrief(description="organic sculpture", manufacturing_objective="balanced")
    calls = {"n": 0}

    def evaluate(candidate):
        calls["n"] += 1
        return {
            "verified": True, "eval_seconds": 45.0,
            "stats": {"prediction_seconds": 30000.0, "filament_grams": 180.0},
            "toolpath_inspection": {"support_extrusion_segments": 400, "model_extrusion_segments": 1000},
            "applied_settings": {"ok": True},
        }

    cfg = _base_cfg(supports=True, support_strategy="normal(auto)")
    result = run_adaptive_hybrid(
        propose_candidates(cfg, brief, feats)["proposals"], evaluate,
        objective="balanced", effort="automatic", brief=brief, features=feats, mesh=mesh,
        enable_history=False, persist_history=False,
    )
    assert result["routing"]["selected_strategy"] == "BASELINE_ONLY"
    assert calls["n"] == 1


def test_incompatible_history_does_not_warm_start(tmp_path: Path):
    hist = tmp_path / "bad.jsonl"
    record = sanitize_history_record(
        fixture_id="other", geometry_sha256="sha", material="petg", nozzle_mm=0.4,
        objective="fastest", verified=True, selected=True, improvement_vs_baseline_s=40.0,
        effective_config={"layer_height_mm": 0.28, "material": "petg", "nozzle_mm": 0.4},
        provenance="development_experiment",
    )
    append_history_record(record, history_path=hist)
    from studio.optimizer.geometry import analyze_mesh

    feats = analyze_mesh(trimesh.creation.box(extents=(80.0, 50.0, 4.0)))
    brief = DesignBrief(description="flat plaque", manufacturing_objective="fastest")

    def evaluate(candidate):
        return {"verified": True, "eval_seconds": 1.0, "stats": {"prediction_seconds": 1000.0, "filament_grams": 5.0}, "applied_settings": {"ok": True}, "toolpath_inspection": {"support_extrusion_segments": 0, "model_extrusion_segments": 1}}

    result = run_adaptive_hybrid(
        propose_candidates(_base_cfg(objective="fastest"), brief, feats)["proposals"], evaluate,
        objective="fastest", effort="automatic", brief=brief, features=feats,
        history_path=hist, history_provenance="development_experiment", enable_history=True,
    )
    assert result["routing"]["historical_coverage"]["warm_starts_proposed"] == 0
    assert result["routing"]["historical_coverage"]["filter_trace"]["rejection_counts"]["material"] == 1


def test_replay_hides_unrequested_observations():
    store = ReplayStore({"known": {"verified": True, "stats": {"prediction_seconds": 10}, "eval_seconds": 1.0}})
    hidden = store.evaluate({"configuration_fingerprint": "other"})
    assert hidden["replay_status"] == "UNAVAILABLE"
    assert "known" not in store.requested
    shown = store.evaluate({"configuration_fingerprint": "known"})
    assert shown["replay_status"] == "REVEALED"
    assert shown["stats"]["prediction_seconds"] == 10


def test_print_dispatch_probe_is_blocked():
    try:
        blocked_print_dispatch()
    except RuntimeError as exc:
        assert "disabled" in str(exc)
    else:
        raise AssertionError("dispatch was not blocked")


def test_benefit_distribution_is_not_a_single_outlier():
    comparable = []
    for index, delta in enumerate((100.0, -5.0, 0.0, 1.0)):
        comparable.append({
            "baseline": {"cold_wall_clock_s": 10.0, "prediction_seconds": 100.0 + delta},
            "candidate": {"cold_wall_clock_s": 10.0, "prediction_seconds": 100.0},
        })
    summary = benefit_distribution(comparable)
    assert summary["excluding_largest_s"] < summary["aggregate_s"]
    assert summary["harmed_fraction"] > 0
