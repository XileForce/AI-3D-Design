"""Track 5 automated regression, reliability, visual intelligence, and manufacturing tests."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
import trimesh
from PIL import Image


def _make_box_stl(path: Path, extents: tuple[float, float, float] = (40.0, 60.0, 20.0)) -> Path:
    mesh = trimesh.creation.box(extents=extents)
    mesh.apply_translation([0.0, 0.0, extents[2] / 2.0])
    path.parent.mkdir(parents=True, exist_ok=True)
    mesh.export(path)
    return path


def _write_param_box_project(project: Path, *, length_mm: float = 80.0, width_mm: float = 40.0, height_mm: float = 20.0) -> None:
    (project / "src").mkdir(parents=True, exist_ok=True)
    (project / "src" / "design.py").write_text(
        f"""
import build123d as bd
from studio.design import Component, Design, Parameters

WARNINGS = []
params = Parameters(
    length_mm={length_mm},
    width_mm={width_mm},
    height_mm={height_mm},
)

def build(p: Parameters) -> Design:
    box = bd.Box(p.length_mm, p.width_mm, p.height_mm, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    return Design(
        name={project.name!r},
        description="Parametric test box",
        parts=[Component(name="body", shape=box, material="pla", color="#3A7CA5")],
    )
""",
        encoding="utf-8",
    )


def test_job_token_commit_boundary_concurrency(tmp_path: Path) -> None:
    from studio.jobs import JobCancelledError, JobToken
    from studio.revisions import publish_staging

    project = tmp_path / "proj"
    project.mkdir()
    (project / "exports" / "stl").mkdir(parents=True)
    (project / "exports" / "stl" / "mesh.stl").write_text("ORIGINAL", encoding="utf-8")

    # 1. Cancel right before commit boundary inside project_lock -> must block publication and preserve original.
    tok1 = JobToken("job-1")
    staging1 = project / ".cache" / "staging" / "r1"
    (staging1 / "exports" / "stl").mkdir(parents=True)
    (staging1 / "exports" / "stl" / "mesh.stl").write_text("NEW_CANCELLED", encoding="utf-8")

    tok1.cancel()
    with pytest.raises(JobCancelledError):
        publish_staging(staging1, project, commit_gate=tok1)
    assert (project / "exports" / "stl" / "mesh.stl").read_text(encoding="utf-8") == "ORIGINAL"
    assert tok1.state == "cancelled"

    # 2. Cancel after entering commit boundary -> must NOT cancel or overwrite committed state.
    tok2 = JobToken("job-2")
    tok2.enter_commit_boundary()
    cancel_res = tok2.cancel()
    assert cancel_res["accepted"] is False
    assert tok2.state == "committing"
    tok2.mark_committed()
    assert tok2.state == "committed"


@pytest.mark.parametrize(
    "fail_point",
    [
        "backed_up:sliced_3mf",
        "replaced:sliced_3mf",
        "backed_up:slice_report",
        "replaced:slice_report",
        "replaced:metadata",
    ],
)
def test_interrupted_slice_publication_rolls_back(tmp_path: Path, fail_point: str) -> None:
    from studio.fingerprint import file_sha256
    from studio.manifest import read_manifest, update_manifest
    from studio.revisions import publish_slice_transaction

    project = tmp_path / "sliceproj"
    (project / "exports" / "3mf").mkdir(parents=True)
    (project / "reports").mkdir(parents=True)
    old_3mf = project / "exports" / "3mf" / "sliceproj_sliced.3mf"
    old_3mf.write_bytes(b"OLD_VALID_3MF")
    old_rep = project / "reports" / "slice_report.json"
    old_rep.write_text(json.dumps({"version": "old"}), encoding="utf-8")
    update_manifest(project, {"slice_verified": True, "slice_artifact_checksum": file_sha256(old_3mf), "slice_revision": "r1"})

    new_3mf = tmp_path / "new.3mf"
    new_3mf.write_bytes(b"NEW_INTERRUPTED_3MF")

    with pytest.raises(RuntimeError, match="Injected failure"):
        publish_slice_transaction(
            project,
            sliced_3mf_src=new_3mf,
            sliced_3mf_rel="exports/3mf/sliceproj_sliced.3mf",
            report_body={"version": "new"},
            report_rel="reports/slice_report.json",
            manifest_updates={"slice_revision": "r2"},
            fail_after=fail_point,
        )

    assert old_3mf.read_bytes() == b"OLD_VALID_3MF"
    assert json.loads(old_rep.read_text(encoding="utf-8"))["version"] == "old"
    assert read_manifest(project)["slice_revision"] == "r1"


def test_strict_slice_verification_and_config_mismatch(tmp_path: Path) -> None:
    from studio import manifest
    from studio.fingerprint import file_sha256, manufacturing_fingerprint

    project = tmp_path / "strict-slice"
    (project / "exports" / "stl").mkdir(parents=True)
    (project / "exports" / "3mf").mkdir(parents=True)
    (project / "reports").mkdir(parents=True)
    art = _make_box_stl(project / "exports" / "stl" / "mesh.stl")
    val = project / "reports" / "mesh_validation.json"
    val.write_text(json.dumps({"revision": "r1", "readiness": "GEOMETRY_VALIDATED"}), encoding="utf-8")
    s3mf = project / "exports" / "3mf" / "strict-slice_sliced.3mf"
    s3mf.write_bytes(b"SLICED_3MF_BYTES")
    srep = project / "reports" / "slice_report.json"
    srep.write_text(json.dumps({"settings_fingerprint": "fp-old", "slicer_version": "02.09.02.65"}), encoding="utf-8")

    # Missing mandatory slice_revision -> must NOT qualify as verified.
    manifest.update_manifest(
        project,
        {
            "published_revision": "r1",
            "published_readiness": "GEOMETRY_VALIDATED",
            "manufacturing_artifact": "exports/stl/mesh.stl",
            "manufacturing_checksum": file_sha256(art),
            "validation": "reports/mesh_validation.json",
            "validation_checksum": file_sha256(val),
            "published_manufacturing_fingerprint": manufacturing_fingerprint(),
            "slice_verified": True,
            "slice_artifact": "exports/3mf/strict-slice_sliced.3mf",
            "slice_artifact_checksum": file_sha256(s3mf),
            "slice_report": "reports/slice_report.json",
            "slice_report_checksum": file_sha256(srep),
            "slice_settings_fingerprint": "fp-old",
            "slice_source_checksum": file_sha256(art),
        },
    )
    assert manifest.live_status(project)["slice_verified_live"] is False

    # Add matching revision, then check changed settings fingerprint distinguishes stored vs current config.
    manifest.update_manifest(project, {"slice_revision": "r1"})
    st_match = manifest.live_status(project, expected_settings_fingerprint="fp-old")
    assert st_match["slice_verified_live"] is True
    st_diff = manifest.live_status(project, expected_settings_fingerprint="fp-new")
    assert st_diff["slice_verified_stored"] is True
    assert st_diff["slice_config_matches"] is False
    assert st_diff["slice_verified_live"] is False


def test_natural_language_dimension_revisions() -> None:
    from studio.intent import parse_revision_instruction

    dims = {"x": 80.0, "y": 180.0, "z": 55.0}

    p_abs = parse_revision_instruction("Make it 200 mm long", current_dims=dims, default_axis="length", project_type="generative")
    assert p_abs["mode"] == "absolute" and p_abs["axis"] == "length" and p_abs["target_mm"] == 200.0

    p_rel = parse_revision_instruction("Make it 20 mm longer", current_dims=dims, default_axis="length", project_type="generative")
    assert p_rel["mode"] == "relative_delta" and p_rel["delta_mm"] == 20.0 and p_rel["target_mm"] == 200.0

    p_dec = parse_revision_instruction("Reduce its height by 10 mm", current_dims=dims, default_axis="height", project_type="cad")
    assert p_dec["mode"] == "relative_delta" and p_dec["axis"] == "height" and p_dec["target_mm"] == 45.0

    p_pct = parse_revision_instruction("Make it 10% larger", current_dims=dims, default_axis="length", project_type="generative")
    assert p_pct["mode"] == "scale_factor" and p_pct["factor"] == 1.1 and p_pct["target_mm"] == 198.0

    p_half = parse_revision_instruction("Make it half as large", current_dims=dims, default_axis="length", project_type="generative")
    assert p_half["mode"] == "scale_factor" and p_half["factor"] == 0.5 and p_half["target_mm"] == 90.0

    p_comp = parse_revision_instruction("Make only the base wider", current_dims=dims, project_type="cad")
    assert p_comp["is_whole_object_scale"] is False and p_comp["mode"] == "component_parametric"

    p_art = parse_revision_instruction("Make the wings shorter", current_dims=dims, project_type="generative")
    assert p_art["is_whole_object_scale"] is False and p_art["mode"] == "artistic_localized"

    p_amb = parse_revision_instruction("Make it bigger", current_dims=dims, project_type="generative")
    assert p_amb["needs_clarification"] is True


def test_cad_parameter_revision_actually_changes_geometry(tmp_path: Path) -> None:
    from studio.intent import DesignRequest
    from studio.orchestrator import execute_design_request
    from studio.pipeline import build_project

    proj_root = tmp_path / "projects"
    proj = proj_root / "test-bracket"
    _write_param_box_project(proj, length_mm=80.0, width_mm=40.0, height_mm=20.0)

    source_before = (proj / "src" / "design.py").read_text(encoding="utf-8")
    with (
        patch("studio.paths.projects_dir", return_value=proj_root),
        patch("studio.orchestrator.resolve_project", return_value=proj),
        patch("studio.orchestrator._exists", return_value=True),
        patch("studio.orchestrator.generate_reference_image") as flux,
    ):
        build_project(proj, quality="draft", force=True)
        res = execute_design_request(
            DesignRequest(project_name="test-bracket", description="Make it 20 mm longer", quality_mode="quick")
        )
        assert res["status"] == "completed"
        assert res["parameter_updated"]["length_mm"]["to"] == 100.0
        assert res["published_dimensions_mm"]["length_mm"] == 100.0
        assert res["inference"] == "not_used"
        assert flux.call_count == 0
    assert (proj / "src" / "design.py").read_text(encoding="utf-8") == source_before
    overrides = json.loads((proj / "parameter_overrides.json").read_text(encoding="utf-8"))
    assert overrides["overrides"]["length_mm"] == 100.0
    assert overrides["inference"] == "not_used"


def test_unsupported_mesh_mod_and_hybrid_do_not_fall_through_to_flux(tmp_path: Path) -> None:
    from studio.intent import DesignRequest
    from studio.orchestrator import execute_design_request

    (tmp_path / "projects").mkdir()
    with (
        patch("studio.paths.workspace_root", return_value=tmp_path),
        patch("studio.orchestrator.generate_reference_image") as mock_flux,
    ):
        res_mesh = execute_design_request(
            DesignRequest(project_name="missing-mesh", description="Resize existing mesh to 120 mm")
        )
        assert res_mesh["status"] == "unsupported"
        res_hyb = execute_design_request(
            DesignRequest(project_name="new-hybrid", description="Dragon figurine with a hexagonal base")
        )
        assert res_hyb["status"] == "needs_cad_agent"
        assert mock_flux.call_count == 0


def test_visual_critic_dataset_rendering_caching_and_boundaries(tmp_path: Path) -> None:
    from benchmarks.visual_eval_dataset import materialize_visual_eval_dataset
    from studio.critic import build_acceptance_criteria, evaluate_candidate_visually, validate_critic_report
    from studio.vision import discover_vision_backend, vision_cache_key

    # 1. Materialize and render neutral clay views of known-defect dataset.
    ds_root = tmp_path / "dataset"
    cases = materialize_visual_eval_dataset(ds_root, render=True)
    assert len(cases) >= 13
    assert all(Path(c["eval_views"]["contact_sheet"]).is_file() for c in cases)

    # 2. Missing GPU refuses silent CPU fallback.
    with patch("studio.vision._query_free_vram_mb", return_value=None):
        avail = discover_vision_backend(require_gpu=True)
        assert avail.available is False
        assert "CPU" in avail.reason

    # 3. Low-confidence uncorroborated finding is demoted to suspected_findings.
    norm = validate_critic_report(
        {
            "confirmed_findings": [{"feature": "tail", "description": "slight blur", "confidence": 0.45}],
            "severity": "major",
            "confidence": 0.45,
        },
        candidate_id="c1",
        geometry_sha256="abc",
        model_identity="qwen3.5:9b",
    )
    assert len(norm["confirmed_findings"]) == 0
    assert len(norm["suspected_findings"]) == 1
    assert norm["severity"] != "major"

    # 4. Cache key changes on geometry/requirements change, stays identical across viewer camera changes.
    k1 = vision_cache_key(
        geometry_sha256="g1", reference_sha256s=["r1"], render_config_sha256="rc1",
        requirements_sha256="req1", model_id="qwen3.5:9b", model_settings={"num_ctx": 4096},
    )
    k2 = vision_cache_key(
        geometry_sha256="g2", reference_sha256s=["r1"], render_config_sha256="rc1",
        requirements_sha256="req1", model_id="qwen3.5:9b", model_settings={"num_ctx": 4096},
    )
    assert k1 != k2

    # 5. Mocked local VLM critic detects horizontal vase defect cleanly and caches result.
    vase_case = next(c for c in cases if c["id"] == "defective_horizontal_vase")
    criteria = build_acceptance_criteria("Ribbed vase with vertical ribs")
    fake_vlm = {
        "ok": True,
        "model_identity": "qwen3.5:9b",
        "model_version": "test",
        "backend": "ollama",
        "elapsed_s": 0.5,
        "attempt": 1,
        "data": {
            "requirements_assessed": [{"requirement": "rib_orientation", "kind": "mandatory", "status": "deficient", "evidence": "front.png"}],
            "confirmed_findings": [{"feature": "ribs", "description": "Horizontal rings instead of vertical ribs", "confidence": 0.94, "corroborated": True}],
            "suspected_findings": [],
            "unobservable_requirements": [],
            "severity": "major",
            "affected_component": "outer_ribs",
            "affected_view": "front",
            "supporting_evidence": "front.png shows horizontal rings",
            "recommended_correction": "cad_cursor_handoff",
            "confidence": 0.94,
            "review_status": "improvement_recommended",
        },
    }
    with (
        patch("studio.critic.discover_vision_backend") as mock_disc,
        patch("studio.critic.invoke_vision_json", return_value=fake_vlm) as mock_inv,
    ):
        from studio.vision import VisionAvailability

        mock_disc.return_value = VisionAvailability(available=True, backend="ollama", base_url="http://127.0.0.1:11434", model_id="qwen3.5:9b")
        ev1 = evaluate_candidate_visually(
            Path(vase_case["stl"]),
            candidate_id="vase-bad",
            criteria=criteria,
            eval_dir=tmp_path / "ev1",
            cache_dir=tmp_path / "vcache",
            require_gpu=False,
        )
        assert ev1["review_status"] == "improvement_recommended"
        assert ev1["severity"] == "major"
        assert mock_inv.call_count == 1
        # Second call hits cache without invoking VLM again.
        ev2 = evaluate_candidate_visually(
            Path(vase_case["stl"]),
            candidate_id="vase-bad",
            criteria=criteria,
            eval_dir=tmp_path / "ev1",
            cache_dir=tmp_path / "vcache",
            require_gpu=False,
        )
        assert ev2["cached"] is True
        assert mock_inv.call_count == 1


def test_bounded_correction_loop_preserves_superior_original(tmp_path: Path) -> None:
    from studio.corrector import run_bounded_correction_loop

    orig = {"candidate_id": "c-orig", "model": "trellis2", "seed": 1, "quality": "balanced", "eligible": True, "design_fidelity_status": "NO_MEANINGFUL_DAMAGE"}
    orig_ev = {"available": True, "severity": "major", "confirmed_findings": [{"feature": "wheel"}], "review_status": "improvement_recommended", "critic_qualification": {"qualified": True}}

    # 1. Regression candidate must be rejected and original preserved.
    def _regressed(action: str, cand: dict, it: int) -> dict:
        return {"candidate_id": f"c-reg-{it}", "model": "pixal3d", "seed": 2, "quality": "balanced", "eligible": True, "design_fidelity_status": "NO_MEANINGFUL_DAMAGE"}

    def _eval_worse(cand: dict) -> dict:
        return {"available": True, "severity": "critical", "confirmed_findings": [{"feature": "wheel"}, {"feature": "roof"}], "review_status": "improvement_recommended", "critic_qualification": {"qualified": True}}

    res_rej = run_bounded_correction_loop(
        tmp_path / "p1", orig, orig_ev, quality_mode="standard", apply_action_fn=_regressed, evaluate_fn=_eval_worse
    )
    assert res_rej["best_candidate"]["candidate_id"] == "c-orig"
    assert res_rej["correction_summary"]["improved"] is False
    assert res_rej["correction_summary"]["iterations_run"] == 1  # Standard budget = 1

    # 2. Improved candidate must be accepted.
    def _eval_better(cand: dict) -> dict:
        return {"available": True, "severity": "none", "confirmed_findings": [], "review_status": "consistent", "critic_qualification": {"qualified": True}}

    res_acc = run_bounded_correction_loop(
        tmp_path / "p2", orig, orig_ev, quality_mode="exceptional", apply_action_fn=_regressed, evaluate_fn=_eval_better
    )
    assert res_acc["best_candidate"]["candidate_id"] == "c-reg-1"
    assert res_acc["correction_summary"]["improved"] is True


def test_multi_material_diagnostics_and_multicolor_3mf_and_outcomes(tmp_path: Path) -> None:
    from studio.multicolor import ComponentAssignment, inspect_3mf_assignments, segment_mesh_by_vertex_colors, write_assigned_3mf
    from studio.outcomes import list_print_outcomes, recommend_from_outcomes, record_print_outcome
    from studio.slicer import diagnose_multi_material_profiles, manufacturing_status_summary, parse_manufacturing_objectives, rank_sliced_candidates

    # 1. Multi-material missing preset diagnostic & honest status.
    fake_sys = tmp_path / "BBL"
    (fake_sys / "filament").mkdir(parents=True)
    (fake_sys / "filament" / "Bambu TPU 95A HF @BBL H2D.json").write_text("{}", encoding="utf-8")
    diag = diagnose_multi_material_profiles(["petg", "tpu_95a"], system_dir=fake_sys)
    assert diag["compatible"] is False
    assert any("petg" in m for m in diag["missing_presets"])
    assert any("2nd extruder" in w for w in diag["warnings"])

    st = manufacturing_status_summary(
        {"published_readiness": "GEOMETRY_VALIDATED", "slice_filament_assignments": ["pla"]},
        {"slice_verified_live": True},
        requested_materials=["petg", "tpu_95a"],
    )
    assert st["status"] == "requested_material_assignment_unverified"

    # 2. Manufacturing objectives & ranking.
    objs = parse_manufacturing_objectives("Print in under 8 hours and use less than 200 grams, minimize supports")
    ranked = rank_sliced_candidates(
        [
            {"name": "a", "candidate_id": "a", "verified": True, "prediction_seconds": 30000, "filament_grams": 150, "support_used": False},
            {"name": "b", "candidate_id": "b", "verified": True, "prediction_seconds": 18000, "filament_grams": 120, "support_used": False},
            {"name": "missing", "candidate_id": "missing", "verified": True, "prediction_seconds": None, "filament_grams": None},
        ],
        objs,
    )
    assert ranked["hard_constraints_satisfied"] is True
    assert ranked["selected_candidate_id"] == "b"
    assert ranked["selected"]["name"] == "b"
    assert any(item.get("candidate_id") == "missing" for item in ranked["rejected"])

    # 3. Multicolor 3MF assignment round-trip + vertex color segmentation PoC.
    b1 = trimesh.creation.box(extents=[20, 20, 10])
    b2 = trimesh.creation.box(extents=[20, 20, 10])
    b2.apply_translation([25, 0, 0])
    out_3mf = tmp_path / "multi.3mf"
    write_assigned_3mf(
        [
            ComponentAssignment(name="body", mesh=b1, material="pla", color_hex="#FF0000", slot=1),
            ComponentAssignment(name="trim", mesh=b2, material="petg", color_hex="#0000FF", slot=2),
        ],
        out_3mf,
    )
    insp = inspect_3mf_assignments(out_3mf)
    assert len(insp["objects"]) == 2
    assert len(insp["basematerials"]) == 2

    colored = trimesh.creation.box(extents=[20, 20, 20])
    fcols = np.zeros((len(colored.faces), 4), dtype=np.uint8)
    fcols[: len(fcols) // 2] = [255, 0, 0, 255]
    fcols[len(fcols) // 2 :] = [0, 255, 0, 255]
    colored.visual.face_colors = fcols
    seg = segment_mesh_by_vertex_colors(colored, max_colors=4)
    assert seg["segmented"] is True
    assert seg["palette_count"] == 2

    # 4. Print outcomes: refuse to generalize from 1 print, aggregate at >= 3.
    proj = tmp_path / "outproj"
    proj.mkdir()
    record_print_outcome(proj, fit_accuracy="tight", notes="test 1", material="pla", nozzle_mm=0.4)
    assert recommend_from_outcomes(list_print_outcomes(proj), material="pla", nozzle_mm=0.4)["sufficient_evidence"] is False
    record_print_outcome(proj, fit_accuracy="tight", notes="test 2", material="pla", nozzle_mm=0.4)
    record_print_outcome(proj, fit_accuracy="good", notes="test 3", material="pla", nozzle_mm=0.4)
    rec3 = recommend_from_outcomes(list_print_outcomes(proj), material="pla", nozzle_mm=0.4)
    assert rec3["sufficient_evidence"] is True
    assert any("clearance" in r.lower() for r in rec3["recommendations"])


def test_serve_revise_blocked_during_active_job(tmp_path: Path) -> None:
    import urllib.request
    import urllib.error
    from studio import serve

    proj_dir = tmp_path / "projects"
    p = proj_dir / "active-car"
    _make_box_stl(p / "exports" / "stl" / "mesh.stl", extents=(80.0, 180.0, 55.0))
    (p / "project.json").write_text(json.dumps({"project_type": "generative", "manufacturing_artifact": "exports/stl/mesh.stl", "published_dimensions_mm": {"x": 80, "y": 180, "z": 55}, "dimension_axis": "length"}), encoding="utf-8")
    (tmp_path / ".cache").mkdir(parents=True, exist_ok=True)
    (tmp_path / ".cache" / "active_project.txt").write_text(str(p.resolve()), encoding="utf-8")

    with (
        patch.object(serve, "workspace_root", return_value=tmp_path),
        patch.object(serve, "projects_dir", return_value=proj_dir),
    ):
        serve._ACTIVE_JOB_ID = "job-busy"
        serve._set_job("running", "Generating", "Busy", "active-car", None, None, job_id="job-busy")
        srv = serve.ThreadingHTTPServer(("127.0.0.1", 0), serve._ViewerHandler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/revise",
                data=json.dumps({"instruction": "Make it 20 mm longer"}).encode("utf-8"),
                method="POST",
                headers={"Content-Type": "application/json"},
            )
            with pytest.raises(urllib.error.HTTPError) as exc_info:
                urllib.request.urlopen(req, timeout=3)
            assert exc_info.value.code == 409
        finally:
            serve._set_job("idle", "", "", None, None, None)
            srv.shutdown()
            srv.server_close()
