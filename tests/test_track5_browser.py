"""Real browser-level WebUI regression test for Track 5 using Playwright + Microsoft Edge."""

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


def test_webui_visual_review_comparison_revision_and_outcomes(tmp_path: Path) -> None:
    playwright_sync = pytest.importorskip("playwright.sync_api")
    from studio import serve

    proj_dir = tmp_path / "projects"
    p = proj_dir / "camaro-demo"
    _make_stl(p / "exports" / "stl" / "mesh.stl", (80.0, 180.0, 55.0))
    (p / "previews").mkdir(parents=True, exist_ok=True)
    (p / "previews" / "manifest.json").write_text(
        json.dumps(
            {
                "name": "camaro-demo",
                "stamp": "rev-1",
                "readiness": "GEOMETRY_VALIDATED",
                "parts": [{"name": "mesh", "stl": "/models/mesh.stl", "color": "#C8C2B8", "explode": [0, 0, 0]}],
            }
        ),
        encoding="utf-8",
    )
    (p / "previews" / "stamp.txt").write_text("rev-1", encoding="utf-8")

    # Candidates for before/after preview
    for cid in ("cand-orig", "cand-rev"):
        cdir = p / "candidates" / cid
        _make_stl(cdir / "candidate.stl", (80.0, 180.0, 55.0))
        (cdir / "candidate.json").write_text(
            json.dumps({"candidate_id": cid, "model": "trellis2", "seed": 1, "readiness": "GEOMETRY_VALIDATED", "eligible": True}),
            encoding="utf-8",
        )

    (p / "reports").mkdir(parents=True, exist_ok=True)
    (p / "reports" / "visual_review.json").write_text(
        json.dumps(
            {
                "review_status": "consistent",
                "severity": "none",
                "confirmed_findings": [],
                "unobservable_requirements": ["Undercarriage details"],
            }
        ),
        encoding="utf-8",
    )
    (p / "reports" / "correction_history.json").write_text(
        json.dumps(
            {
                "initial_candidate_id": "cand-orig",
                "selected_candidate_id": "cand-rev",
                "history": [{"action": "run_max_resolution", "accepted": True, "reason": "Improved front grille crispness"}],
            }
        ),
        encoding="utf-8",
    )
    (p / "project.json").write_text(
        json.dumps(
            {
                "project_type": "generative",
                "name": "camaro-demo",
                "published_readiness": "GEOMETRY_VALIDATED",
                "published_revision": "rev-1",
                "manufacturing_artifact": "exports/stl/mesh.stl",
                "published_dimensions_mm": {"x": 80.0, "y": 180.0, "z": 55.0},
                "dimension_axis": "length",
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / ".cache").mkdir(parents=True, exist_ok=True)
    (tmp_path / ".cache" / "active_project.txt").write_text(str(p.resolve()), encoding="utf-8")

    with (
        patch.object(serve, "workspace_root", return_value=tmp_path),
        patch.object(serve, "projects_dir", return_value=proj_dir),
    ):
        serve._set_job("idle", "", "", None, None, None)
        srv = serve.ThreadingHTTPServer(("127.0.0.1", 0), serve._ViewerHandler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with playwright_sync.sync_playwright() as pw:
                browser = pw.chromium.launch(channel="msedge", headless=True)
                page = browser.new_page(viewport={"width": 1280, "height": 840})
                errors: list[str] = []
                page.on("pageerror", lambda err: errors.append(str(err)))

                page.goto(f"http://127.0.0.1:{port}/", wait_until="networkidle")
                page.wait_for_selector("#visualReviewCard", state="visible", timeout=5000)
                assert "Important features look consistent" in page.inner_text("#visualReviewBadge")

                page.wait_for_selector("#compareCard", state="visible", timeout=5000)
                assert "Improved design available" in page.inner_text("#compareSummary")
                page.click("#previewOrigBtn")
                page.wait_for_timeout(300)
                assert "Previewing candidate cand-orig" in page.inner_text("#status")

                # Test revision interpretation in real UI
                page.fill("#revInput", "Make it 20 mm longer")
                page.click("#revBtn")
                page.wait_for_function(
                    "() => document.getElementById('revStatus').textContent.includes('200.0 mm')",
                    timeout=120000,  # Revision includes real Bambu preparation.
                )
                assert "200.0 mm" in page.inner_text("#revStatus")

                # Test print outcome recording in real UI
                page.locator("summary", has_text="Record Print Outcome").click()
                page.fill("#outNotes", "Clean surface, easy support removal")
                page.click("#recordOutcomeBtn")
                page.wait_for_timeout(400)
                assert "Saved outcome" in page.inner_text("#outcomeStatus")
                assert errors == []
                browser.close()
        finally:
            srv.shutdown()
            srv.server_close()
