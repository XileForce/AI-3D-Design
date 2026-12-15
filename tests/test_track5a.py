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
    with patch("studio.vision._query_free_vram_mb", return_value=3000):
        avail = discover_vision_backend(preferred_model="qwen3.5:9b", require_gpu=True)
        assert avail.available is False
        assert "3000 MB" in avail.reason

    # Reject silent CPU offload in Ollama /api/ps.
    with patch("studio.vision._http_json", return_value={"models": [{"name": "qwen3.5:9b", "size": 6_000_000_000, "size_vram": 0}]}):
        pl = verify_ollama_gpu_placement(model_id="qwen3.5:9b")
        assert pl["verified"] is False
        assert "CPU" in pl["reason"]

    with patch("studio.vision._http_json", return_value={"models": [{"name": "qwen3.5:9b", "size": 6_000_000_000, "size_vram": 5_800_000_000}]}):
        pl_ok = verify_ollama_gpu_placement(model_id="qwen3.5:9b")
        assert pl_ok["verified"] is True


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
    reviewed_clean = {**base, "candidate_id": "reviewed_clean", "visual_review": {"available": True, "severity": "none", "confirmed_findings": [], "mandatory_requirements_failed": []}}
    rejected_corr = {**reviewed_clean, "candidate_id": "rejected_corr", "rejected_by_correction_guard": True}

    sel = select_best_candidate([unreviewed, reviewed_clean, rejected_corr])
    assert sel["selected"] == "reviewed_clean"
    assert "rejected_corr" in sel["rejected"]

    # Blinded comparison winner breaks ties between equally clean reviewed candidates.
    a = {**reviewed_clean, "candidate_id": "cand_a", "blinded_comparison_winner": False}
    b = {**reviewed_clean, "candidate_id": "cand_b", "blinded_comparison_winner": True}
    sel_ab = select_best_candidate([a, b])
    assert sel_ab["selected"] == "cand_b"


def test_mandatory_requirements_enforced_independently_and_unsupported_actions_reported(tmp_path: Path) -> None:
    from studio.corrector import is_candidate_improvement, run_bounded_correction_loop

    orig = {"candidate_id": "orig", "eligible": True, "design_fidelity_status": "NO_MEANINGFUL_DAMAGE"}
    orig_eval = {"available": True, "severity": "major", "confirmed_findings": [{"f": 1}, {"f": 2}], "mandatory_requirements_failed": []}
    rev = {"candidate_id": "rev", "eligible": True, "design_fidelity_status": "NO_MEANINGFUL_DAMAGE"}
    # Fewer total findings (2 -> 1), but introduced a NEW mandatory requirement failure -> MUST reject!
    rev_eval = {"available": True, "severity": "major", "confirmed_findings": [{"f": 1}], "mandatory_requirements_failed": ["wheel_count"]}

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

    stl = _make_box_stl(proj / "exports" / "stl" / "mesh.stl", extents=(70.0, 180.0, 50.0))
    (proj / "project.json").write_text(
        json.dumps({
            "name": "std-car",
            "project_type": "generative",
            "published_revision": "rev-std-1",
            "manufacturing_artifact": "exports/stl/mesh.stl",
            "manufacturing_checksum": "sha-std-1",
            "published_readiness": "GEOMETRY_VALIDATED",
            "design_fidelity_status": "NO_MEANINGFUL_DAMAGE",
        }),
        encoding="utf-8",
    )

    req = DesignRequest(
        project_name="std-car",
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
        patch("studio.orchestrator.generate_from_image", return_value={"mesh": {"published": True}}),
        patch("studio.critic.evaluate_candidate_visually", return_value={"available": True, "review_status": "consistent", "severity": "none", "confirmed_findings": []}),
    ):
        res = execute_design_request(req)
    assert res["status"] == "completed"
    vr_file = proj / "reports" / "visual_review.json"
    assert vr_file.is_file()
    vr_data = json.loads(vr_file.read_text(encoding="utf-8"))
    assert vr_data["published_revision"] == "rev-std-1"


def test_expanded_dataset_and_resumable_workstation_runner(tmp_path: Path) -> None:
    from benchmarks.visual_eval_dataset import materialize_visual_eval_dataset
    from benchmarks.workstation_validation import run_workstation_validation

    entries = materialize_visual_eval_dataset(tmp_path / "ds", render=False)
    ids = {e["id"] for e in entries}
    assert "cad_twisted_ribbed_vase_valid" in ids
    assert "cad_defective_horizontal_vase" in ids
    assert "cad_mounting_bracket_valid" in ids

    results_json = tmp_path / "ws_results.json"
    with patch("studio.vision._query_free_vram_mb", return_value=None), patch("benchmarks.workstation_validation.find_bambu_studio", return_value=None):
        state = run_workstation_validation(results_path=results_json, work_dir=tmp_path / "ws_work", resume=False)
    assert state["all_passed"] is False
    assert state["summary"]["blocked"] > 0
    assert state["summary"]["passed"] == 0
