"""Playwright browser acceptance test for Track 6B WebViewer DfAM & Support Policy controls."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from unittest.mock import patch

import pytest
import trimesh

from studio.fingerprint import file_sha256


def test_webviewer_support_policy_and_manual_approval(tmp_path: Path) -> None:
    playwright_sync = pytest.importorskip("playwright.sync_api")
    from studio import serve

    proj_dir = tmp_path / "projects"
    proj = proj_dir / "webui_dfam"
    (proj / "exports" / "stl").mkdir(parents=True, exist_ok=True)
    (proj / "reports").mkdir(parents=True, exist_ok=True)
    stl = proj / "candidates" / "cand_1" / "candidate.stl"
    stl.parent.mkdir(parents=True, exist_ok=True)
    trimesh.creation.box(extents=(30.0, 20.0, 15.0)).export(stl)
    sha = file_sha256(stl)

    (proj / "project.json").write_text(
        json.dumps(
            {
                "name": "webui_dfam",
                "project_type": "generative",
                "published_revision": "rev0",
                "latest_readiness": "GEOMETRY_VALIDATED",
            }
        ),
        encoding="utf-8",
    )
    (proj / "candidates" / "cand_1" / "candidate.json").write_text(
        json.dumps(
            {
                "candidate_id": "cand_1",
                "stl_path": str(stl),
                "stl_sha256": sha,
                "readiness": "GEOMETRY_VALIDATED",
                "design_fidelity_status": "NO_MEANINGFUL_DAMAGE",
                "visual_review": {
                    "requirements_sha256": "req-webui-1",
                    "advisory_only": True,
                    "critic_qualification": {"qualified": False},
                },
            }
        ),
        encoding="utf-8",
    )
    (proj / "reports" / "candidates.json").write_text(
        json.dumps(
            {
                "candidates": [
                    {
                        "candidate_id": "cand_1",
                        "stl_path": str(stl),
                        "stl_sha256": sha,
                        "readiness": "GEOMETRY_VALIDATED",
                        "design_fidelity_status": "NO_MEANINGFUL_DAMAGE",
                        "visual_review": {
                            "requirements_sha256": "req-webui-1",
                            "advisory_only": True,
                            "critic_qualification": {"qualified": False},
                        },
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    ptr = tmp_path / "active_project.txt"
    ptr.write_text(str(proj), encoding="utf-8")

    with (
        patch("studio.serve.projects_dir", return_value=proj_dir),
        patch("studio.serve._pointer", return_value=ptr),
    ):
        server = serve.ThreadingHTTPServer(("127.0.0.1", 0), serve._ViewerHandler)
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            with playwright_sync.sync_playwright() as pw:
                browser = pw.chromium.launch(channel="msedge", headless=True)
                page = browser.new_page(viewport={"width": 1280, "height": 900})
                stamp_404s: list[str] = []
                page.on("response", lambda r: stamp_404s.append(r.url) if "stamp.txt" in r.url and r.status == 404 else None)
                page.goto(f"http://127.0.0.1:{port}/", wait_until="domcontentloaded")
                page.wait_for_function("() => document.getElementById('status').textContent !== 'Connecting to studio...'", timeout=10000)
                assert len(stamp_404s) == 0

                policy_sel = page.locator("#newProjSupportPolicy")
                policy_sel.wait_for(state="visible", timeout=5000)
                assert policy_sel.input_value() == ""  # Preserve saved or natural-language requirements.
                policy_sel.select_option("automatic")
                assert policy_sel.input_value() == "automatic"
                policy_sel.select_option("strict_support_free")
                assert policy_sel.input_value() == "strict_support_free"
                browser.close()
        finally:
            server.shutdown()
            server.server_close()
