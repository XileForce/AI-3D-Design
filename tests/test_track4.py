"""Track 4 regression tests: server lifecycle, slice isolation, candidate integrity, routing, and vase ribs."""

from __future__ import annotations

import hashlib
import json
import threading
import time
import urllib.error
import urllib.request
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import pytest
import trimesh

from studio import bambu, candidates, intent, manifest, meshops, orchestrator, serve, slicer


def _start_server() -> tuple[ThreadingHTTPServer, int]:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), serve._ViewerHandler)
    port = int(srv.server_address[1])
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, port


def _req(url: str, *, method: str = "GET", body: dict | None = None, headers: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = {"Content-Type": "application/json"} if data is not None else {}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return int(resp.status), json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return int(exc.code), json.loads(exc.read().decode("utf-8"))


def test_immutable_startup_fingerprint_and_cross_origin_rejection(tmp_path: Path) -> None:
    (tmp_path / "projects").mkdir()
    with (
        patch.object(serve, "workspace_root", return_value=tmp_path),
        patch.object(serve, "projects_dir", return_value=tmp_path / "projects"),
    ):
        srv, port = _start_server()
        try:
            with patch.object(serve, "server_fingerprint", return_value="changed_on_disk_999"):
                code, health = _req(f"http://127.0.0.1:{port}/api/health")
                assert code == 200
                assert health["fingerprint"] == serve._STARTUP_FINGERPRINT
                assert health["fingerprint"] != "changed_on_disk_999"
                assert "startup_time" in health
                assert "active_slices" in health

            # Cross-origin POST must be rejected with HTTP 403.
            code, err = _req(
                f"http://127.0.0.1:{port}/api/cancel",
                method="POST",
                body={},
                headers={"Origin": "https://evil.example"},
            )
            assert code == 403
            assert "forbidden" in err["error"].lower()
        finally:
            srv.shutdown()
            srv.server_close()


def test_cancelling_state_blocks_new_job_and_active_slice_blocks_shutdown(tmp_path: Path) -> None:
    proj_dir = tmp_path / "projects"
    proj_dir.mkdir()
    started = threading.Event()
    allow_exit = threading.Event()

    def _slow_exec(req, **kwargs):
        started.set()
        allow_exit.wait(timeout=5)
        raise RuntimeError("Stopped after cancel")

    with (
        patch.object(serve, "workspace_root", return_value=tmp_path),
        patch.object(serve, "projects_dir", return_value=proj_dir),
        patch("studio.orchestrator.execute_design_request", side_effect=_slow_exec),
    ):
        serve._set_job("idle", "", "", None, None, None)
        srv, port = _start_server()
        try:
            code, _ = _req(
                f"http://127.0.0.1:{port}/api/generate",
                method="POST",
                body={"project": "Slow Dragon", "description": "A dragon statue"},
            )
            assert code == 200
            assert started.wait(timeout=3)

            # Cancel puts job into "cancelling" until worker thread actually stops.
            ccode, cbody = _req(f"http://127.0.0.1:{port}/api/cancel", method="POST", body={})
            assert ccode == 200
            assert cbody["cancelling"] is True
            _, js = _req(f"http://127.0.0.1:{port}/api/job-status")
            assert js["state"] == "cancelling"

            # New generation must be blocked with 409 while cancelling!
            code2, _ = _req(
                f"http://127.0.0.1:{port}/api/generate",
                method="POST",
                body={"project": "Second", "description": "Another dragon"},
            )
            assert code2 == 409

            allow_exit.set()
            for _ in range(40):
                _, js = _req(f"http://127.0.0.1:{port}/api/job-status")
                if js["state"] == "cancelled":
                    break
                time.sleep(0.03)
            assert js["state"] == "cancelled"

            # Active slicing blocks graceful shutdown with 409.
            with serve._JOB_LOCK:
                serve._ACTIVE_SLICES = 1
            scode, serr = _req(f"http://127.0.0.1:{port}/api/shutdown", method="POST", body={})
            assert scode == 409
            assert "slicing" in serr["error"].lower()
        finally:
            with serve._JOB_LOCK:
                serve._ACTIVE_SLICES = 0
            allow_exit.set()
            srv.shutdown()
            srv.server_close()


def test_cancelled_job_never_publishes_mesh(tmp_path: Path) -> None:
    project = tmp_path / "projects" / "cancel-pub"
    (project / "exports" / "stl").mkdir(parents=True)
    src_stl = tmp_path / "cube.stl"
    trimesh.creation.box(extents=[20, 20, 20]).export(src_stl)
    tok = threading.Event()
    tok.set()
    with pytest.raises(RuntimeError, match="cancelled"):
        meshops.import_and_prepare(src_stl, project, height_mm=20.0, cancel_event=tok)
    assert not (project / "exports" / "stl" / "mesh.stl").exists()


def _make_fake_sliced_3mf(path: Path, *, gcode: str = "; layer num/total_layer_count: 1/10\nG1 X10 Y10 E1.0\n", outside: str = "false") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    slice_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<config><header><header_item key="X-BBL-Client-Version" value="02.09.02.65"/></header>'
        f'<plate><metadata key="prediction" value="120"/><metadata key="weight" value="12.5"/>'
        f'<metadata key="outside" value="{outside}"/><metadata key="support_used" value="false"/>'
        f'<metadata key="nozzle_diameters" value="0.4,0.4"/></plate></config>'
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("Metadata/plate_1.gcode", gcode * 10)
        zf.writestr("Metadata/slice_info.config", slice_xml)


def test_slice_experiment_isolation_immutable_cache_and_stale_publish_guard(tmp_path: Path) -> None:
    project = tmp_path / "projects" / "iso-test"
    (project / "exports" / "stl").mkdir(parents=True)
    (project / "exports" / "3mf").mkdir(parents=True)
    (project / "reports").mkdir(parents=True)

    art = project / "exports" / "stl" / "mesh.stl"
    trimesh.creation.box(extents=[20, 20, 20]).export(art)
    val = project / "reports" / "mesh_validation.json"
    val.write_text(json.dumps({"readiness": "GEOMETRY_VALIDATED", "revision": "r1"}), encoding="utf-8")

    from studio.fingerprint import file_sha256, manufacturing_fingerprint

    art_sha = file_sha256(art)
    manifest.write_manifest(
        project,
        {
            "name": "iso-test",
            "published_revision": "r1",
            "published_readiness": "GEOMETRY_VALIDATED",
            "manufacturing_artifact": "exports/stl/mesh.stl",
            "manufacturing_checksum": art_sha,
            "validation": "reports/mesh_validation.json",
            "validation_checksum": file_sha256(val),
            "published_manufacturing_fingerprint": manufacturing_fingerprint(),
        },
    )

    class _FakeProc:
        returncode = 0

        def communicate(self, timeout=None):
            return "", ""

    def _fake_popen(cmd, **kwargs):
        out_idx = cmd.index("--export-3mf") + 1
        _make_fake_sliced_3mf(Path(cmd[out_idx]))
        return _FakeProc()

    fake_profiles = {
        "machine": {},
        "process": {},
        "filament": {},
        "filaments": [{}],
        "provenance": {"nozzle_mm": 0.4, "material": "pla"},
        "settings_fingerprint": "fp_test_1",
    }

    with (
        patch("studio.slicer.discover_studio", return_value={"executable": __file__, "version": "02.09.02.65"}),
        patch("studio.slicer.resolve_h2d_profiles", return_value=fake_profiles),
        patch("studio.slicer.subprocess.Popen", side_effect=_fake_popen),
    ):
        # 1. Experiment (update_project=False) must NOT write exports/3mf/<project>_sliced.3mf.
        exp_rep = slicer.slice_artifact(project, update_project=False)
        assert exp_rep["verified"] is True
        assert exp_rep["isolated"] is True
        assert not (project / "exports" / "3mf" / "iso-test_sliced.3mf").exists()

        # 2. Cache hit with update_project=True publishes sliced 3MF without overwriting published_readiness.
        pub_rep = slicer.slice_artifact(project, update_project=True)
        assert pub_rep["cached"] is True
        assert (project / "exports" / "3mf" / "iso-test_sliced.3mf").is_file()
        m = manifest.read_manifest(project)
        assert m["published_readiness"] == "GEOMETRY_VALIDATED"
        assert m["slice_verified"] is True

        # 3. open_decision distinguishes geometry vs sliced.
        dec_auto = manifest.open_decision(project, mode="auto")
        dec_geom = manifest.open_decision(project, mode="geometry")
        assert dec_auto["allowed"] is True and dec_auto["artifact_kind"] == "sliced"
        assert dec_geom["allowed"] is True and dec_geom["artifact_kind"] == "geometry"

        # 4. If geometry changes while slicing is running, _publish_slice_result rejects stale slice.
        manifest.update_manifest(project, {"manufacturing_checksum": "different_sha"})
        with pytest.raises(RuntimeError, match="changed while slicing"):
            slicer._publish_slice_result(
                project,
                Path(exp_rep["sliced_3mf"]),
                exp_rep,
                artifact_sha=art_sha,
                settings_fp="fp_test_1",
                check_published_sha=True,
            )


def test_publish_candidate_path_traversal_checksum_and_review_binding(tmp_path: Path) -> None:
    project = tmp_path / "projects" / "cand-sec"
    cdir = project / "candidates" / "c1"
    (cdir / "previews").mkdir(parents=True)
    stl = cdir / "candidate.stl"
    trimesh.creation.box(extents=[30, 30, 30]).export(stl)
    from studio.fingerprint import file_sha256

    stl_sha = file_sha256(stl)
    rec = {
        "candidate_id": "c1",
        "model": "trellis2",
        "seed": 1,
        "quality": "balanced",
        "height_mm": 30.0,
        "dimension_axis": "length",
        "eligible": True,
        "readiness": "GEOMETRY_VALIDATED",
        "design_fidelity_status": "REVIEW_REQUIRED",
        "stats": {"extents_mm": [30.0, 30.0, 30.0]},
        "checks": [],
        "stl": str(stl),
        "stl_sha256": stl_sha,
    }
    (cdir / "candidate.json").write_text(json.dumps(rec), encoding="utf-8")

    # Path traversal blocked.
    with pytest.raises(ValueError, match="Invalid candidate path"):
        candidates.publish_candidate(project, "../outside")

    # Wrong approved_sha256 blocked.
    with pytest.raises(PermissionError, match="re-approval required"):
        candidates.publish_candidate(project, "c1", allow_review=True, approved_sha256="wrong_sha")

    # Tampered STL blocked.
    stl.write_bytes(stl.read_bytes() + b"\x00")
    with pytest.raises(ValueError, match="checksum mismatch"):
        candidates.publish_candidate(project, "c1", allow_review=True)


def test_word_boundary_routing_and_length_metadata(tmp_path: Path) -> None:
    # "standing" must NOT trigger "stand" -> artistic dragon.
    r1 = intent.route_design(intent.DesignBrief(description="A dragon standing on a rock"))
    assert r1["method"] == "generative_text_to_3d"

    # Vehicle mounting bracket must route to parametric CAD.
    r2 = intent.route_design(intent.DesignBrief(description="Recreate this Camaro dashboard mounting bracket"))
    assert r2["method"] == "parametric_cad"

    # Empty STL dir must NOT report has_mesh=True.
    p = tmp_path / "proj"
    (p / "exports" / "stl").mkdir(parents=True)
    r3 = intent.route_design(intent.DesignBrief(description="Resize this dragon"), project_dir=p)
    assert r3["method"] != "mesh_modification"

    # Anatomy revision must NOT classify as deterministic resize.
    rev = intent.classify_revision("Make the dragon's wings shorter", project_type="generative")
    assert rev["kind"] == "artistic_change"

    # Scale ratio calculation.
    assert intent.scale_ratio_to_mm(4690.0, 24.0) == 195.42

    # execute_design_request returns needs_cad_agent for functional CAD without design.py.
    cad_res = orchestrator.execute_design_request(
        intent.DesignRequest(project_name="camaro-bracket", description="Camaro dashboard mounting bracket")
    )
    assert cad_res["status"] == "needs_cad_agent"


def test_twisted_ribbed_vase_vertical_ribs_not_horizontal() -> None:
    from projects.demos.twisted_ribbed_vase.src.design import build, params

    design = build(params)
    bbox = design.parts[0].shape.bounding_box()
    # Previously horizontal ribs blew X/Y out to ~269 mm; vertical ribs stay <= 105 mm and Z == 135 mm.
    assert bbox.size.X < 105.0
    assert bbox.size.Y < 105.0
    assert abs(bbox.size.Z - params.height) < 0.1
