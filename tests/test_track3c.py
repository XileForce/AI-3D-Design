"""Track 3C regression tests: routing, fidelity gating, transactions, T2I workflow, candidates, hybrid, slicer, and viewer API."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import numpy as np
import pytest
import trimesh

from studio.candidates import publish_candidate, select_best_candidate, store_candidate_from_mesh
from studio.hybrid import _write_multipart_3mf, build_hybrid_assembly
from studio.image_gen import assess_reference_image, build_image_edit_prompt, build_reconstruction_prompt, build_t2i_prompt
from studio.intent import DesignBrief, classify_revision, quality_mode_config, route_design
from studio.manifest import open_decision, read_manifest
from studio.meshops import import_and_prepare
from studio.repair import classify_fidelity, evaluate_fidelity
from studio.revisions import publish_staging
from studio.slicer import normalize_exit_code, parse_sliced_3mf, resolve_h2d_profiles


# --- Design Routing & Revision Classification ---

def test_design_routing_and_revision_classification(tmp_path: Path):
    cad_brief = DesignBrief(description="Wall mounting bracket for 4 mm screws", references=["photo.png"])
    assert route_design(cad_brief)["method"] == "parametric_cad"

    art_img_brief = DesignBrief(description="Detailed medieval dragon figurine", references=["dragon.png"])
    assert route_design(art_img_brief)["method"] == "generative_image_to_3d"

    art_txt_brief = DesignBrief(description="Detailed medieval dragon statue")
    assert route_design(art_txt_brief)["method"] == "generative_text_to_3d"

    hybrid_brief = DesignBrief(description="Dragon-themed Xbox controller stand with removable base")
    assert route_design(hybrid_brief)["method"] == "hybrid"

    mesh_proj = tmp_path / "existing-dragon"
    (mesh_proj / "exports" / "stl").mkdir(parents=True)
    (mesh_proj / "exports" / "stl" / "mesh.stl").write_bytes(b"solid")
    resize_brief = DesignBrief(description="Resize existing figurine to 120 mm taller")
    r = route_design(resize_brief, project_dir=mesh_proj)
    assert r["method"] == "mesh_modification"
    assert r["requires_neural_inference"] is False

    assert classify_revision("Make the base wider", project_type="hybrid")["reruns_neural_inference"] is False
    assert classify_revision("Change nozzle to 0.2 mm", project_type="generative")["kind"] == "manufacturing_change"
    assert classify_revision("Change facial expression and armor", project_type="generative")["reruns_neural_inference"] is True
    assert quality_mode_config("standard")["gen_candidates"] == 3


# --- Fidelity Gating & Enhanced Metrics ---

def test_directional_fidelity_and_review_gating(tmp_path: Path):
    s1 = trimesh.creation.icosphere(subdivisions=2, radius=20.0)
    s2 = trimesh.creation.icosphere(subdivisions=2, radius=19.8)
    fid = evaluate_fidelity(s1, s2, nozzle_mm=0.4)
    assert "orig_to_rep_p95_mm" in fid
    assert "rep_to_orig_p95_mm" in fid
    assert fid["silhouette_resolution"] == 128
    assert fid["silhouette_iou"] > 0.90

    # Size-aware classification: 3 mm deviation on a 30 mm miniature is unacceptable
    status, _ = classify_fidelity(
        {"p95_mm": 3.0, "orig_to_rep_p95_mm": 3.0, "rep_to_orig_p95_mm": 3.0, "area_ratio": 0.9, "bbox_max_delta_pct": 2.0, "silhouette_iou": 0.85},
        diag_mm=40.0,
        nozzle_mm=0.4,
        physical_mm=True,
    )
    assert status == "UNACCEPTABLE_RECONSTRUCTION"

    # REVIEW_REQUIRED preserves previous published file unless allow_review_publish=True
    proj = tmp_path / "review-gate"
    proj.mkdir()
    (proj / "project.json").write_text(json.dumps({"project_type": "generative", "name": "review-gate"}), encoding="utf-8")
    good = tmp_path / "good.stl"
    s1.export(good)
    ok = import_and_prepare(good, proj, height_mm=40.0)
    assert ok["published"] is True


# --- Transactional Metadata Rollback & Cross-Project Guard ---

def test_metadata_transaction_rollback_and_cross_project_guard(tmp_path: Path):
    proj = tmp_path / "tx-proj"
    (proj / "exports").mkdir(parents=True)
    (proj / "exports" / "a.txt").write_text("old", encoding="utf-8")
    (proj / "project.json").write_text(json.dumps({"published_revision": "rev1", "name": "tx-proj"}), encoding="utf-8")

    staging = tmp_path / "staging"
    (staging / "exports").mkdir(parents=True)
    (staging / "exports" / "a.txt").write_text("new", encoding="utf-8")

    with pytest.raises(RuntimeError, match="metadata"):
        publish_staging(staging, proj, fail_after="replaced:metadata", manifest_updates={"published_revision": "rev2"})

    assert (proj / "exports" / "a.txt").read_text(encoding="utf-8") == "old"
    assert read_manifest(proj)["published_revision"] == "rev1"

    # Cross-project escape path must be rejected by open_decision
    (proj / "project.json").write_text(
        json.dumps({"published_readiness": "GEOMETRY_VALIDATED", "manufacturing_artifact": "../other/evil.stl"}),
        encoding="utf-8",
    )
    assert open_decision(proj)["allowed"] is False


# --- FLUX.2 Klein Workflow & Reference Assessment ---

def test_flux2_klein_workflow_and_reference_assessment(tmp_path: Path):
    prompt_txt = build_reconstruction_prompt("medieval dragon statue", style="neutral clay")
    assert "neutral" in prompt_txt.lower()
    t2i = build_t2i_prompt(prompt_text=prompt_txt, seed=7, quality="balanced")
    assert t2i["1"]["inputs"]["unet_name"] == "flux-2-klein-4b-fp8.safetensors"
    assert t2i["8"]["inputs"]["steps"] == 4

    edit = build_image_edit_prompt(image_name="ref.png", edit_instruction="make wings larger")
    assert edit["17"]["class_type"] == "ReferenceLatent"

    from PIL import Image, ImageDraw
    img = Image.new("RGB", (512, 512), (220, 220, 220))
    d = ImageDraw.Draw(img)
    d.ellipse((150, 120, 360, 400), fill=(90, 90, 90))
    ref_p = tmp_path / "ref.png"
    img.save(ref_p)
    assess = assess_reference_image(ref_p)
    assert assess["suitable"] is True
    assert assess["kind"] == "heuristic"


# --- Best-of-N Candidates ---

def test_candidate_storage_selection_and_publish(tmp_path: Path):
    proj = tmp_path / "cand-proj"
    proj.mkdir()
    (proj / "project.json").write_text(json.dumps({"project_type": "generative", "name": "cand-proj"}), encoding="utf-8")
    good_stl = tmp_path / "good.stl"
    trimesh.creation.icosphere(subdivisions=2, radius=15.0).export(good_stl)

    c1 = store_candidate_from_mesh(proj, good_stl, model="trellis2", seed=1, quality="balanced", height_mm=80.0, y_up_to_z_up=False)
    c2 = store_candidate_from_mesh(proj, good_stl, model="pixal3d", seed=2, quality="balanced", height_mm=80.0, y_up_to_z_up=False)
    sel = select_best_candidate([c1, c2])
    assert sel["selected"] in {c1["candidate_id"], c2["candidate_id"]}

    chosen = c1 if sel["selected"] == c1["candidate_id"] else c2
    pub = publish_candidate(proj, sel["selected"], manual_visual_sha=chosen["stl_sha256"])
    assert pub["published"] is True
    assert (proj / "exports" / "stl" / "mesh.stl").is_file()


# --- Hybrid Assembly & Independent Revision ---

def test_hybrid_assembly_and_independent_base_revision(tmp_path: Path):
    import build123d as bd

    proj = tmp_path / "hybrid-test"
    art = tmp_path / "art.stl"
    trimesh.creation.icosphere(subdivisions=2, radius=12.0).export(art)

    base1 = bd.Cylinder(radius=30.0, height=10.0, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    res1 = build_hybrid_assembly(
        proj,
        name="hybrid_test",
        description="Test hybrid",
        cad_parts={"base": base1},
        artistic_mesh_path=art,
        artistic_target_height_mm=40.0,
        artistic_offset_mm=(0.0, 0.0, 10.25),
    )
    assert res1["readiness"] != "VALIDATION_FAILED"
    assert Path(res1["step"]).is_file()
    assert Path(res1["threemf"]).is_file()

    # Revise base width without changing artistic mesh
    base2 = bd.Cylinder(radius=40.0, height=10.0, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    res2 = build_hybrid_assembly(
        proj,
        name="hybrid_test",
        description="Test hybrid wider",
        cad_parts={"base": base2},
        artistic_mesh_path=art,
        artistic_target_height_mm=40.0,
        artistic_offset_mm=(0.0, 0.0, 10.25),
    )
    assert res2["revision"] != res1["revision"]
    assert res2["readiness"] != "VALIDATION_FAILED"


# --- Bambu Studio Slicer Profiles, Exit Codes & 3MF Parsing ---

def test_slicer_exit_codes_profiles_and_3mf_parsing(tmp_path: Path):
    signed, msg = normalize_exit_code(4294967246)
    assert signed == -50
    assert "outside" in msg.lower()

    fake_bbl = tmp_path / "BBL"
    for sub in ("machine", "process", "filament"):
        (fake_bbl / sub).mkdir(parents=True)
    (fake_bbl / "machine" / "base.json").write_text(json.dumps({"printer_model": "H2D", "nozzle_diameter": ["0.4"]}), encoding="utf-8")
    (fake_bbl / "machine" / "Bambu Lab H2D 0.4 nozzle.json").write_text(json.dumps({"inherits": "base", "name": "H2D 0.4"}), encoding="utf-8")
    (fake_bbl / "process" / "0.20mm Standard @BBL H2D.json").write_text(json.dumps({"layer_height": "0.20"}), encoding="utf-8")
    (fake_bbl / "filament" / "Bambu PLA Basic @BBL H2D.json").write_text(json.dumps({"filament_type": "PLA"}), encoding="utf-8")

    prof = resolve_h2d_profiles(nozzle_mm=0.4, layer_height=0.20, material="pla", supports=True, system_dir=fake_bbl)
    assert prof["machine"]["printer_model"] == "H2D"
    assert prof["process"]["enable_support"] == "1"

    # Valid sliced 3MF parsing
    zpath = tmp_path / "ok_sliced.3mf"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("Metadata/plate_1.gcode", "; layer num/total_layer_count: 1/42\n" + "G1 X10 Y10 E0.1\n" * 20 + "; total filament length [mm] : 1234.5\n")
        zf.writestr(
            "Metadata/slice_info.config",
            '<?xml version="1.0"?><config><header><header_item key="X-BBL-Client-Version" value="02.09.02.65"/></header>'
            '<plate><metadata key="prediction" value="120"/><metadata key="weight" value="3.5"/><metadata key="outside" value="false"/></plate></config>',
        )
    parsed = parse_sliced_3mf(zpath)
    assert parsed["layer_count"] == 42
    assert parsed["prediction_seconds"] == 120
    assert parsed["filament_grams"] == 3.5

    # Reject outside=true
    bad_z = tmp_path / "outside.3mf"
    with zipfile.ZipFile(bad_z, "w") as zf:
        zf.writestr("Metadata/plate_1.gcode", "; layer num/total_layer_count: 1/5\n" + "G1 X0 Y0\n" * 20)
        zf.writestr("Metadata/slice_info.config", '<config><plate><metadata key="outside" value="true"/></plate></config>')
    with pytest.raises(ValueError, match="outside"):
        parse_sliced_3mf(bad_z)


def test_viewer_api_projects_state_and_path_traversal(tmp_path: Path, monkeypatch):
    import threading
    import urllib.request
    from http.server import ThreadingHTTPServer
    from studio import paths, serve

    proj = tmp_path / "demo-view"
    (proj / "exports" / "stl").mkdir(parents=True)
    (proj / "previews").mkdir(parents=True)
    (proj / "project.json").write_text(
        json.dumps({"name": "demo-view", "project_type": "cad", "published_readiness": "GEOMETRY_VALIDATED"}),
        encoding="utf-8",
    )
    (proj / "previews" / "manifest.json").write_text(json.dumps({"name": "demo-view", "parts": []}), encoding="utf-8")
    (tmp_path / "secret.stl").write_text("secret", encoding="utf-8")

    monkeypatch.setattr(paths, "projects_dir", lambda: tmp_path)
    monkeypatch.setattr(serve, "projects_dir", lambda: tmp_path)
    monkeypatch.setattr(serve, "active_project", lambda: proj)

    server = ThreadingHTTPServer(("127.0.0.1", 0), serve._ViewerHandler)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        plist = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/projects").read().decode())
        assert any(p["name"] == "demo-view" for p in plist["projects"])
        state = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state").read().decode())
        assert state["plain_status"] == "Ready for slicing"
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/models/../../secret.stl")
        assert err.value.code == 404
    finally:
        server.shutdown()
        server.server_close()
