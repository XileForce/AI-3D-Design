"""Track 4B regression tests: atomic admission, cancellation commit boundary, slice/candidate integrity, and unified dispatch."""

from __future__ import annotations

import base64
import io
import json
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import pytest
import trimesh
from PIL import Image

from studio import candidates, intent, manifest, orchestrator, serve, slicer


def _start_server() -> tuple[ThreadingHTTPServer, int]:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), serve._ViewerHandler)
    port = int(srv.server_address[1])
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, port


def _req(url: str, *, method: str = "GET", body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"} if data is not None else {},
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return int(resp.status), json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return int(exc.code), json.loads(exc.read().decode("utf-8"))
        except urllib.error.URLError:
            if attempt == 2:
                raise
            time.sleep(0.1)


def test_atomic_simultaneous_job_admission_and_stale_callback_guard(tmp_path: Path) -> None:
    proj_dir = tmp_path / "projects"
    proj_dir.mkdir()
    barrier = threading.Barrier(2)
    release = threading.Event()

    def _fake_exec(req, **kwargs):
        release.wait(timeout=5)
        return {"status": "failed", "generation": {"readiness": "VALIDATION_FAILED", "mesh": {"published": False}}}

    with (
        patch.object(serve, "workspace_root", return_value=tmp_path),
        patch.object(serve, "projects_dir", return_value=proj_dir),
        patch("studio.orchestrator.execute_design_request", side_effect=_fake_exec),
    ):
        serve._set_job("idle", "", "", None, None, None)
        srv, port = _start_server()
        try:
            def _submit(idx: int) -> int:
                barrier.wait(timeout=3)
                code, _ = _req(
                    f"http://127.0.0.1:{port}/api/generate",
                    method="POST",
                    body={"project": f"Car {idx}", "description": f"Car {idx}"},
                )
                return code

            with ThreadPoolExecutor(max_workers=2) as pool:
                codes = list(pool.map(_submit, [1, 2]))
            assert sorted(codes) == [200, 409]

            # Stale job_id callback cannot overwrite active job state.
            serve._set_job("failed", "Stale", "Old job", "Car 1", job_id="stale_old_id")
            _, js = _req(f"http://127.0.0.1:{port}/api/job-status")
            assert js["state"] == "running"
            assert js["stage"] != "Stale"
        finally:
            release.set()
            time.sleep(0.05)
            srv.shutdown()
            srv.server_close()


def test_publish_candidate_requires_checksum_mandatory_review_sha_and_cancel_boundary(tmp_path: Path) -> None:
    project = tmp_path / "projects" / "cand-4b"
    cdir = project / "candidates" / "c1"
    (cdir / "previews").mkdir(parents=True)
    stl = cdir / "candidate.stl"
    trimesh.creation.box(extents=[30, 30, 30]).export(stl)
    from studio.fingerprint import file_sha256

    stl_sha = file_sha256(stl)

    # Missing stl_sha256 must be rejected.
    rec_no_sha = {
        "candidate_id": "c1",
        "model": "trellis2",
        "seed": 1,
        "quality": "balanced",
        "height_mm": 30.0,
        "eligible": True,
        "readiness": "GEOMETRY_VALIDATED",
        "design_fidelity_status": "NO_MEANINGFUL_DAMAGE",
    }
    (cdir / "candidate.json").write_text(json.dumps(rec_no_sha), encoding="utf-8")
    with pytest.raises(ValueError, match="missing required stl_sha256"):
        candidates.publish_candidate(project, "c1")

    # REVIEW_REQUIRED with allow_review=True but NO approved_sha256 must be rejected.
    rec_rev = dict(rec_no_sha, stl_sha256=stl_sha, design_fidelity_status="REVIEW_REQUIRED")
    (cdir / "candidate.json").write_text(json.dumps(rec_rev), encoding="utf-8")
    with pytest.raises(PermissionError, match="requires explicit approved_sha256"):
        candidates.publish_candidate(project, "c1", allow_review=True)

    # Cancel event set before publish_candidate prevents publication.
    tok = threading.Event()
    tok.set()
    with pytest.raises(RuntimeError, match="cancelled before commit"):
        candidates.publish_candidate(project, "c1", allow_review=True, approved_sha256=stl_sha, cancel_event=tok)
    assert not (project / "exports" / "stl" / "mesh.stl").exists()


def test_live_slice_checks_revision_and_report_checksum_and_recovers_corrupt_cache(tmp_path: Path) -> None:
    project = tmp_path / "projects" / "slice-live"
    (project / "exports" / "stl").mkdir(parents=True)
    (project / "exports" / "3mf").mkdir(parents=True)
    (project / "reports").mkdir(parents=True)
    art = project / "exports" / "stl" / "mesh.stl"
    trimesh.creation.box(extents=[20, 20, 20]).export(art)
    val = project / "reports" / "mesh_validation.json"
    val.write_text(json.dumps({"readiness": "GEOMETRY_VALIDATED", "revision": "r2"}), encoding="utf-8")

    s3mf = project / "exports" / "3mf" / "slice-live_sliced.3mf"
    s3mf.write_bytes(b"fake-3mf")
    srep = project / "reports" / "slice_report.json"
    srep.write_text(json.dumps({"settings_fingerprint": "fp1"}), encoding="utf-8")

    from studio.fingerprint import file_sha256, manufacturing_fingerprint

    manifest.write_manifest(
        project,
        {
            "name": "slice-live",
            "published_revision": "r2",
            "published_readiness": "GEOMETRY_VALIDATED",
            "manufacturing_artifact": "exports/stl/mesh.stl",
            "manufacturing_checksum": file_sha256(art),
            "validation": "reports/mesh_validation.json",
            "validation_checksum": file_sha256(val),
            "published_manufacturing_fingerprint": manufacturing_fingerprint(),
            "slice_verified": True,
            "slice_revision": "r1",  # Mismatched revision!
            "slice_artifact": "exports/3mf/slice-live_sliced.3mf",
            "slice_artifact_checksum": file_sha256(s3mf),
            "slice_report": "reports/slice_report.json",
            "slice_report_checksum": file_sha256(srep),
            "slice_settings_fingerprint": "fp1",
            "slice_source_checksum": file_sha256(art),
        },
    )
    assert manifest.live_status(project)["slice_verified_live"] is False

    # Matching revision & valid report checksum -> True; tampered report -> False.
    manifest.update_manifest(project, {"slice_revision": "r2"})
    assert manifest.live_status(project)["slice_verified_live"] is True
    srep.write_text("{corrupt", encoding="utf-8")
    assert manifest.live_status(project)["slice_verified_live"] is False


def test_orchestrator_direct_reference_unsuitable_gate_and_exceptional_refinement(tmp_path: Path) -> None:
    proj_root = tmp_path / "projects"
    proj_root.mkdir()
    ref_img = tmp_path / "car.png"
    Image.new("RGB", (64, 64), (120, 120, 120)).save(ref_img)

    # 1. Direct supplied reference in standard mode must call generate_from_image and NOT generate_reference_image.
    with (
        patch("studio.paths.workspace_root", return_value=tmp_path),
        patch("studio.orchestrator.generate_reference_image") as mock_flux,
        patch(
            "studio.orchestrator.generate_from_image",
            return_value={"readiness": "GEOMETRY_VALIDATED", "mesh": {"staged": True, "print_stl": str(ref_img), "manifest_fields": {"published_revision": "r", "manufacturing_checksum": "sha"}}},
        ) as mock_gfi,
        patch("studio.critic.evaluate_candidate_visually", return_value={"available": False, "review_status": "unavailable"}),
    ):
        res = orchestrator.execute_design_request(
            intent.DesignRequest(
                project_name="ref-car",
                description="Recreate this Camaro",
                quality_mode="standard",
                size_mm=180.0,
                dimension_axis="length",
                references=[str(ref_img)],
            )
        )
        assert res["status"] == "manual_review_required"
        assert not mock_flux.called
        assert mock_gfi.called
        assert mock_gfi.call_args.kwargs["defer_publish"] is True

    # 2. run_text_to_3d must raise if all generated references fail suitability.
    with (
        patch("studio.paths.workspace_root", return_value=tmp_path),
        patch("studio.orchestrator.generate_reference_image", return_value={"image": str(ref_img), "assessment": {"suitable": False}}),
    ):
        with pytest.raises(RuntimeError, match="did not pass suitability checks"):
            orchestrator.run_text_to_3d("bad-ref", "dragon", max_ref_attempts=1)

    # 3. Exceptional mode runs balanced candidates + final refinement, keeping stronger balanced winner if refinement is inferior.
    bal_stl = tmp_path / "bal.stl"
    fin_stl = tmp_path / "fin.stl"
    bal_stl.write_bytes(b"balanced")
    fin_stl.write_bytes(b"final")
    bal_win = {
        "candidate_id": "bal_1",
        "model": "trellis2",
        "seed": 1,
        "quality": "balanced",
        "stl": str(bal_stl),
        "stl_sha256": "bal-sha",
        "eligible": True,
        "readiness": "GEOMETRY_VALIDATED",
        "design_fidelity_status": "NO_MEANINGFUL_DAMAGE",
        "reference_fidelity": {"observed_view_silhouette_iou": 0.90, "aspect_agreement": 0.98},
        "stats": {"components": 1},
        "checks": [],
    }
    fin_worse = {
        "candidate_id": "fin_1",
        "model": "trellis2",
        "seed": 1,
        "quality": "final",
        "stl": str(fin_stl),
        "stl_sha256": "fin-sha",
        "eligible": True,
        "readiness": "VALIDATED_WITH_WARNINGS",
        "design_fidelity_status": "MINOR_ACCEPTABLE_CHANGES",
        "reference_fidelity": {"observed_view_silhouette_iou": 0.65, "aspect_agreement": 0.80},
        "stats": {"components": 2},
        "checks": [{"status": "warn"}],
    }
    with (
        patch("studio.paths.workspace_root", return_value=tmp_path),
        patch(
            "studio.candidates.generate_candidates",
            side_effect=[
                {"candidates": [bal_win], "selection": {"selected": "bal_1"}},
                {"candidates": [fin_worse], "selection": {"selected": "fin_1"}},
            ],
        ) as mock_gc,
        patch(
            "studio.critic.evaluate_candidate_visually",
            return_value={"available": True, "review_status": "consistent", "severity": "none", "confirmed_findings": [], "mandatory_requirements_failed": [], "geometry_sha256": "bal-sha", "critic_qualification": {"qualified": True}},
        ),
        patch("studio.critic.compare_candidates_visually", return_value={"available": False}),
        patch("studio.vision.unload_vision_model", return_value=True),
        patch("studio.candidates.publish_candidate", return_value={"published": True, "revision": "r", "manufacturing_checksum": "bal-sha"}) as mock_pub,
    ):
        ex = orchestrator.execute_design_request(
            intent.DesignRequest(
                project_name="exc-car",
                slice_after=False,  # Isolate reference and refinement gates.
                description="Recreate this Camaro",
                quality_mode="exceptional",
                references=[str(ref_img)],
            )
        )
        assert ex["status"] == "completed"
        assert mock_gc.call_count == 2
        assert mock_gc.call_args_list[1].kwargs["quality"] == "final"
        assert mock_pub.call_args.args[1] == "bal_1"


def test_upload_reference_and_revise_endpoints(tmp_path: Path) -> None:
    proj_dir = tmp_path / "projects"
    proj_dir.mkdir()
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (200, 100, 50)).save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    with (
        patch.object(serve, "workspace_root", return_value=tmp_path),
        patch.object(serve, "projects_dir", return_value=proj_dir),
    ):
        srv, port = _start_server()
        try:
            code, up = _req(
                f"http://127.0.0.1:{port}/api/upload-reference",
                method="POST",
                body={"project": "My Upload", "filename": "ref.png", "data_base64": b64},
            )
            assert code == 200
            assert up["uploaded"] is True
            assert Path(up["path"]).is_file()

            # Invalid image payload rejected with HTTP 400.
            bad_code, _ = _req(
                f"http://127.0.0.1:{port}/api/upload-reference",
                method="POST",
                body={"project": "My Upload", "filename": "bad.png", "data_base64": base64.b64encode(b"notanimage").decode()},
            )
            assert bad_code == 400

            # Revision endpoint routes artistic edits cleanly without overwriting geometry.
            serve._pointer().parent.mkdir(parents=True, exist_ok=True)
            serve._pointer().write_text(str((proj_dir / "my-upload").resolve()), encoding="utf-8")
            rcode, rbody = _req(
                f"http://127.0.0.1:{port}/api/revise",
                method="POST",
                body={"instruction": "Make the wings shorter"},
            )
            assert rcode == 200
            assert rbody["status"] == "needs_cad_agent"
            assert rbody["classification"]["kind"] == "artistic_change"
        finally:
            srv.shutdown()
            srv.server_close()
