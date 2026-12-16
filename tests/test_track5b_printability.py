"""Spatially targeted printability analysis without a live slicer."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import trimesh

from studio.pipeline import build_project
from studio.printability import analyze_printability


def test_thin_fin_and_nozzle_challenge_locate_the_fin_region() -> None:
    base = trimesh.creation.box(extents=(40.0, 40.0, 10.0))
    base.apply_translation([0.0, 0.0, 5.0])
    # Thin 0.5 mm decorative fin at X=16, Z=16..28
    fin = trimesh.creation.box(extents=(0.5, 16.0, 12.0))
    fin.apply_translation([16.0, 0.0, 16.0])
    combined = trimesh.util.concatenate([base, fin])

    res = analyze_printability(combined, nozzle_mm=0.4, samples=700, part_name="finned")
    assert res["toolpath_verified"] is False
    by_cat = {f["category"]: f for f in res["findings"]}
    assert "thin_features" in by_cat
    assert by_cat["thin_features"]["evidence_class"] == "measured_geometry"
    assert by_cat["thin_features"]["region"]["center_mm"][0] > 10.0
    assert "nozzle_challenge" in by_cat
    assert by_cat["nozzle_challenge"]["evidence_class"] == "inferred_risk"


def test_narrow_gap_and_overhang_report_spatial_regions() -> None:
    left = trimesh.creation.box(extents=(10.0, 20.0, 12.0))
    left.apply_translation([-5.25, 0.0, 6.0])
    right = trimesh.creation.box(extents=(10.0, 20.0, 12.0))
    right.apply_translation([5.25, 0.0, 6.0])
    bridge = trimesh.creation.box(extents=(28.0, 20.0, 4.0))
    bridge.apply_translation([8.0, 0.0, 14.0])
    mesh = trimesh.util.concatenate([left, right, bridge])

    res = analyze_printability(mesh, nozzle_mm=0.4, samples=800, part_name="gapped")
    by_cat = {f["category"]: f for f in res["findings"]}
    assert "narrow_gaps" in by_cat
    assert abs(by_cat["narrow_gaps"]["region"]["center_mm"][0]) < 3.0
    assert "unsupported_horizontal" in by_cat
    assert by_cat["unsupported_horizontal"]["region"]["center_mm"][2] > 10.0


def test_enclosed_cavity_and_slender_bed_contact_are_detected() -> None:
    outer = trimesh.creation.box(extents=(30.0, 30.0, 30.0))
    outer.apply_translation([0.0, 0.0, 15.0])
    inner = trimesh.creation.box(extents=(10.0, 10.0, 10.0))
    inner.apply_translation([0.0, 0.0, 15.0])
    inner.invert()
    hollow = trimesh.util.concatenate([outer, inner])
    res_cav = analyze_printability(hollow, nozzle_mm=0.4, samples=200, part_name="hollow")
    assert any(f["category"] == "enclosed_cavity" for f in res_cav["findings"])

    tower = trimesh.creation.box(extents=(4.0, 4.0, 40.0))
    tower.apply_translation([0.0, 0.0, 20.0])
    res_tall = analyze_printability(tower, nozzle_mm=0.4, samples=200, part_name="tower")
    assert any(f["category"] == "bed_contact_stability" for f in res_tall["findings"])


def test_pipeline_writes_printability_report_without_removing_details(tmp_path: Path) -> None:
    project = tmp_path / "printability-proj"
    (project / "src").mkdir(parents=True)
    (project / "src" / "design.py").write_text(
        """
import build123d as bd
from studio.design import Component, Design, Parameters

WARNINGS = []
params = Parameters(width=40.0)

def build(p: Parameters) -> Design:
    base = bd.Box(p.width, 30.0, 6.0, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    arm = bd.Pos(12.0, 0.0, 14.0) * bd.Box(24.0, 12.0, 4.0, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    pillar = bd.Pos(0.0, 0.0, 6.0) * bd.Box(8.0, 12.0, 8.0, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    return Design(
        name="printability-proj",
        description="Overhang printability test",
        parts=[Component(name="body", shape=base + pillar + arm, material="pla", min_wall_mm=2.4)],
    )
""",
        encoding="utf-8",
    )
    res = build_project(project, quality="draft", force=True)
    assert res["result"] == "pass"
    report = json.loads((project / "reports" / "printability.json").read_text(encoding="utf-8"))
    assert report["toolpath_verified"] is False
    assert any(f["category"] == "unsupported_horizontal" for f in report["findings"])
