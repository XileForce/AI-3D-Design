"""Regression tests for WebUI server lifecycle, API endpoints, cancellation, and mesh topology preservation."""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import numpy as np
import trimesh

from studio import meshops, repair, serve


def _start_test_server(tmp_path: Path) -> tuple[ThreadingHTTPServer, int]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), serve._ViewerHandler)
    port = int(server.server_address[1])
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


def _http_json(url: str, *, method: str = "GET", body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"} if data is not None else {},
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return int(resp.status), json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return int(exc.code), json.loads(exc.read().decode("utf-8"))


def test_health_and_empty_project_state(tmp_path: Path) -> None:
    proj_dir = tmp_path / "projects"
    proj_dir.mkdir()
    with (
        patch.object(serve, "workspace_root", return_value=tmp_path),
        patch.object(serve, "projects_dir", return_value=proj_dir),
    ):
        srv, port = _start_test_server(tmp_path)
        try:
            code, health = _http_json(f"http://127.0.0.1:{port}/api/health")
            assert code == 200
            assert health["ok"] is True
            assert health["service"] == serve.SERVER_SERVICE_ID
            assert health["api_version"] == serve.SERVER_API_VERSION
            assert isinstance(health["fingerprint"], str) and len(health["fingerprint"]) == 16
            assert health["workspace"] == str(tmp_path.resolve())
            assert isinstance(health["pid"], int)
            assert {"health", "projects", "state", "generate", "cancel", "slice", "length_axis"} <= set(
                health["capabilities"]
            )

            code, projs = _http_json(f"http://127.0.0.1:{port}/api/projects")
            assert code == 200
            assert projs["projects"] == []

            code, state = _http_json(f"http://127.0.0.1:{port}/api/state")
            assert code == 200
            assert state["active"] is False
            assert state["name"] is None
            assert state["tone"] == "muted"
        finally:
            srv.shutdown()
            srv.server_close()


def test_slugify_project_names_with_spaces() -> None:
    assert serve._slugify_project("1967 Camaro") == "1967-camaro"
    assert serve._slugify_project("  My   Dragon Statue! ") == "my-dragon-statue"
    assert serve._slugify_project("!!!") == "custom-design"


def test_concurrent_generate_guard_and_genuine_cancel(tmp_path: Path) -> None:
    proj_dir = tmp_path / "projects"
    proj_dir.mkdir()
    started = threading.Event()
    release = threading.Event()

    def _fake_run_text_to_3d(project, prompt, **kwargs):
        on_pid = kwargs.get("on_prompt_id")
        if callable(on_pid):
            on_pid("test-prompt-123")
        started.set()
        cancel_ev = kwargs.get("cancel_event")
        for _ in range(100):
            if cancel_ev is not None and cancel_ev.is_set():
                raise RuntimeError("Cancelled by user.")
            if release.is_set():
                break
            time.sleep(0.02)
        raise RuntimeError("Stopped")

    with (
        patch.object(serve, "workspace_root", return_value=tmp_path),
        patch.object(serve, "projects_dir", return_value=proj_dir),
        patch("studio.paths.projects_dir", return_value=proj_dir),
        patch("studio.orchestrator.resolve_project", side_effect=lambda name: proj_dir / str(name).lower().replace(" ", "-")),
        patch("studio.orchestrator.run_text_to_3d", side_effect=_fake_run_text_to_3d),
        patch("studio.comfy_client.ComfyClient.interrupt_if_current", return_value=True) as mock_interrupt,
    ):
        serve._set_job("idle", "", "", None, None, None)
        serve._JOB_TOKENS.clear()

        srv, port = _start_test_server(tmp_path)
        try:
            code, body = _http_json(
                f"http://127.0.0.1:{port}/api/generate",
                method="POST",
                body={
                    "project": "1967 Camaro",
                    "description": "1967 Camaro",
                    "size_mm": 180,
                    "dimension_axis": "length",
                },
            )
            assert code == 200
            assert body["started"] is True
            assert body["project"] == "1967-camaro"
            assert body["dimension_axis"] == "length"
            assert started.wait(timeout=3)

            # Second concurrent generate must be rejected with HTTP 409.
            code2, body2 = _http_json(
                f"http://127.0.0.1:{port}/api/generate",
                method="POST",
                body={"project": "Second Car", "description": "Car"},
            )
            assert code2 == 409
            assert "already running" in body2["error"].lower()

            # Cancel must set _CANCEL_EVENT and call ComfyClient.interrupt_if_current.
            ccode, cbody = _http_json(f"http://127.0.0.1:{port}/api/cancel", method="POST", body={})
            assert ccode == 200
            assert cbody["cancelled"] is True
            assert serve._JOB_TOKENS[body["job_id"]].is_set()
            assert mock_interrupt.called

            # Wait for background thread to finish; state must never be "completed" / "Design ready".
            for _ in range(50):
                _, js = _http_json(f"http://127.0.0.1:{port}/api/job-status")
                if js["state"] in ("cancelled", "failed"):
                    break
                time.sleep(0.05)
            assert js["state"] in ("cancelled", "failed")
            assert "design ready" not in (js.get("stage", "") + js.get("detail", "")).lower()
        finally:
            release.set()
            srv.shutdown()
            srv.server_close()


def test_outdated_server_detection_and_refuses_non_studio_process() -> None:
    class _LegacyHandler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(404)
            self.end_headers()

        def log_message(self, *args):
            return

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _LegacyHandler)
    port = int(srv.server_address[1])
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        with patch.object(serve, "_listening_studio_pid", return_value=(99999, False)):
            st = serve.viewer_status(port)
            assert st["running"] is True
            assert st["compatible"] is False
            assert st["legacy_or_unknown"] is True

            import pytest

            with pytest.raises(RuntimeError, match="non-studio process"):
                serve.stop_viewer(port)
    finally:
        srv.shutdown()
        srv.server_close()


def test_scale_to_dimension_length_axis() -> None:
    box = trimesh.creation.box(extents=[20.0, 40.0, 10.0])
    scaled = meshops.scale_to_dimension(box, 180.0, axis="length")
    assert abs(max(scaled.extents[0], scaled.extents[1]) - 180.0) < 1e-4
    assert abs(scaled.extents[2] - 45.0) < 1e-4


def test_coincident_manifold_vertices_preserved_and_stl_roundtrip(tmp_path: Path) -> None:
    # Two watertight boxes sharing one coincident pinch vertex index pair (distinct indices, same xyz).
    b1 = trimesh.creation.box(extents=[10.0, 10.0, 10.0])
    b1.apply_translation([5.0, 5.0, 5.0])  # corner at (0,0,0)
    b2 = trimesh.creation.box(extents=[10.0, 10.0, 10.0])
    b2.apply_translation([-5.0, -5.0, -5.0])  # corner at (0,0,0)
    comb = trimesh.util.concatenate([b1, b2])
    assert comb.is_watertight

    glb = tmp_path / "pinch.glb"
    comb.export(glb)
    loaded, info = meshops.load_manufacturing_mesh(glb)
    assert loaded.is_watertight
    assert any("already watertight and manifold" in n.lower() for n in info["notes"])

    separated, groups = meshops._separate_coincident_manifold_vertices(loaded, eps_mm=0.002)
    assert groups >= 1
    stl = tmp_path / "pinch.stl"
    separated.export(stl)
    rt, _ = meshops.load_manufacturing_mesh(stl)
    assert rt.is_watertight
    _, counts = np.unique(rt.edges_sorted, axis=0, return_counts=True)
    assert int(np.sum(counts > 2)) == 0


def test_repair_removes_micro_fragment_pinch_speck_only() -> None:
    main = trimesh.creation.icosphere(subdivisions=2, radius=25.0)
    # Build a tiny closed tetrahedron sharing an exact short edge of `main` so merging creates 1 non-manifold edge.
    e0, e1 = main.vertices[main.edges_unique[0]]
    mid = (e0 + e1) * 0.5
    v2 = mid + np.array([0.02, 0.02, 0.0])
    v3 = mid + np.array([0.02, 0.0, 0.02])
    speck = trimesh.Trimesh(
        vertices=np.vstack([e0, e1, v2, v3]),
        faces=np.array([[0, 1, 2], [0, 3, 1], [1, 3, 2], [2, 3, 0]]),
        process=False,
    )
    comb = trimesh.util.concatenate([main, speck])
    repaired, report = repair.repair_progressive(comb, nozzle_mm=0.4, physical_mm=True)
    assert report["outcome"] in ("REPAIR_NOT_REQUIRED", "REPAIR_SUCCESS")
    assert repaired.is_watertight
    assert abs(float(repaired.area) - float(main.area)) < 1.0
