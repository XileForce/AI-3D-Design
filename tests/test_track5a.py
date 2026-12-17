"""Track 5A regression tests covering all 18 Phase 1 integration & reliability fixes."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest
import trimesh


def _make_box_stl(path: Path, extents=(40.0, 40.0, 40.0)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    m = trimesh.creation.box(extents=extents)
    m.apply_translation([0.0, 0.0, extents[2] / 2.0])
    m.export(path)
    return path


def test_comfy_free_vram_protects_active_jobs_and_frees_when_idle() -> None:
    from studio.comfy_client import free_comfy_vram

    with patch("studio.comfy_client.ComfyClient._request") as mock_req:
        mock_req.return_value = {"queue_running": [["id1"]], "queue_pending": []}
        res_busy = free_comfy_vram("http://127.0.0.1:8188")
        assert res_busy["freed"] is False
        assert "refusing" in res_busy["reason"].lower()

        mock_req.side_effect = [
            {"queue_running": [], "queue_pending": []},
            {},
        ]
        res_idle = free_comfy_vram("http://127.0.0.1:8188")
        assert res_idle["freed"] is True


def test_vision_localhost_only_and_model_aware_vram_and_gpu_placement() -> None:
    from studio.vision import (
        _vision_base_url,
        discover_vision_backend,
        required_vram_for_model,
        verify_ollama_gpu_placement,
    )

    with pytest.raises(ValueError):
        _vision_base_url("http://192.168.1.50:11434")
    with pytest.raises(ValueError):
        _vision_base_url("https://api.example.com")
    assert _vision_base_url("http://127.0.0.1:11434") == "http://127.0.0.1:11434"
    assert _vision_base_url("http://localhost:11434") == "http://localhost:11434"

    assert required_vram_for_model("qwen3.5:9b") >= 6800

    # Reject when free VRAM is below model-aware threshold (e.g. 3000 MB < 6800 MB).
    with (
        patch("studio.vision._query_free_vram_mb", return_value=3000),
        patch("studio.vision._http_json", return_value={"models": [{"name": "qwen3.5:9b"}]}),
        patch("studio.vision.verify_ollama_gpu_placement", return_value={"verified": False, "reason": "not resident"}),
    ):
        avail = discover_vision_backend(preferred_model="qwen3.5:9b", require_gpu=True)
        assert avail.available is False
        assert "3000 MB" in avail.reason

    with (
        patch("studio.vision._query_free_vram_mb", return_value=3000),
        patch("studio.vision._http_json", return_value={"models": [{"name": "qwen3.5:9b", "digest": "abc"}]}),
        patch("studio.vision.verify_ollama_gpu_placement", return_value={"verified": True, "gpu_fraction": 0.99}),
    ):
        resident = discover_vision_backend(preferred_model="qwen3.5:9b", require_gpu=True)
        assert resident.available is True

    with patch("studio.vision._http_json", return_value={"models": [{"name": "qwen3.5:9b", "size": 6_000_000_000, "size_vram": 0}]}):
        pl = verify_ollama_gpu_placement(model_id="qwen3.5:9b")
        assert pl["verified"] is False

    with patch("studio.vision._http_json", return_value={"models": [{"name": "qwen3.5:9b", "size": 6_000_000_000, "size_vram": 5_800_000_000}]}):
        partial = verify_ollama_gpu_placement(model_id="qwen3.5:9b")
        assert partial["verified"] is False
        assert partial["gpu_fraction"] < 0.98

    with patch("studio.vision._http_json", return_value={"models": [{"name": "qwen3.5:9b", "size": 6_000_000_000, "size_vram": 5_950_000_000}]}):
        pl_ok = verify_ollama_gpu_placement(model_id="qwen3.5:9b")
        assert pl_ok["verified"] is True
        assert pl_ok["partial_cpu_offload"] is False


def test_vision_cache_key_respects_digest_images_and_reference_order() -> None:
    from studio.vision import vision_cache_key

    k1 = vision_cache_key(
        geometry_sha256="geom1",
        reference_sha256s=["refA", "refB"],
        render_config_sha256="rc1",
        requirements_sha256="req1",
        model_id="qwen3.5:9b",
        model_settings={"num_ctx": 4096},
        model_digest="digest1",
        image_sha256s=["img1", "img2"],
    )
    k_reordered = vision_cache_key(
        geometry_sha256="geom1",
        reference_sha256s=["refB", "refA"],
        render_config_sha256="rc1",
        requirements_sha256="req1",
        model_id="qwen3.5:9b",
        model_settings={"num_ctx": 4096},
        model_digest="digest1",
        image_sha256s=["img1", "img2"],
    )
    k_diff_digest = vision_cache_key(
        geometry_sha256="geom1",
        reference_sha256s=["refA", "refB"],
        render_config_sha256="rc1",
        requirements_sha256="req1",
        model_id="qwen3.5:9b",
        model_settings={"num_ctx": 4096},
        model_digest="digest2",
        image_sha256s=["img1", "img2"],
    )
    assert k1 != k_reordered
    assert k1 != k_diff_digest


def test_evaluate_candidate_visually_handles_timeout_gracefully(tmp_path: Path) -> None:
    from studio.critic import build_acceptance_criteria, evaluate_candidate_visually
    from studio.vision import VisionAvailability

    stl = _make_box_stl(tmp_path / "model.stl")
    crit = build_acceptance_criteria("A 40 mm box", routing_method="parametric_cad")
    avail = VisionAvailability(available=True, backend="ollama", base_url="http://127.0.0.1:11434", model_id="qwen3.5:9b", model_version="abc123")

    with (
        patch("studio.critic.prepare_gpu_for_vision", return_value={}),
        patch("studio.critic.discover_vision_backend", return_value=avail),
        patch("studio.critic.invoke_vision_json", side_effect=TimeoutError("VLM timed out")),
    ):
        res = evaluate_candidate_visually(
            stl,
            candidate_id="c1",
            criteria=crit,
            eval_dir=tmp_path / "eval",
            require_gpu=True,
        )
    assert res["available"] is False
    assert res["review_status"] == "incomplete"
    assert "timed out" in res["incomplete_reason"].lower()


def test_ranking_penalizes_unreviewed_respects_blinded_and_excludes_rejected_guard() -> None:
    from studio.candidates import select_best_candidate

    base = {
        "eligible": True,
        "readiness": "GEOMETRY_VALIDATED",
        "design_fidelity_status": "NO_MEANINGFUL_DAMAGE",
        "model": "trellis2",
        "seed": 1,
        "stats": {"components": 1},
        "checks": [],
        "reference_fidelity": {"observed_view_silhouette_iou": 0.85, "aspect_agreement": 0.95},
    }
    unreviewed = {**base, "candidate_id": "unreviewed", "visual_review": {"available": False, "review_status": "unavailable"}}
    reviewed_clean = {**base, "candidate_id": "reviewed_clean", "visual_review": {"available": True, "severity": "none", "confirmed_findings": [], "mandatory_requirements_failed": [], "critic_qualification": {"qualified": True}}}
    rejected_corr = {**reviewed_clean, "candidate_id": "rejected_corr", "rejected_by_correction_guard": True}

    sel = select_best_candidate([unreviewed, reviewed_clean, rejected_corr])
    assert sel["selected"] == "reviewed_clean"
    assert "rejected_corr" in sel["rejected"]
    failed_mandatory = {
        **reviewed_clean,
        "candidate_id": "failed_mandatory",
        "visual_review": {**reviewed_clean["visual_review"], "mandatory_requirements_failed": ["wheel_count"]},
    }
    gated = select_best_candidate([failed_mandatory, reviewed_clean], require_visual_clearance=True)
    assert gated["selected"] == "reviewed_clean"
    assert "failed_mandatory" in gated["rejected"]
    unverified_only = select_best_candidate([unreviewed], require_visual_clearance=True)
    assert unverified_only["selected"] is None
    assert unverified_only["automatic_acceptance"] is False

    # Blinded comparison winner breaks ties between equally clean reviewed candidates.
    a = {**reviewed_clean, "candidate_id": "cand_a", "blinded_comparison_winner": False}
    b = {**reviewed_clean, "candidate_id": "cand_b", "blinded_comparison_winner": True}
    sel_ab = select_best_candidate([a, b])
    assert sel_ab["selected"] == "cand_b"


def test_mandatory_requirements_enforced_independently_and_unsupported_actions_reported(tmp_path: Path) -> None:
    from studio.corrector import is_candidate_improvement, run_bounded_correction_loop

    orig = {"candidate_id": "orig", "eligible": True, "design_fidelity_status": "NO_MEANINGFUL_DAMAGE"}
    orig_eval = {"available": True, "severity": "major", "confirmed_findings": [{"f": 1}, {"f": 2}], "mandatory_requirements_failed": [], "critic_qualification": {"qualified": True}}
    rev = {"candidate_id": "rev", "eligible": True, "design_fidelity_status": "NO_MEANINGFUL_DAMAGE"}
    # Fewer total findings (2 -> 1), but introduced a NEW mandatory requirement failure -> MUST reject!
    rev_eval = {"available": True, "severity": "major", "confirmed_findings": [{"f": 1}], "mandatory_requirements_failed": ["wheel_count"], "critic_qualification": {"qualified": True}}

    improved, reason = is_candidate_improvement(orig, orig_eval, rev, rev_eval)
    assert improved is False
    assert "mandatory" in reason.lower()

    # Unsupported action explicitly logged in correction_history.json.
    loop_res = run_bounded_correction_loop(
        tmp_path,
        orig,
        {**orig_eval, "recommended_correction": "adjust_orientation"},
        quality_mode="standard",
        apply_action_fn=lambda action, cand, it: {"unsupported_action": True, "reason": f"{action} unsupported"},
        evaluate_fn=lambda c: orig_eval,
    )
    hist = json.loads((tmp_path / "reports" / "correction_history.json").read_text(encoding="utf-8"))
    assert hist["history"][0]["unsupported"] is True
    assert loop_res["best_candidate"]["candidate_id"] == "orig"


def test_selected_orientation_preserves_previous_on_slice_failure(tmp_path: Path) -> None:
    from studio.slicer import publish_selected_orientation

    proj = tmp_path / "orient-proj"
    stl = _make_box_stl(proj / "exports" / "stl" / "mesh.stl")
    (proj / "project.json").write_text(
        json.dumps({"name": "orient-proj", "published_revision": "rev-good", "slice_verified": True}),
        encoding="utf-8",
    )

    with patch("studio.slicer.slice_artifact", side_effect=RuntimeError("CLI crashed")):
        with pytest.raises(RuntimeError, match="previous prepared project preserved"):
            publish_selected_orientation(proj, stl, rotation_deg=(90.0, 0.0, 0.0), slice_after=True)

    man_after = json.loads((proj / "project.json").read_text(encoding="utf-8"))
    assert man_after["published_revision"] == "rev-good"
    assert man_after["slice_verified"] is True


def test_standard_mode_runs_visual_review_and_stamps_published_revision(tmp_path: Path) -> None:
    from studio.intent import DesignRequest
    from studio.orchestrator import execute_design_request

    proj = tmp_path / "std-car"
    ref_img = tmp_path / "ref.png"
    from PIL import Image
    Image.new("RGB", (64, 64), (120, 120, 120)).save(ref_img)

    stl = _make_box_stl(proj / "exports" / "stl" / "previous.stl", extents=(70.0, 180.0, 50.0))
    staged = _make_box_stl(proj / ".cache" / "staging" / "staged" / "exports" / "stl" / "mesh.stl", extents=(70.0, 200.0, 50.0))
    from studio.fingerprint import file_sha256

    staged_sha = file_sha256(staged)
    (proj / "project.json").write_text(
        json.dumps({
            "name": "std-car",
            "project_type": "generative",
            "published_revision": "rev-previous",
            "manufacturing_artifact": "exports/stl/previous.stl",
            "manufacturing_checksum": file_sha256(stl),
            "published_readiness": "GEOMETRY_VALIDATED",
            "design_fidelity_status": "NO_MEANINGFUL_DAMAGE",
        }),
        encoding="utf-8",
    )
    mesh = {
        "staged": True,
        "published": False,
        "print_stl": str(staged),
        "stl_sha256": staged_sha,
        "manifest_fields": {"published_revision": "rev-std-final", "manufacturing_checksum": staged_sha},
    }
    req = DesignRequest(
        project_name="std-car",
        slice_after=False,  # This test stages visual review without publishing files.
        description="A 1967 Camaro model car",
        quality_mode="standard",
        size_mm=180.0,
        dimension_axis="length",
        references=[str(ref_img)],
    )
    with (
        patch("studio.orchestrator.resolve_project", return_value=proj),
        patch("studio.orchestrator._exists", return_value=True),
        patch("studio.vision.prepare_gpu_for_comfy", return_value={}),
        patch("studio.orchestrator.generate_from_image", return_value={"mesh": mesh}),
        patch("studio.critic.evaluate_candidate_visually", return_value={"available": True, "review_status": "consistent", "severity": "none", "confirmed_findings": [], "mandatory_requirements_failed": [], "geometry_sha256": staged_sha, "critic_qualification": {"qualified": True}}),
        patch("studio.orchestrator._publish_staged_mesh", return_value={"published": True, "revision": "rev-std-final", "manufacturing_checksum": staged_sha}) as pub,
    ):
        res = execute_design_request(req)
    assert res["status"] == "completed"
    assert pub.call_count == 1
    vr_data = json.loads((proj / "reports" / "visual_review.json").read_text(encoding="utf-8"))
    assert vr_data["published_revision"] == "rev-std-final"
    assert vr_data["stale"] is False
    assert json.loads((proj / "project.json").read_text(encoding="utf-8"))["published_revision"] == "rev-previous"


def test_expanded_dataset_and_resumable_workstation_runner(tmp_path: Path) -> None:
    from benchmarks.visual_eval_dataset import materialize_visual_eval_dataset
    from benchmarks.workstation_validation import run_workstation_validation

    entries = materialize_visual_eval_dataset(tmp_path / "ds", render=False)
    ids = {e["id"] for e in entries}
    assert "cad_twisted_ribbed_vase_valid" in ids
    assert "cad_defective_horizontal_vase" in ids
    assert "cad_mounting_bracket_valid" in ids
    assert all("eval_views" in entry for entry in entries)
    assert all(entry.get("intended_description") for entry in entries)
    assert len(entries) == 24
    assert sum(1 for entry in entries if entry["has_defect"]) >= 12
    assert sum(1 for entry in entries if not entry["has_defect"]) >= 12
    assert {entry["split"] for entry in entries} == {"development", "held_out"}

    from benchmarks.workstation_validation import parse_args

    assert parse_args([]).resume is True
    assert parse_args(["--resume"]).resume is True
    assert parse_args(["--no-resume"]).resume is False

    results_json = tmp_path / "ws_results.json"
    with patch("studio.vision._query_free_vram_mb", return_value=None), patch("benchmarks.workstation_validation.find_bambu_studio", return_value=None):
        state = run_workstation_validation(results_path=results_json, work_dir=tmp_path / "ws_work", resume=False)
    assert state["all_passed"] is False
    assert state["summary"].get("blocked", 0) > 0
    assert state["summary"].get("passed", 0) == 0
    assert "phase4_standard_vs_exceptional" in state["steps"]
    assert "phase6_browser_acceptance" in state["steps"]
    assert state["steps"]["phase6_browser_acceptance"]["status"] == "pending_manual"
    assert not results_json.with_suffix(".json.tmp").exists()


def test_visual_benchmark_does_not_leak_ground_truth_and_counts_abstentions() -> None:
    from benchmarks.workstation_validation import acceptance_criteria_for_case, score_visual_benchmark

    defective = {"id": "defective_horizontal_vase", "intended_description": "A decorative vase with vertical ribs", "expected_defect": "horizontal misplaced ribs", "has_defect": True}
    valid = {"id": "valid_vertical_vase", "intended_description": "A decorative vase with vertical ribs", "expected_defect": None, "has_defect": False}
    for item in (defective, valid):
        criteria = acceptance_criteria_for_case(item)
        assert "horizontal misplaced" not in json.dumps(criteria).lower()
        assert criteria["description"] == item["intended_description"]
    scored = score_visual_benchmark(
        [
            {"construction_ok": True, "has_defect": True, "abstained": True, "predicted_major_defect": False},
            {"construction_ok": False, "has_defect": True},
            {"construction_ok": True, "has_defect": False, "abstained": False, "predicted_major_defect": True, "localized": False},
        ]
    )
    assert scored["abstentions"] == 1
    assert scored["construction_failed"] == 1
    assert scored["false_positives"] == 1
    assert scored["true_negatives"] == 0
    assert scored["status"] == "failed"


def test_standard_cancellation_during_review_does_not_publish(tmp_path: Path) -> None:
    from studio.fingerprint import file_sha256
    from studio.intent import DesignRequest
    from studio.jobs import JobToken
    from studio.orchestrator import execute_design_request

    proj = tmp_path / "std-cancel"
    ref_img = tmp_path / "ref.png"
    from PIL import Image

    Image.new("RGB", (32, 32), (10, 10, 10)).save(ref_img)
    staged = _make_box_stl(proj / "staged" / "mesh.stl")
    (proj / "project.json").write_text(json.dumps({"published_revision": "kept", "project_type": "generative"}), encoding="utf-8")
    token = JobToken("std-job")

    def _cancel_during_review(*_a, **_k):
        token.cancel()
        return {"available": True, "review_status": "consistent", "severity": "none", "confirmed_findings": [], "mandatory_requirements_failed": [], "geometry_sha256": file_sha256(staged)}

    req = DesignRequest(project_name="std-cancel", description="A model car", quality_mode="standard", references=[str(ref_img)], dimension_axis="length", size_mm=180)
    with (
        patch("studio.orchestrator.resolve_project", return_value=proj),
        patch("studio.orchestrator._exists", return_value=True),
        patch("studio.vision.prepare_gpu_for_comfy", return_value={}),
        patch("studio.orchestrator.generate_from_image", return_value={"mesh": {"staged": True, "print_stl": str(staged), "manifest_fields": {}}}),
        patch("studio.critic.evaluate_candidate_visually", side_effect=_cancel_during_review),
        patch("studio.orchestrator._publish_staged_mesh", side_effect=AssertionError("published during cancellation")),
        patch("studio.candidates.publish_candidate", side_effect=AssertionError("published during cancellation")),
    ):
        res = execute_design_request(req, cancel_event=token)
    assert res["status"] == "cancelled"
    assert json.loads((proj / "project.json").read_text(encoding="utf-8"))["published_revision"] == "kept"


def test_exceptional_slicer_ranking_publishes_matching_candidate(tmp_path: Path) -> None:
    from studio.fingerprint import file_sha256
    from studio.intent import DesignRequest
    from studio.orchestrator import execute_design_request

    proj = tmp_path / "camaro"
    proj.mkdir()
    (proj / "project.json").write_text(json.dumps({"project_type": "generative", "name": "camaro"}), encoding="utf-8")
    ref = tmp_path / "car.png"
    from PIL import Image

    Image.new("RGB", (32, 32), (20, 20, 20)).save(ref)
    fast_stl = _make_box_stl(tmp_path / "fast.stl", extents=(40, 80, 30))
    slow_stl = _make_box_stl(tmp_path / "slow.stl", extents=(40, 90, 30))
    fast = {
        "candidate_id": "fast",
        "model": "trellis2",
        "seed": 1,
        "quality": "balanced",
        "stl": str(fast_stl),
        "stl_sha256": file_sha256(fast_stl),
        "eligible": True,
        "readiness": "GEOMETRY_VALIDATED",
        "design_fidelity_status": "NO_MEANINGFUL_DAMAGE",
        "stats": {"components": 1},
        "checks": [],
    }
    slow = {**fast, "candidate_id": "slow", "stl": str(slow_stl), "stl_sha256": file_sha256(slow_stl), "seed": 2}
    published: dict[str, str] = {}

    def _gen(*_a, **_k):
        return {"candidates": [slow, fast]} if not published else {"candidates": []}

    def _slice(_project, artifact_path, **_k):
        slow_case = "slow" in Path(artifact_path).name
        return {
            "verified": True,
            "stats": {"prediction_seconds": 36000 if slow_case else 3600, "filament_grams": 400 if slow_case else 90},
            "sliced_3mf": str(tmp_path / "sliced.3mf"),
            "sliced_3mf_sha256": "slicehash",
            "settings_fingerprint": "fp",
        }

    def _publish(_project, candidate_id, cancel_event=None):
        published["id"] = candidate_id
        chosen = fast if candidate_id == "fast" else slow
        return {"published": True, "revision": "rev-sliced", "manufacturing_checksum": chosen["stl_sha256"]}

    def _eval(stl_path, candidate_id, **_k):
        return {
            "available": True,
            "review_status": "consistent",
            "severity": "none",
            "confirmed_findings": [],
            "mandatory_requirements_failed": [],
            "geometry_sha256": file_sha256(Path(stl_path)),
            "critic_qualification": {"qualified": True},
        }

    req = DesignRequest(
        project_name="camaro",
        description="Recreate this 1967 Chevrolet Camaro",
        quality_mode="exceptional",
        size_mm=180,
        dimension_axis="length",
        references=[str(ref)],
        slice_after=True,
        manufacturing_objectives="print in under eight hours and use less than 200 grams",
        manufacturing_engine="track6c",
    )
    with (
        patch("studio.orchestrator.resolve_project", return_value=proj),
        patch("studio.orchestrator._exists", return_value=True),
        patch("studio.candidates.generate_candidates", side_effect=_gen),
        patch("studio.critic.evaluate_candidate_visually", side_effect=_eval),
        patch("studio.critic.compare_candidates_visually", return_value={"available": False}),
        patch("studio.vision.unload_vision_model", return_value=True),
        patch("studio.vision.prepare_gpu_for_comfy", return_value={"vision_unloaded": True}),
        patch("studio.slicer.slice_artifact", side_effect=_slice),
        patch("studio.candidates.publish_candidate", side_effect=_publish),
        patch("studio.slicer._publish_slice_result", return_value={"verified": True}) as promoted,
    ):
        res = execute_design_request(req)
    assert res["status"] == "completed"
    assert published["id"] == "fast"
    assert res["candidates"]["selection"]["selected"] == "fast"
    assert res["slicer_ranking"]["selected_candidate_id"] == "fast"
    assert promoted.call_count == 1
    review = json.loads((proj / "reports" / "visual_review.json").read_text(encoding="utf-8"))
    assert review["stale"] is False
    assert review["published_revision"] == "rev-sliced"
    assert review["geometry_sha256"] == fast["stl_sha256"]


def test_mismatched_visual_report_is_not_relabeled(tmp_path: Path) -> None:
    from studio.fingerprint import file_sha256
    from studio.intent import DesignRequest
    from studio.orchestrator import execute_design_request

    proj = tmp_path / "std-stale"
    ref_img = tmp_path / "ref.png"
    from PIL import Image

    Image.new("RGB", (32, 32), (30, 30, 30)).save(ref_img)
    staged = _make_box_stl(proj / "staged" / "mesh.stl")
    staged_sha = file_sha256(staged)
    (proj / "project.json").write_text(json.dumps({"published_revision": "rev-previous", "project_type": "generative"}), encoding="utf-8")
    req = DesignRequest(project_name="std-stale", description="A model car", quality_mode="standard", references=[str(ref_img)], dimension_axis="length", size_mm=180)
    stale_review = {
        "available": True,
        "review_status": "consistent",
        "severity": "none",
        "confirmed_findings": [{"description": "old finding"}],
        "mandatory_requirements_failed": [],
        "geometry_sha256": "old-geometry",
        "published_revision": "rev-old",
        "critic_qualification": {"qualified": True},
    }
    with (
        patch("studio.orchestrator.resolve_project", return_value=proj),
        patch("studio.orchestrator._exists", return_value=True),
        patch("studio.vision.prepare_gpu_for_comfy", return_value={}),
        patch("studio.orchestrator.generate_from_image", return_value={"mesh": {"staged": True, "print_stl": str(staged), "manifest_fields": {"published_revision": "rev-new", "manufacturing_checksum": staged_sha}}}),
        patch("studio.critic.evaluate_candidate_visually", return_value=stale_review),
        patch("studio.orchestrator._publish_staged_mesh", return_value={"published": True, "revision": "rev-new", "manufacturing_checksum": staged_sha}),
    ):
        res = execute_design_request(req)
    assert res["status"] == "completed"
    report = json.loads((proj / "reports" / "visual_review.json").read_text(encoding="utf-8"))
    assert report["stale"] is True
    assert "published_revision" not in report
    assert report["geometry_sha256"] == "old-geometry"
    assert report["confirmed_findings"] == [{"description": "old finding"}]
    assert json.loads((proj / "project.json").read_text(encoding="utf-8"))["published_revision"] == "rev-previous"


def test_changed_fingerprint_invalidates_previous_pass(tmp_path: Path) -> None:
    from benchmarks.workstation_validation import run_workstation_validation, runtime_fingerprint

    results_json = tmp_path / "ws_results.json"
    current = runtime_fingerprint()
    results_json.write_text(
        json.dumps(
            {
                "fingerprint": current,
                "steps": {
                    "phase2_environment": {"status": "passed", "phase": "2"},
                    "phase6_browser_acceptance": {"status": "passed", "phase": "6"},
                },
            }
        ),
        encoding="utf-8",
    )
    with (
        patch("benchmarks.workstation_validation._git_commit", return_value="changed-commit"),
        patch("studio.vision._query_free_vram_mb", return_value=None),
        patch("benchmarks.workstation_validation.find_bambu_studio", return_value=None),
    ):
        state = run_workstation_validation(
            results_path=results_json,
            work_dir=tmp_path / "ws_work",
            resume=True,
            steps=["phase6_browser_acceptance"],
        )
    assert state["steps"]["phase2_environment"]["status"] == "stale"
    assert state["steps"]["phase6_browser_acceptance"]["status"] == "pending_manual"
    assert state["all_passed"] is False
    assert "dependencies" in state["fingerprint"]
