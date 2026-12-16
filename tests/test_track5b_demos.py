"""Deterministic geometry, export, and functional checks for the four Track 5B demos."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from studio.pipeline import build_project

DEMOS = (
    ("projects/demos/modular_enclosure", ("enclosure_body", "enclosure_lid")),
    ("projects/demos/adjustable_device_stand", ("device_stand",)),
    ("projects/demos/display_sculpture_base", ("pedestal_base", "decorative_insert", "sculpture_proxy")),
    ("projects/demos/modular_organizer", ("tray_left", "tray_right")),
)


@pytest.mark.parametrize("project_rel,expected_parts", DEMOS)
def test_phase_j_demo_exports_and_functional_checks(project_rel: str, expected_parts: tuple[str, ...]) -> None:
    root = Path(__file__).resolve().parents[1]
    project = root / project_rel
    res = build_project(project, quality="draft", force=False)
    assert res["result"] == "pass"
    assert Path(res["step"]).is_file()
    assert Path(res["threemf"]).is_file()
    assert (project / "previews" / "contact_sheet.png").is_file()
    assert (project / "reports" / "printability.json").is_file()

    validation = json.loads((project / "reports" / "validation.json").read_text(encoding="utf-8"))
    assert validation["result"] == "pass"
    for part_name in expected_parts:
        assert (project / "exports" / "stl" / f"{part_name}.stl").is_file()
        assert part_name in validation["printable_dimensions_mm"]
    functional = [c for c in validation["checks"] if c["name"].startswith("functional:")]
    assert functional, f"{project_rel} must have independent functional checks."
    assert all(c["status"] == "pass" for c in functional)
