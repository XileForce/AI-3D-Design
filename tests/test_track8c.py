"""Track 8C tests: observer, lifecycle, evidence, inspection, resources, feedback, generator, challengers, rejections."""

from __future__ import annotations

import io
import json
import threading
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from benchmarks.track7e.rejections import classify_rejection, is_expected_geometry_rejection
from studio.experience.retrieval import classify_outcome_dimensions, retrieve_shadow_advice
from studio.experience.service import open_store, record_feedback
from studio.inspection.layers import geometry_expectations, temporal_change, usability
from studio.inspection.ollama import validate_structured_response
from studio.inspection.resources import compute_resource_policy
from studio.inspection.service import fuse_evidence
from studio.observation.configuration import ObservationConfig
from studio.observation.evidence import enforce_retention, store_frame
from studio.observation.lifecycle import PrintLifecycle
from studio.observation.recovery import acquire_lock, release_lock
from studio.observation.repository import ObservationRepository
from studio.observation.scheduler import CaptureScheduler
from studio.observation.telemetry import backoff_delay
from studio.optimizer.capabilities_8c import recommend_dynamic_ironing, summarize_registry
from studio.optimizer.challengers_8c import (
    evaluate_stopping_decision,
    select_extra_trees_smbo,
    select_hierarchical_pairwise,
    select_pairwise,
)
from studio.optimizer.generator import (
    canonical_config_key,
    extract_active_features,
    generate_hierarchical_candidates,
    refine_after_observations,
)


def _make_jpeg(brightness: int = 128, size: tuple[int, int] = (480, 360), noise: int = 35, seed: int = 1) -> bytes:
    rng = np.random.default_rng(seed)
    arr = np.clip(rng.normal(brightness, noise, (size[1], size[0], 3)), 0, 255).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="JPEG", quality=90)
    return buf.getvalue()


class _Brief:
    support_policy = "strict_support_free"
    material = "pla"


def test_lifecycle_separates_connectivity_and_guards_100_percent():
    lc = PrintLifecycle()
    r1 = lc.apply({"state": "PRINTING", "progress": 10, "task_name": "part_a", "timestamp": 10}, now=10)
    assert r1["new_job"] is True and lc.state == "PRINTING"

    # Temporary disconnect preserves active print state
    r2 = lc.apply({"kind": "disconnect", "timestamp": 12}, now=12)
    assert r2["state"] == "PRINTING" and r2["connectivity"] == "OFFLINE"

    # Out-of-order / duplicate timestamp ignored
    r3 = lc.apply({"state": "IDLE", "timestamp": 11}, now=13)
    assert r3["changed"] is False and lc.state == "PRINTING"

    # Progress 100 while status still running -> COMPLETION_PENDING, never COMPLETED
    r4 = lc.apply({"state": "PRINTING", "progress": 100, "timestamp": 20}, now=20)
    assert lc.state == "COMPLETION_PENDING" and lc.printer_reported_complete is False

    # Terminal completion never implies confirmed physical success
    r5 = lc.apply({"state": "COMPLETED", "progress": 100, "timestamp": 25}, now=25)
    assert lc.state == "COMPLETED" and lc.printer_reported_complete is True
    assert lc.confirmed_physical_success is False

    # Conflicting terminal state -> OUTCOME_UNKNOWN
    r6 = lc.apply({"state": "FAILED", "timestamp": 26}, now=26)
    assert lc.state == "OUTCOME_UNKNOWN" and len(lc.conflicts) == 1

    # Missing completion event (active -> IDLE) -> OUTCOME_UNKNOWN
    lc2 = PrintLifecycle()
    lc2.apply({"state": "PRINTING", "progress": 50, "timestamp": 1}, now=1)
    lc2.apply({"state": "IDLE", "timestamp": 2}, now=2)
    assert lc2.state == "OUTCOME_UNKNOWN"


def test_evidence_dedup_corruption_and_retention(tmp_path: Path):
    good = _make_jpeg(seed=1)
    bad = b"not-an-image"
    res1 = store_frame(tmp_path, "occ-1", good, state="PRINTING", min_free_disk_mb=1.0)
    res2 = store_frame(tmp_path, "occ-1", good, state="PRINTING", min_free_disk_mb=1.0)
    res_bad = store_frame(tmp_path, "occ-1", bad, state="PRINTING", min_free_disk_mb=1.0)
    assert res1["saved"] is True
    assert res2["duplicate"] is True and res2["status"] == "DEDUPLICATED"
    assert res_bad["saved"] is False and res_bad["status"] == "CORRUPT_FRAME"

    # Protected frames survive retention expiration
    store_frame(tmp_path, "occ-1", _make_jpeg(seed=2), state="FAILED", protected=True, min_free_disk_mb=1.0)
    ret = enforce_retention(tmp_path, max_storage_mb=1024.0, retention_days=0.0, now=time.time() + 1000)
    assert ret["removed_count"] >= 1
    assert any(p.exists() for p in (tmp_path / "occ-1" / "frames").glob("*.jpg"))


def test_lock_prevents_duplicate_worker_and_backoff_bounded(tmp_path: Path):
    l1 = acquire_lock(tmp_path, worker_id="w1")
    l2 = acquire_lock(tmp_path, worker_id="w2", pid=999999)
    assert l1["acquired"] is True
    assert l2["acquired"] is False
    assert release_lock(tmp_path, worker_id="w2") is False
    assert release_lock(tmp_path, worker_id="w1") is True
    assert 1.0 <= backoff_delay(0) <= 4.0
    assert backoff_delay(20) <= 60.0


def test_scheduler_and_repository_alerts(tmp_path: Path):
    cfg = ObservationConfig(first_layer_interval_s=30, normal_interval_s=180, post_completion_delay_s=60)
    sch = CaptureScheduler()
    d1 = sch.evaluate(state="PREPARING", previous_state="IDLE", progress=0, layer=0, now=100, cfg=cfg)
    assert d1.should_capture and d1.is_keyframe
    sch.record_capture(100, state="PREPARING", progress=0, reason=d1.reason)
    d2 = sch.evaluate(state="COMPLETED", previous_state="COMPLETION_PENDING", progress=100, layer=50, now=200, cfg=cfg)
    assert d2.should_capture and d2.protected
    d3 = sch.evaluate(state="IDLE", previous_state="COMPLETED", progress=100, layer=50, now=265, cfg=cfg)
    assert d3.should_capture and d3.reason == "post_completion_followup"

    repo = ObservationRepository(tmp_path)
    a1 = repo.record_alert({"occurrence_id": "occ-1", "category": "visual_anomaly", "fusion_state": "REPEATED_ANOMALY"})
    a2 = repo.record_alert({"occurrence_id": "occ-1", "category": "visual_anomaly", "fusion_state": "REPEATED_ANOMALY"})
    assert a1["recorded"] is True and a2["deduplicated"] is True
    ack = repo.acknowledge_alert(a1["alert"]["alert_id"], false_positive=True)
    assert ack["ok"] is True and ack["alert"]["false_positive"] is True


def test_inspection_stages_fusion_and_schema():
    a = _make_jpeg(brightness=130, seed=10)
    b = _make_jpeg(brightness=130, seed=10)
    c = _make_jpeg(brightness=40, seed=11)
    qa = usability(a)
    assert qa["usable"] is True
    tc_same = temporal_change(a, b)
    assert tc_same["frozen_frame"] is True
    tc_diff = temporal_change(a, c)
    assert tc_diff["kind"] in {"moderate_change", "large_visible_change"}
    geom = geometry_expectations({"design_revision_id": "rev1", "material": "pla"})
    assert geom["dimensional_inspection_allowed"] is False

    ok, errs = validate_structured_response({
        "image_quality": "GOOD", "visibility": "PARTIAL", "assessment": "INSUFFICIENT_EVIDENCE",
        "findings": [], "supporting_observations": [], "contradictory_observations": [],
        "limitations": [], "recommended_followup": [],
    })
    assert ok and not errs
    bad_ok, bad_errs = validate_structured_response({"assessment": "WRONG"})
    assert not bad_ok and len(bad_errs) > 0

    # Frozen frame abstains instead of escalating
    f1 = fuse_evidence(quality=qa, temporal=tc_same, model_output={"assessment": "POSSIBLE_ANOMALY"})
    assert f1["assessment"] == "INSUFFICIENT_EVIDENCE" and f1["escalate_alert"] is False
    # Corroborated non-duplicate frame escalates
    f2 = fuse_evidence(
        quality=qa, temporal=tc_diff,
        model_output={"assessment": "POSSIBLE_ANOMALY"},
        previous_inspections=[{"assessment": "POSSIBLE_ANOMALY", "correlated_duplicate": False}],
    )
    assert f2["assessment"] == "REPEATED_ANOMALY" and f2["escalate_alert"] is True


def test_resource_policies_gaming_and_simulated_vram():
    gaming = compute_resource_policy("AUTOMATIC", simulated_vram_mb=16303, gaming_override=True)
    assert gaming.effective_mode == "GAMING" and gaming.allow_multimodal is False and gaming.max_cpu_workers == 2
    rtx5060 = compute_resource_policy("AUTOMATIC", simulated_vram_mb=8192, gaming_override=False)
    assert rtx5060.band == "restricted" and rtx5060.simulated is True and rtx5060.allow_bulk_slicing is False
    cpu = compute_resource_policy("AUTOMATIC", hardware={"vram_mb": None}, gaming_override=False)
    assert cpu.band == "cpu_only" and cpu.allow_multimodal is False and cpu.cpu_fallback_allowed is True


def test_experience_concurrent_retries_and_shadow_retrieval(tmp_path: Path):
    store = open_store(tmp_path / "exp", profile="evaluation")
    results = []

    def _submit():
        results.append(record_feedback(
            store,
            candidates=[],
            identity={"project_id": "p", "submission_id": "same-sub", "occurrence_id": "occ-1"},
            rating="good",
            text="nice print",
        ))

    threads = [threading.Thread(target=_submit) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    ids = {r["physical_print_id"] for r in results}
    assert len(ids) == 1

    dims = classify_outcome_dimensions({"printer_reported_complete": True, "quick_rating": None, "print_completed": 1})
    assert dims["PRINTER_REPORTED_COMPLETION"] is True
    assert dims["CONFIRMED_PHYSICAL_SUCCESS"] is False

    advice = retrieve_shadow_advice(
        {"material_variant": "pla_aero", "nozzle_mm": 0.4},
        [
            {"material_variant": "pla_aero", "nozzle_mm": 0.4, "quick_rating": "poor", "synthetic": False},
            {"material_variant": "pla_aero", "nozzle_mm": 0.4, "quick_rating": "excellent", "synthetic": True},
        ],
    )
    assert advice["sample_size"] == 1 and advice["historical_influence_applied"] is False


def test_hierarchical_generator_refinement_and_challengers():
    cfg = {"material": "pla", "nozzle_mm": 0.4, "layer_height_mm": 0.2, "wall_loops": 2, "support_policy": "strict_support_free"}
    feats = {"inferred": {"top_horizontal_area_mm2": 400.0, "overhang_area_mm2": 50.0, "min_wall_mm": 2.0}}
    gen = generate_hierarchical_candidates(cfg, _Brief(), feats, capacity=16)
    assert "A_baseline" in gen["stages_present"]
    assert gen["accounting"]["pairwise_coverage_ratio"] > 0.0
    assert all(not p.get("supports") for p in gen["proposals"])
    keys_set = {canonical_config_key(p) for p in gen["proposals"]}
    assert len(keys_set) == len(gen["proposals"])

    active = extract_active_features(cfg, _Brief(), feats)
    refined = refine_after_observations(
        [{**gen["proposals"][0], "objective": 100.0}],
        {"layer_height_mm": [0.16, 0.20, 0.24], "wall_loops": [2, 3, 4]},
        active,
        seen_keys=keys_set,
        max_new=3,
    )
    assert all(r["stage"] == "E_sequential_refinement" for r in refined)

    pool = gen["proposals"]
    keys = ["layer_height_mm", "wall_loops", "infill_density_pct", "brim_type", "ironing_type", "wall_generator"]
    vals = [1000.0 - 10.0 * i for i in range(len(pool))]
    ev = lambda i: vals[i]
    p_res = select_pairwise(pool, keys, ev, 6)
    h_res = select_hierarchical_pairwise(pool, keys, ev, 6)
    s_res = select_extra_trees_smbo(pool, keys, ev, 6, seed=7)
    assert p_res["eval_count"] <= 6 and h_res["eval_count"] <= 6 and s_res["eval_count"] <= 6
    stop = evaluate_stopping_decision(remaining_budget=2, expected_improvement_s=1.0, eval_cost_s=10.0, quantity=1, coverage_ratio=0.9)
    assert stop["stop"] is True


def test_typed_rejections_and_capabilities():
    assert is_expected_geometry_rejection({"error": "strict_support_free overhang violated"}, {"STRICT_SUPPORT_FREE_VIOLATION"}) is True
    assert is_expected_geometry_rejection({"error": "material profile missing"}, {"STRICT_SUPPORT_FREE_VIOLATION"}) is False
    assert classify_rejection({"error": "required variant unavailable"})["is_dependency_failure"] is True
    assert recommend_dynamic_ironing(exposed_top_area_mm2=500, material="pla_aero", surface_intent="visual")["enable"] is False
    assert recommend_dynamic_ironing(exposed_top_area_mm2=500, material="pla", surface_intent="visual")["enable"] is True
    assert summarize_registry()["total"] >= 20
