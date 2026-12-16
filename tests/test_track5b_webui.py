"""Browser and HTTP tests for WebUI CAD parameter editor, revision restore, and workflow."""

from __future__ import annotations

import threading
from pathlib import Path
from unittest.mock import patch

import pytest
import trimesh

from studio import serve
from studio.pipeline import build_project


def _write_param_project(project: Path) -> None:
    (project / "src").mkdir(parents=True, exist_ok=True)
    (project / "src" / "design.py").write_text(
        """
import build123d as bd
from studio.design import Component, Constraint, Design, Parameter, Parameters

def _wall_fits(v):
    if v["wall"] * 2 < v["width"]:
        return None
    return "wall is too thick for width."

WARNINGS = []
params = Parameters(
    width=Parameter(40, minimum=20, maximum=100, increment=2, display_name="Width", group="Size"),
    depth=Parameter(30, minimum=15, maximum=80, increment=1, display_name="Depth", group="Size"),
    height=Parameter(14, minimum=6, maximum=40, increment=1, display_name="Height", group="Size"),
    material=Parameter("pla", kind="enum", choices=("pla", "petg"), display_name="Material", group="Material"),
    vented=Parameter(False, display_name="Vented", group="Advanced"),
    wall=Parameter(2.4, minimum=1.2, maximum=25, increment=0.4, display_name="Wall", group="Advanced", constraints=("wall_fits",)),
    constraints=(Constraint("wall_fits", ("width", "wall"), _wall_fits),),
)

def build(p: Parameters) -> Design:
    box = bd.Box(p.width, p.depth, p.height, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    return Design(
        name="ui-param-box",
        description="WebUI parameter editor test box",
        parts=[Component(name="body", shape=box, material=p.material, color="#3A7CA5")],
    )
""",
        encoding="utf-8",
    )


def test_webui_parameter_editor_preview_apply_and_restore(tmp_path: Path) -> None:
    playwright_sync = pytest.importorskip("playwright.sync_api")

    proj_root = tmp_path / "projects"
    project = proj_root / "ui-param-box"
    _write_param_project(project)
    with patch("studio.paths.projects_dir", return_value=proj_root):
        first = build_project(project, quality="draft", force=True)
    assert first["result"] == "pass"
    rev1 = first["revision"]
    source_before = (project / "src" / "design.py").read_bytes()

    (tmp_path / ".cache").mkdir(parents=True, exist_ok=True)
    (tmp_path / ".cache" / "active_project.txt").write_text(str(project.resolve()), encoding="utf-8")

    with (
        patch.object(serve, "workspace_root", return_value=tmp_path),
        patch.object(serve, "projects_dir", return_value=proj_root),
        patch("studio.paths.projects_dir", return_value=proj_root),
        patch("studio.printer_intelligence.workspace_root", return_value=tmp_path),
    ):
        serve._set_job("idle", "", "", None, None, None)
        srv = serve.ThreadingHTTPServer(("127.0.0.1", 0), serve._ViewerHandler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with playwright_sync.sync_playwright() as pw:
                browser = pw.chromium.launch(
                    channel="msedge",
                    headless=True,
                    args=["--enable-webgl", "--use-gl=angle", "--use-angle=swiftshader"],
                )
                page = browser.new_page(viewport={"width": 1280, "height": 840})
                preview_calls: list[str] = []
                page.on("request", lambda req: preview_calls.append(req.url) if "/api/parameters/" in req.url else None)
                page.goto(f"http://127.0.0.1:{port}/", wait_until="domcontentloaded")
                page.wait_for_selector("#paramInput_width", timeout=15000)

                # Slider drag must NOT trigger a rebuild request
                page.fill("#paramSlider_width", "64")
                page.dispatch_event("#paramSlider_width", "input")
                assert page.input_value("#paramInput_width") == "64"
                assert preview_calls == []

                # Explicit Preview builds into preview cache without publishing
                page.click("#paramPreviewBtn")
                page.wait_for_function(
                    "() => document.getElementById('paramStatus').textContent.includes('Previewing edited parameters')",
                    timeout=15000,
                )
                assert any("/api/parameters/preview" in u for u in preview_calls)
                published_ext = trimesh.load(project / "exports" / "stl" / "body.stl", force="mesh").bounding_box.extents
                assert published_ext[0] == pytest.approx(40.0, abs=0.3)

                # Invalid value shows validation error without publishing
                page.fill("#paramInput_width", "41")
                page.click("#paramApplyBtn")
                page.wait_for_selector("#paramError:not([style*='display: none'])", timeout=10000)
                assert "steps" in page.text_content("#paramError").lower()

                # Valid Apply invokes build123d and updates published STL while leaving design.py untouched
                page.fill("#paramInput_width", "64")
                page.select_option("#paramInput_material", "petg")
                page.click("#paramApplyBtn")
                page.wait_for_function(
                    "() => document.getElementById('paramStatus').textContent.includes('Parameters applied')",
                    timeout=20000,
                )
                published_after = trimesh.load(project / "exports" / "stl" / "body.stl", force="mesh").bounding_box.extents
                assert published_after[0] == pytest.approx(64.0, abs=0.3)
                assert (project / "src" / "design.py").read_bytes() == source_before

                # Stage distinction text is present
                stages_txt = page.text_content("#artifactStages") or ""
                assert "Design:" in stages_txt and "Manufacturing:" in stages_txt and "Prepared Slice:" in stages_txt

                # Restore first revision from Revision History
                page.click("#revisionsCard summary")
                page.wait_for_selector("#revisionsList button", timeout=10000)
                restore_btn = page.locator("#revisionsList .cand-row", has_text=rev1).locator("button")
                restore_btn.click()
                page.wait_for_function(
                    "() => document.getElementById('paramInput_width').value === '40'",
                    timeout=15000,
                )
                restored_ext = trimesh.load(project / "exports" / "stl" / "body.stl", force="mesh").bounding_box.extents
                assert restored_ext[0] == pytest.approx(40.0, abs=0.3)

                # H2D Printer & Slicing Plan card works in browser
                page.click("#printerCard summary")
                page.select_option("#printerPlate", "Textured PEI")
                page.click("#printerSaveBtn")
                page.wait_for_function(
                    "() => document.getElementById('printerSummary').textContent.includes('Textured PEI')",
                    timeout=10000,
                )
                page.click("#printerPlanBtn")
                page.wait_for_function(
                    "() => document.getElementById('printerPlanOut').textContent.includes('Purpose:') && document.getElementById('printerPlanOut').textContent.includes('Objective:')",
                    timeout=10000,
                )
                browser.close()
        finally:
            srv.shutdown()
            srv.server_close()
