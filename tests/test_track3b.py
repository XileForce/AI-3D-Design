"""Track 3B regression tests: mesh ingestion, repair fidelity, publication safety, and validation."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import trimesh

from studio.manifest import live_status, open_decision, read_manifest
from studio.meshops import assess_print_mesh, import_and_prepare, load_manufacturing_mesh, validate_mesh
from studio.pipeline import build_project
from studio.repair import evaluate_fidelity, repair_progressive
from studio.revisions import publish_staging, recover_publication, restore_revision


def _mesh_project(tmp_path: Path, name: str = "mesh-proj") -> Path:
    project = tmp_path / name
    project.mkdir(parents=True, exist_ok=True)
    (project / "project.json").write_text(
        json.dumps({"manifest_version": 1, "project_type": "generative", "name": name}),
        encoding="utf-8",
    )
    return project


# --- Mesh ingestion & STL round-trip ---

def test_stl_roundtrip_cube_curved_multipart_and_defective(tmp_path: Path):
    cube = trimesh.creation.box(extents=(20, 20, 20))
    cube_stl = tmp_path / "cube.stl"
    cube.export(cube_stl)
    rep = assess_print_mesh(cube_stl, 20.0)
    assert rep["readiness"] == "GEOMETRY_VALIDATED"
    assert rep["stats"]["watertight"] is True
    assert rep["stats"]["components"] == 1
    assert abs(rep["stats"]["volume"] - 8000.0) < 1.0

    sphere = trimesh.creation.icosphere(subdivisions=3, radius=15.0)
    sphere_stl = tmp_path / "sphere.stl"
    sphere.export(sphere_stl)
    rep_s = assess_print_mesh(sphere_stl, 30.0)
    assert rep_s["stats"]["watertight"] is True
    assert rep_s["stats"]["nonmanifold_edges"] == 0

    b1 = trimesh.creation.box(extents=(10, 10, 10))
    b2 = trimesh.creation.box(extents=(10, 10, 10))
    b2.apply_translation([25, 0, 0])
    multi = trimesh.util.concatenate([b1, b2])
    multi_stl = tmp_path / "multi.stl"
    multi.export(multi_stl)
    rep_m = assess_print_mesh(multi_stl, 10.0)
    assert rep_m["stats"]["watertight"] is True
    assert rep_m["stats"]["components"] == 2

    broken = cube.copy()
    broken.faces = broken.faces[2:]
    broken_stl = tmp_path / "broken.stl"
    broken.export(broken_stl)
    rep_b = assess_print_mesh(broken_stl, 20.0)
    assert rep_b["readiness"] == "VALIDATION_FAILED"
    assert rep_b["stats"]["watertight"] is False


def test_geometry_only_welding_strips_uv_and_normal_splits(tmp_path: Path):
    box = trimesh.creation.box(extents=(12, 12, 12))
    # Unweld every triangle to simulate UV-seam / split-normal vertex duplication.
    verts = box.vertices[box.faces.reshape(-1)]
    faces = np.arange(len(verts)).reshape(-1, 3)
    split = trimesh.Trimesh(vertices=verts, faces=faces, process=False)
    assert len(split.vertices) == 36
    assert not split.is_watertight

    glb_path = tmp_path / "split.glb"
    split.export(glb_path)
    loaded, info = load_manufacturing_mesh(glb_path, y_up_to_z_up=True)
    assert loaded.is_watertight
    assert len(loaded.vertices) == 8
    assert info["source_coord_system"] == "y_up"
    assert info["manufacturing_coord_system"] == "z_up"


def test_orientation_preserved_without_double_rotation(tmp_path: Path):
    project = _mesh_project(tmp_path, "orient-test")
    # Tall along Y in glTF Y-up space -> should become tall along Z (30 mm) once.
    tall_y = trimesh.creation.box(extents=(10, 30, 10))
    glb = tmp_path / "tall.glb"
    tall_y.export(glb)

    first = import_and_prepare(glb, project, height_mm=60.0, y_up_to_z_up=True)
    assert first["published"] is True
    ext1 = first["assessment"]["stats"]["extents_mm"]
    assert abs(ext1[2] - 60.0) < 0.1
    assert abs(ext1[0] - 20.0) < 0.2

    # Repair stored input without --y-up: must NOT forget Y-up or double-rotate.
    stored_input = Path(first["original"])
    second = import_and_prepare(stored_input, project, height_mm=90.0, y_up_to_z_up=None)
    assert second["published"] is True
    ext2 = second["assessment"]["stats"]["extents_mm"]
    assert abs(ext2[2] - 90.0) < 0.1
    assert abs(ext2[0] - 30.0) < 0.2


# --- Repair & Detail preservation ---

def test_repair_valid_unchanged_and_multipart_preserved():
    b1 = trimesh.creation.box(extents=(10, 10, 10))
    b2 = trimesh.creation.box(extents=(10, 10, 10))
    b2.apply_translation([20, 0, 0])
    multi = trimesh.util.concatenate([b1, b2])
    repaired, report = repair_progressive(multi)
    assert report["outcome"] == "REPAIR_NOT_REQUIRED"
    assert report["after"]["components"] == 2


def test_repair_large_missing_surface_and_inverted_winding():
    sphere = trimesh.creation.icosphere(subdivisions=2, radius=15.0)
    inverted = sphere.copy()
    inverted.invert()
    rep_inv, report_inv = repair_progressive(inverted, physical_mm=True)
    assert report_inv["outcome"] != "REPAIR_FAILED"
    assert rep_inv.is_watertight
    assert float(rep_inv.volume) > 0

    # Remove a patch of faces -> volumetric fallback closes it and keeps fidelity.
    open_sphere = sphere.copy()
    open_sphere.faces = open_sphere.faces[10:]
    rep_open, report_open = repair_progressive(open_sphere, physical_mm=True)
    assert report_open["outcome"] in {"TOPOLOGICAL_REPAIR_SUCCESS", "RECONSTRUCTION_SUCCESS", "REPAIR_SUCCESS_WITH_DETAIL_LOSS"}
    assert rep_open.is_watertight


def test_fidelity_rejects_excessive_detail_loss():
    big = trimesh.creation.icosphere(subdivisions=2, radius=20.0)
    tiny = trimesh.creation.icosphere(subdivisions=2, radius=3.0)
    fid = evaluate_fidelity(big, tiny)
    assert fid["area_ratio"] < 0.1


def test_original_pixal3d_fixture_regression():
    fixture = Path("projects/benchmark-figurine/archive/fixtures/original_pixal3d_failed.glb")
    if not fixture.is_file():
        pytest.skip("Local original Pixal3D GLB fixture not present.")
    mesh, _ = load_manufacturing_mesh(fixture, y_up_to_z_up=True)
    from studio.meshops import center_on_bed, scale_to_height

    scaled = center_on_bed(scale_to_height(mesh, 80.0))
    repaired, report = repair_progressive(scaled, physical_mm=True, nozzle_mm=0.4)
    assert report["outcome"] != "REPAIR_FAILED"
    assert repaired.is_watertight
    assert report["after"]["nonmanifold_edges"] == 0


# --- Validation & Publication Safety ---

def test_failed_resize_preserves_published_dimensions_and_checksum(tmp_path: Path):
    from studio.fingerprint import file_sha256

    project = _mesh_project(tmp_path, "resize-safe")
    box = trimesh.creation.box(extents=(10, 10, 10))
    good = tmp_path / "good.stl"
    box.export(good)

    ok = import_and_prepare(good, project, height_mm=80.0)
    assert ok["published"] is True
    stl_path = project / "exports" / "stl" / "mesh.stl"
    digest = file_sha256(stl_path)

    # Attempt an oversized 500 mm resize that fails H2D print volume.
    fail = import_and_prepare(good, project, height_mm=500.0)
    assert fail["published"] is False
    assert file_sha256(stl_path) == digest
    manifest = read_manifest(project)
    assert manifest["published_dimensions_mm"]["height"] == 80.0
    assert manifest["requested_dimensions_mm"]["height"] == 500.0


def test_write_ahead_intent_crash_recovery(tmp_path: Path):
    project = tmp_path / "crash-wal"
    (project / "exports").mkdir(parents=True)
    (project / "exports" / "marker.txt").write_text("published", encoding="utf-8")
    backup = project / ".cache" / "publish_backup" / "exports"
    backup.parent.mkdir(parents=True)
    (project / "exports").rename(backup)
    (project / "exports").mkdir()
    (project / "exports" / "marker.txt").write_text("half-written", encoding="utf-8")
    journal = project / ".cache" / "publish_journal.json"
    journal.write_text(
        json.dumps([{"action": "intent_backup", "name": "exports"}, {"action": "intent_replace", "name": "exports"}]),
        encoding="utf-8",
    )
    assert recover_publication(project) is True
    assert (project / "exports" / "marker.txt").read_text(encoding="utf-8") == "published"


def test_generative_revision_restore_reconciles_manifest(tmp_path: Path):
    project = _mesh_project(tmp_path, "restore-gen")
    box = trimesh.creation.box(extents=(10, 10, 10))
    stl = tmp_path / "box.stl"
    box.export(stl)

    r1 = import_and_prepare(stl, project, height_mm=40.0)
    rev1 = read_manifest(project)["published_revision"]
    r2 = import_and_prepare(stl, project, height_mm=80.0)
    assert abs(read_manifest(project)["published_dimensions_mm"]["height"] - 80.0) < 0.1

    restore_revision(project, rev1)
    assert abs(read_manifest(project)["published_dimensions_mm"]["height"] - 40.0) < 0.1
    assert open_decision(project)["allowed"] is True


def test_corrupted_report_and_cad_project_protection(tmp_path: Path):
    project = _mesh_project(tmp_path, "corrupt-rep")
    box = trimesh.creation.box(extents=(10, 10, 10))
    stl = tmp_path / "box.stl"
    box.export(stl)
    import_and_prepare(stl, project, height_mm=30.0)
    assert open_decision(project)["allowed"] is True

    # Corrupt validation report -> open_decision must refuse.
    (project / "reports" / "mesh_validation.json").write_text("{corrupt", encoding="utf-8")
    assert open_decision(project)["allowed"] is False

    # CAD project must refuse generative mesh import.
    cad_proj = tmp_path / "cad-proj"
    (cad_proj / "src").mkdir(parents=True)
    (cad_proj / "src" / "design.py").write_text("# cad\n", encoding="utf-8")
    with pytest.raises(ValueError, match="parametric CAD project"):
        import_and_prepare(stl, cad_proj, height_mm=30.0)


def test_cached_cad_recovery_clears_stale_failure_metadata(tmp_path: Path, monkeypatch):
    from studio import paths

    monkeypatch.setattr(paths, "projects_dir", lambda: tmp_path)
    proj = tmp_path / "cad-recover"
    (proj / "src").mkdir(parents=True)
    good_src = """
from studio.design import Component, Design, Parameters
from studio.geometry import rounded_box
params = Parameters(size=20)
def build(p):
    return Design(name="cad-recover", description="box", parts=[Component(name="body", shape=rounded_box(p.size, p.size, p.size, 2, [], "cad-recover"), material="pla", expected_size_mm=(p.size, p.size, p.size))])
"""
    bad_src = """
from studio.design import Component, Design, Parameters
from studio.geometry import rounded_box
params = Parameters(size=500)
def build(p):
    return Design(name="cad-recover", description="too big", parts=[Component(name="body", shape=rounded_box(p.size, p.size, p.size, 2, [], "cad-recover"), material="pla", expected_size_mm=(p.size, p.size, p.size))])
"""
    (proj / "src" / "design.py").write_text(good_src, encoding="utf-8")
    res_a = build_project(str(proj), quality="draft")
    assert res_a["result"] == "pass"

    (proj / "src" / "design.py").write_text(bad_src, encoding="utf-8")
    res_b = build_project(str(proj), quality="draft")
    assert res_b["result"] == "fail"
    assert read_manifest(proj)["latest_readiness"] == "VALIDATION_FAILED"

    # Revert to A -> cache hit must clear failure metadata.
    (proj / "src" / "design.py").write_text(good_src, encoding="utf-8")
    res_a2 = build_project(str(proj), quality="draft")
    assert res_a2["result"] == "pass"
    m = read_manifest(proj)
    assert m["latest_readiness"] in {"GEOMETRY_VALIDATED", "VALIDATED_WITH_WARNINGS"}
    assert m["stale"] is False
    assert m.get("failed_revision") is None


def test_manufacturing_profile_change_invalidates_open_decision(tmp_path: Path, monkeypatch):
    project = _mesh_project(tmp_path, "mfg-fp")
    box = trimesh.creation.box(extents=(10, 10, 10))
    stl = tmp_path / "box.stl"
    box.export(stl)
    import_and_prepare(stl, project, height_mm=30.0)
    assert live_status(project)["stale"] is False

    import studio.manifest as m_mod
    monkeypatch.setattr(m_mod, "manufacturing_fingerprint", lambda: "changed-printer-profile")
    status = live_status(project)
    assert status["manufacturing_stale"] is True
    assert status["stale"] is True
    assert open_decision(project)["allowed"] is False


def test_localized_thin_features_detected():
    # A 100 x 0.5 x 100 mm thin plate has p5 thickness ~0.5 mm < 0.8 mm target.
    plate = trimesh.creation.box(extents=(100, 0.5, 100))
    rep = validate_mesh(plate, requested_height_mm=100.0, nozzle_mm=0.4)
    thin = [c for c in rep["checks"] if c["name"] == "localized_thin_features"]
    assert thin and thin[0]["status"] == "warn"
