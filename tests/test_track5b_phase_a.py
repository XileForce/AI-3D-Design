"""End-to-end checks for the remaining Track 5A publication and handoff gaps."""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import trimesh
from PIL import Image

from studio.fingerprint import file_sha256
from studio.intent import DesignRequest
from studio.vision import VisionAvailability


def _box(path: Path, extents=(40.0, 40.0, 40.0)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    mesh = trimesh.creation.box(extents=extents)
    mesh.apply_translation([0.0, 0.0, extents[2] / 2.0])
    mesh.export(path)
    return path


def _review(sha: str, *, failed: str | None = None, available: bool = True) -> dict:
    return {
        "available": available,
        "review_status": "incomplete" if not available else ("defect" if failed else "consistent"),
        "severity": "major" if failed else "none",
        "confirmed_findings": [{"description": failed, "feature": failed}] if failed else [],
        "mandatory_requirements_failed": [failed] if failed else [],
        "geometry_sha256": sha,
        "critic_qualification": {"qualified": True, "status": "qualified"},
    }


def _candidate(cid: str, stl: Path, **extra) -> dict:
    sha = file_sha256(stl)
    rec = {
        "candidate_id": cid,
        "model": "trellis2",
        "seed": 1,
        "quality": "balanced",
        "height_mm": 40.0,
        "dimension_axis": "height",
        "eligible": True,
        "readiness": "GEOMETRY_VALIDATED",
        "design_fidelity_status": "NO_MEANINGFUL_DAMAGE",
        "stats": {"components": 1, "extents_mm": [40.0, 40.0, 40.0]},
        "checks": [],
        "stl": str(stl),
        "stl_sha256": sha,
    }
    rec.update(extra)
    return rec


def test_exploration_can_refine_a_defect_that_publication_rejects(tmp_path: Path) -> None:
    from studio.orchestrator import execute_design_request

    proj = tmp_path / "projects" / "corr-bracket"
    proj.mkdir(parents=True)
    (proj / "project.json").write_text(json.dumps({"project_type": "generative", "name": "corr-bracket"}), encoding="utf-8")
    bad_stl = _box(proj / "candidates" / "bad" / "candidate.stl")
    still_stl = _box(proj / "candidates" / "still" / "candidate.stl", extents=(42.0, 40.0, 40.0))
    fixed_stl = _box(proj / "candidates" / "fixed" / "candidate.stl", extents=(40.0, 44.0, 40.0))
    bad = _candidate("bad", bad_stl)
    still = _candidate("still", still_stl, seed=2)
    fixed = _candidate("fixed", fixed_stl, seed=3)
    calls: list[str] = []

    def _gen(*_a, **kwargs):
        calls.append(str(kwargs.get("quality")))
        if len(calls) == 1:
            return {"candidates": [bad]}
        if len(calls) == 2:
            return {"candidates": [still]}
        return {"candidates": [fixed]}

    def _eval(stl_path, candidate_id, **_k):
        sha = file_sha256(Path(stl_path))
        if candidate_id == "fixed":
            return _review(sha)
        return _review(sha, failed="blocked mounting hole")

    ref = tmp_path / "ref.png"
    Image.new("RGB", (32, 32), (20, 20, 20)).save(ref)
    published: dict[str, str] = {}

    def _publish(_project, candidate_id, **_k):
        published["id"] = candidate_id
        return {"published": True, "revision": "rev-fixed", "manufacturing_checksum": fixed["stl_sha256"]}

    req = DesignRequest(
        project_name="corr-bracket",
        description="Recreate this 1967 Camaro",
        quality_mode="exceptional",
        size_mm=40,
        references=[str(ref)],
    )
    with (
        patch("studio.paths.workspace_root", return_value=tmp_path),
        patch("studio.candidates.generate_candidates", side_effect=_gen),
        patch("studio.critic.evaluate_candidate_visually", side_effect=_eval),
        patch("studio.critic.compare_candidates_visually", return_value={"available": False}),
        patch("studio.vision.unload_vision_model", return_value=True),
        patch("studio.vision.prepare_gpu_for_comfy", return_value={"vision_unloaded": True}),
        patch("studio.candidates.publish_candidate", side_effect=_publish),
    ):
        result = execute_design_request(req)
    assert calls[0] == "balanced"
    assert "final" in calls
    assert len(calls) >= 3
    assert published["id"] == "fixed"
    assert result["status"] == "completed"
    assert result["candidates"]["selection"]["selected"] == "fixed"
    stored = json.loads((proj / "candidates" / "bad" / "candidate.json").read_text(encoding="utf-8"))
    assert stored["visual_requirement_state"] == "failed" or stored["visual_review"]["mandatory_requirements_failed"]


def test_unavailable_vision_requires_manual_approval_and_web_submit(tmp_path: Path, monkeypatch) -> None:
    from studio import serve
    from studio.candidates import publish_candidate
    from studio.orchestrator import execute_design_request

    # Keep the viewer's real selection file inside the temporary workspace.
    (tmp_path / ".cache").mkdir(exist_ok=True)
    monkeypatch.setattr(serve, "workspace_root", tmp_path.resolve)
    proj = tmp_path / "projects" / "manual-bracket"
    staged = _box(proj / "staged" / "mesh.stl", extents=(143.38, 56.31, 40.0))
    sha = file_sha256(staged)
    (proj / "project.json").write_text(
        json.dumps({"project_type": "generative", "name": "manual-bracket", "published_revision": "kept"}),
        encoding="utf-8",
    )
    ref = tmp_path / "ref.png"
    Image.new("RGB", (16, 16), (1, 1, 1)).save(ref)
    req = DesignRequest(project_name="manual-bracket", description="Recreate this 1967 Camaro", quality_mode="standard", references=[str(ref)], size_mm=40)
    with (
        patch("studio.orchestrator.resolve_project", return_value=proj),
        patch("studio.orchestrator._exists", return_value=True),
        patch("studio.vision.prepare_gpu_for_comfy", return_value={}),
        patch("studio.orchestrator.generate_from_image", return_value={"mesh": {"staged": True, "print_stl": str(staged), "staging_dir": str(proj / "staged"), "manifest_fields": {}}}),
        patch("studio.critic.evaluate_candidate_visually", return_value=_review(sha, available=False)),
        patch("studio.orchestrator._publish_staged_mesh", side_effect=AssertionError("published without approval")),
    ):
        pending = execute_design_request(req)
    assert pending["status"] == "manual_review_required"
    assert pending["published"] is False
    assert json.loads((proj / "reports" / "manual_review_pending.json").read_text(encoding="utf-8"))["geometry_sha256"] == sha

    failed_stl = _box(proj / "candidates" / "failed" / "candidate.stl", extents=(30.0, 30.0, 30.0))
    open_stl = _box(proj / "candidates" / "open" / "candidate.stl", extents=(40.0, 40.0, 40.0))
    failed = _candidate("failed", failed_stl, visual_review=_review(file_sha256(failed_stl), failed="blocked mounting hole"))
    opened = _candidate("open", open_stl)
    (proj / "candidates" / "failed" / "candidate.json").write_text(json.dumps(failed), encoding="utf-8")
    (proj / "candidates" / "open" / "candidate.json").write_text(json.dumps(opened), encoding="utf-8")
    try:
        publish_candidate(proj, "failed", manual_visual_sha=failed["stl_sha256"])
        raise AssertionError("mandatory failure was published")
    except PermissionError as exc:
        assert "cannot be published" in str(exc)
    try:
        publish_candidate(proj, "open")
        raise AssertionError("unreviewed geometry was published")
    except PermissionError as exc:
        assert "unavailable" in str(exc).lower()
    published = publish_candidate(proj, "open", manual_visual_sha=opened["stl_sha256"])
    assert published["published"] is True

    captured: dict[str, DesignRequest] = {}

    def _capture(request, **_k):
        captured["request"] = request
        return {"status": "completed", "project": str(proj), "routing": {"method": "parametric_cad"}, "generation": {"mesh": {"published": True}}}

    srv = ThreadingHTTPServer(("127.0.0.1", 0), serve._ViewerHandler)
    port = int(srv.server_address[1])
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with patch("studio.orchestrator.execute_design_request", side_effect=_capture):
            body = json.dumps(
                {
                    "project": "manual-bracket",
                    "description": "A fitted clip",
                    "manufacturing_objective": "strength",
                    "manufacturing_objectives": "under 4 hours",
                    "slice_after": True,
                }
            ).encode("utf-8")
            urllib.request.urlopen(
                urllib.request.Request(f"http://127.0.0.1:{port}/api/generate", data=body, headers={"Content-Type": "application/json"}),
                timeout=5,
            )
            for _ in range(50):
                if "request" in captured:
                    break
                time.sleep(0.05)
        sent = captured["request"]
        assert sent.manufacturing_objective == "strength"
        assert sent.manufacturing_objectives == "under 4 hours"
        assert sent.slice_after is True
        serve._pointer().write_text(str(proj.resolve()), encoding="utf-8")
        blocked = json.dumps({"candidate_id": "failed", "manual_visual_sha": failed["stl_sha256"]}).encode("utf-8")
        try:
            urllib.request.urlopen(
                urllib.request.Request(f"http://127.0.0.1:{port}/api/select-candidate", data=blocked, headers={"Content-Type": "application/json"}),
                timeout=5,
            )
            raise AssertionError("web selection published a failed candidate")
        except urllib.error.HTTPError as exc:
            payload = json.loads(exc.read().decode("utf-8"))
            assert exc.code == 400
            assert "cannot be published" in payload["error"]
    finally:
        srv.shutdown()
        srv.server_close()


def test_failed_slice_publication_restores_the_previous_project(tmp_path: Path) -> None:
    from studio.orchestrator import execute_design_request

    proj = tmp_path / "projects" / "slice-safe"
    previous = _box(proj / "exports" / "stl" / "mesh.stl", extents=(20.0, 20.0, 20.0))
    staged = _box(proj / ".cache" / "staging" / "staged" / "exports" / "stl" / "mesh.stl", extents=(143.38, 56.31, 40.0))
    sha = file_sha256(staged)
    (proj / "project.json").write_text(
        json.dumps(
            {
                "project_type": "generative",
                "name": "slice-safe",
                "published_revision": "rev-previous",
                "manufacturing_artifact": "exports/stl/mesh.stl",
                "manufacturing_checksum": file_sha256(previous),
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "sliced.3mf").write_bytes(b"3mf")
    ref = tmp_path / "ref.png"
    Image.new("RGB", (16, 16), (2, 2, 2)).save(ref)
    req = DesignRequest(
        project_name="slice-safe",
        description="Recreate this 1967 Camaro",
        quality_mode="standard",
        references=[str(ref)],
        size_mm=40,
        slice_after=True,
        manufacturing_objective="strength",
        manufacturing_objectives="under 8 hours",
        manufacturing_engine="track6c",
    )
    with (
        patch("studio.orchestrator.resolve_project", return_value=proj),
        patch("studio.orchestrator._exists", return_value=True),
        patch("studio.vision.prepare_gpu_for_comfy", return_value={}),
        patch(
            "studio.orchestrator.generate_from_image",
            return_value={
                "mesh": {
                    "staged": True,
                    "print_stl": str(staged),
                    "staging_dir": str(proj / ".cache" / "staging" / "staged"),
                    "manifest_fields": {"published_revision": "rev-new", "manufacturing_checksum": sha},
                }
            },
        ),
        patch("studio.critic.evaluate_candidate_visually", return_value=_review(sha)),
        patch(
            "studio.slicer.slice_artifact",
            return_value={
                "verified": True,
                "sliced_3mf": str(tmp_path / "sliced.3mf"),
                "sliced_3mf_sha256": "slicehash",
                "settings_fingerprint": "fp",
                "stats": {"prediction_seconds": 1200, "filament_grams": 30},
            },
        ),
        patch("studio.slicer._publish_slice_result", side_effect=RuntimeError("slice journal failed")),
    ):
        result = execute_design_request(req)
    assert result["status"] == "manufacturing_failed"
    assert result["published"] is False
    assert result["restored_previous"] is True
    assert json.loads((proj / "project.json").read_text(encoding="utf-8"))["published_revision"] == "rev-previous"


def test_gpu_handoff_requires_comfy_inference_between_vision_calls(tmp_path: Path) -> None:
    from benchmarks.workstation_validation import _step_gpu_handoff

    sample = {"construction_ok": True, "eval_views": {"view_paths": {"front": str(tmp_path / "front.png")}}}
    Image.new("RGB", (8, 8), (3, 3, 3)).save(tmp_path / "front.png")
    avail = VisionAvailability(True, "ollama", "http://127.0.0.1:11434", "qwen3.5:9b", "digest", "")
    order: list[str] = []

    def _vision(*_a, **_k):
        order.append("vision")
        return {"gpu_placement": {"verified": True, "partial_cpu_offload": False}, "elapsed_s": 0.2}

    def _comfy_ok(*_a, **_k):
        order.append("comfy")
        return {"ok": True, "prompt_id": "prompt-1", "status": "success"}

    with (
        patch("benchmarks.workstation_validation.discover_vision_backend", return_value=avail),
        patch("benchmarks.workstation_validation.materialize_visual_eval_dataset", return_value=[sample]),
        patch("benchmarks.workstation_validation.invoke_vision_json", side_effect=_vision),
        patch("benchmarks.workstation_validation.prepare_gpu_for_vision", return_value={}),
        patch("benchmarks.workstation_validation.prepare_gpu_for_comfy", return_value={"vision_unloaded": True, "vram_released_mb": 1500}),
        patch("benchmarks.workstation_validation.run_comfy_inference", side_effect=_comfy_ok),
    ):
        passed = _step_gpu_handoff(tmp_path)
    assert passed["status"] == "passed"
    assert order == ["vision", "comfy", "vision"]
    assert passed["comfy"]["prompt_id"] == "prompt-1"

    order.clear()

    def _comfy_missing(*_a, **_k):
        order.append("comfy")
        raise RuntimeError("ComfyUI is not running")

    with (
        patch("benchmarks.workstation_validation.discover_vision_backend", return_value=avail),
        patch("benchmarks.workstation_validation.materialize_visual_eval_dataset", return_value=[sample]),
        patch("benchmarks.workstation_validation.invoke_vision_json", side_effect=_vision),
        patch("benchmarks.workstation_validation.prepare_gpu_for_vision", return_value={}),
        patch("benchmarks.workstation_validation.prepare_gpu_for_comfy", return_value={"vision_unloaded": True, "vram_released_mb": 1500}),
        patch("benchmarks.workstation_validation.run_comfy_inference", side_effect=_comfy_missing),
    ):
        blocked = _step_gpu_handoff(tmp_path)
    assert blocked["status"] == "blocked"
    assert order == ["vision", "comfy"]
    assert blocked["executed"] is False


def test_specific_defect_scoring_rejects_unrelated_findings() -> None:
    from benchmarks.workstation_validation import score_visual_benchmark

    scored = score_visual_benchmark(
        [
            {"construction_ok": True, "has_defect": True, "expected_feature": "connector_pin", "predicted_major_defect": True, "predicted_feature_labels": ["surface_scratch"]},
            {"construction_ok": True, "has_defect": True, "expected_feature": "connector_pin", "predicted_major_defect": True, "predicted_feature_labels": ["connector_pin"], "preference_correct": True},
            {"construction_ok": True, "has_defect": False, "predicted_major_defect": False, "predicted_cosmetic": True, "predicted_feature_labels": ["seam"]},
            {"construction_ok": True, "has_defect": False, "abstained": True},
            {"construction_ok": False, "has_defect": True},
        ]
    )
    assert scored["true_positives"] == 1
    assert scored["false_negatives"] == 1
    assert scored["unrelated_major_findings"] == 1
    assert scored["true_negatives"] == 1
    assert scored["cosmetic_findings_on_valid"] == 1
    assert scored["abstentions"] == 1
    assert scored["construction_failed"] == 1
    assert scored["status"] == "failed"
    assert scored["paired_preference_count"] == 1
    assert scored["paired_preference_agreement"] == 1.0
