"""Playwright browser verification for Track 6A Phase L WebViewer fixes."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from unittest.mock import patch

import pytest
import trimesh


def _make_stl(path: Path, extents: tuple[float, float, float]) -> None:
    mesh = trimesh.creation.box(extents=extents)
    mesh.apply_translation([0.0, 0.0, extents[2] / 2.0])
    path.parent.mkdir(parents=True, exist_ok=True)
    mesh.export(path)


def test_webui_draft_status_no_stamp_404_and_unclipped_approve(tmp_path: Path) -> None:
    playwright_sync = pytest.importorskip("playwright.sync_api")
    from studio import serve

    proj_dir = tmp_path / "projects"
    p = proj_dir / "draft-camaro"
    p.mkdir(parents=True, exist_ok=True)
    (p / "project.json").write_text(
        json.dumps({"name": "draft-camaro", "project_type": "generative", "published_readiness": "DRAFT"}),
        encoding="utf-8",
    )
    # Candidate with long model name & advisory visual review, no published previews/stamp.txt yet.
    cand_dir = p / "candidates" / "20261215T175133-pixal3d_multiview-s1-91f534"
    _make_stl(cand_dir / "candidate.stl", (70.7, 180.0, 50.2))
    (cand_dir / "candidate.json").write_text(
        json.dumps(
            {
                "candidate_id": "20261215T175133-pixal3d_multiview-s1-91f534",
                "model": "pixal3d_multiview",
                "seed": 1,
                "stl_sha256": "abc123",
                "eligible": True,
                "readiness": "VALIDATED_WITH_WARNINGS",
                "design_fidelity_status": "NO_MEANINGFUL_DAMAGE",
                "visual_requirement_state": "advisory_unqualified",
                "stats": {"extents_mm": [70.7, 180.0, 50.2]},
                "visual_review": {
                    "available": True,
                    "review_status": "consistent",
                    "advisory_only": True,
                    "requirements_sha256": "req-1",
                },
            }
        ),
        encoding="utf-8",
    )
    (p / "reports").mkdir(parents=True, exist_ok=True)
    (p / "reports" / "visual_review.json").write_text(
        json.dumps(
            {
                "available": True,
                "review_status": "consistent",
                "advisory_only": True,
                "confirmed_findings": [],
                "unobservable_requirements": [],
            }
        ),
        encoding="utf-8",
    )

    ptr = tmp_path / "active_project.txt"
    ptr.write_text(str(p), encoding="utf-8")

    with (
        patch("studio.serve.projects_dir", return_value=proj_dir),
        patch("studio.serve._pointer", return_value=ptr),
    ):
        server = serve.ThreadingHTTPServer(("127.0.0.1", 0), serve._ViewerHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with playwright_sync.sync_playwright() as pw:
                browser = pw.chromium.launch(channel="msedge", headless=True)
                page = browser.new_page(viewport={"width": 1280, "height": 800})
                stamp_404s: list[str] = []
                page.on("response", lambda resp: stamp_404s.append(resp.url) if "stamp.txt" in resp.url and resp.status == 404 else None)
                page.goto(f"http://127.0.0.1:{port}/", wait_until="domcontentloaded")
                page.wait_for_function("() => document.getElementById('status').textContent !== 'Connecting to studio...'", timeout=10000)

                status_text = page.locator("#status").text_content() or ""
                assert "Connecting to studio" not in status_text
                assert len(stamp_404s) == 0, f"Unexpected /stamp.txt 404s: {stamp_404s}"

                vr_badge = page.locator("#visualReviewBadge").text_content() or ""
                assert "Advisory" in vr_badge

                mfg_text = page.locator("#mfgFlags").text_content() or ""
                assert "Geometry:" in mfg_text
                assert "Visual: Advisory only" in mfg_text
                assert "Approved: No" in mfg_text
                assert "Physical test: Required" in mfg_text

                approve_btn = page.locator("#candidatesList button", has_text="Approve").first
                approve_btn.wait_for(state="visible", timeout=5000)
                sidebar_box = page.locator("#sidebar").bounding_box()
                btn_box = approve_btn.bounding_box()
                assert sidebar_box is not None and btn_box is not None
                assert btn_box["width"] > 20
                assert btn_box["x"] + btn_box["width"] <= sidebar_box["x"] + sidebar_box["width"] + 1.0
                browser.close()
        finally:
            server.shutdown()
            server.server_close()
