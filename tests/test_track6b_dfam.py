"""Track 6B + Addenda 1 & 2 DfAM, Support Policy, Layout, Toolpath, and Acceptance Tests."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
import trimesh

from studio.candidates import publish_candidate
from studio.fingerprint import file_sha256
from studio.intent import DesignBrief, brief_from_request, normalize_support_policy, DesignRequest
from studio.layout import (
    EXTRUDER_CLEARANCE_RADIUS_MM,
    WRAPPING_EXCLUDE_AREA,
    check_h2d_nozzle_reach,
    evaluate_sequential_printing,
    inspect_native_3mf_layout,
    plan_build_plate_layout,
)
from studio.orient import compare_orientations
from studio.planner import plan_purpose_driven_manufacturing, select_advanced_slicer_settings
from studio.printability import MATERIAL_OVERHANG_LIMITS_DEG, analyze_printability, resolve_overhang_threshold_deg
from studio.printer_intelligence import fetch_printer_telemetry, recommend_support_filament
from studio.slicer import inspect_gcode_toolpaths, parse_slicer_warnings, slice_artifact
from studio.specs import assess_dimensional_accuracy, lookup_known_proportions


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _box_mesh(extents: tuple[float, float, float], center: tuple[float, float, float] | None = None) -> trimesh.Trimesh:
    m = trimesh.creation.box(extents=extents)
    if center is not None:
        m.apply_translation(center)
    else:
        m.apply_translation([0.0, 0.0, extents[2] * 0.5])
    return m


# ---------------------------------------------------------------------------
# Phase O Cases 1 & 2: Mandatory F-1 Engine Cluster Regression (Archived Failing vs Corrected)
# ---------------------------------------------------------------------------

def test_f1_engine_cluster_failing_vs_corrected_printability_and_live_petg_slice(tmp_path: Path) -> None:
    root = _repo_root()
    failing_stl = root / "projects" / "saturn_v_180_petg" / "archive" / "failed" / "20261216T060140-421dafec-c680a553" / "exports" / "stl" / "f1_engine_cluster.stl"
    corrected_stl = root / "projects" / "saturn_v_180_petg" / "exports" / "stl" / "f1_engine_cluster_print.stl"
    assert failing_stl.is_file(), f"Missing archived failing F-1 STL: {failing_stl}"
    assert corrected_stl.is_file(), f"Missing corrected F-1 STL: {corrected_stl}"

    failing_mesh = trimesh.load(failing_stl, force="mesh", process=False)
    corrected_mesh = trimesh.load(corrected_stl, force="mesh", process=False)

    fail_rep = analyze_printability(failing_mesh, nozzle_mm=0.4, samples=500, part_name="f1_failing", material="PETG", layer_height_mm=0.16)
    fail_cats = {f["category"] for f in fail_rep["findings"]}
    assert "unsupported_horizontal" in fail_cats or "shallow_overhang" in fail_cats or "horizontal_lip" in fail_cats

    corr_rep = analyze_printability(corrected_mesh, nozzle_mm=0.4, samples=500, part_name="f1_corrected", material="PETG", layer_height_mm=0.16)
    assert corr_rep["surface_metrics"]["angle_convention"] == "degrees_from_horizontal_0_flat_90_vertical"
    assert corr_rep["surface_metrics"]["overhang_threshold_deg"] == 43.0  # PETG 0.16/0.4=0.4 -> 43.0

    # Live Bambu Studio PETG strict_support_free slice of the corrected inverted F-1 cluster
    brief = DesignBrief(
        description="Saturn V F-1 engine cluster print",
        material="petg",
        support_policy="strict_support_free",
        manufacturing_objective="balanced",
    )
    cfg = {
        "ams_units": [{"ams_id": "0", "trays": [{"slot": 1, "occupied": True, "material": "PETG", "brand": "Generic PETG"}]}],
        "nozzles": {"left": {"diameter_mm": 0.4, "material": "tungsten_carbide"}, "right": {"diameter_mm": 0.4, "material": "hardened_steel"}},
        "build_plate": {"selected": "Textured PEI Plate"},
    }
    plan = plan_purpose_driven_manufacturing(brief, cfg, printability=corr_rep)
    mfg_cfg = plan["manufacturing_configuration"]
    assert mfg_cfg["support_policy"] == "strict_support_free"
    assert mfg_cfg["supports"] is False
    assert mfg_cfg["advanced_settings"]["overrides"]["enable_wrapping_detection"] == "1"

    proj = tmp_path / "f1_live_proj"
    proj.mkdir(parents=True, exist_ok=True)
    rep = slice_artifact(
        proj,
        artifact_path=corrected_stl,
        manufacturing_config=mfg_cfg,
        support_policy="strict_support_free",
        update_project=False,
        force=True,
    )
    assert rep["verified"] is True
    assert rep["support_policy"] == "strict_support_free"
    assert "Generic PETG" in rep["provenance"]["filament_chain"][-1]
    tp = rep["toolpath_inspection"]
    assert tp["has_gcode"] is True
    assert tp["support_extrusion_segments"] == 0
    assert tp["applied_settings"]["enable_support"] == "0"
    assert tp["applied_settings"]["enable_wrapping_detection"] == "1"


# ---------------------------------------------------------------------------
# Phase O Cases 3-8: Localized Thickness, Lips, Bridges, Floating, Dedicated Supports
# ---------------------------------------------------------------------------

def test_case3_hidden_thin_socket_wall_detected() -> None:
    # Outer cylinder/box 20x20x10 with an interior hole leaving ~0.25 mm wall on one side
    outer = _box_mesh((20.0, 20.0, 10.0))
    # Place a socket cutout near center-right so one wall is ~0.25 mm
    inner = trimesh.creation.cylinder(radius=4.0, height=12.0, sections=32)
    inner.apply_translation([5.75, 0.0, 6.0])  # outer right face at X=10.0, hole right edge at X=9.75 -> 0.25mm wall
    diff = outer.difference(inner)
    rep = analyze_printability(diff, nozzle_mm=0.4, samples=500, part_name="socket_part", material="PETG")
    thin = [f for f in rep["findings"] if f["category"] == "thin_features"]
    assert thin, "Expected localized thin socket wall detection"
    assert thin[0]["extrusion_feasibility"] == "unprintable_below_nozzle"


def test_case4_horizontal_internal_lip_detected() -> None:
    base = _box_mesh((30.0, 30.0, 6.0))
    pillar = _box_mesh((10.0, 30.0, 20.0), center=(-10.0, 0.0, 10.0))
    lip = _box_mesh((20.0, 30.0, 3.0), center=(5.0, 0.0, 18.5))  # cantilevered lip
    combined = trimesh.util.concatenate([base, pillar, lip])
    rep = analyze_printability(combined, nozzle_mm=0.4, samples=400, part_name="lip_part", material="PETG")
    cats = {f["category"] for f in rep["findings"]}
    assert "horizontal_lip" in cats


def test_case5_legitimate_printable_bridge_classified() -> None:
    left_pier = _box_mesh((6.0, 12.0, 16.0), center=(-8.0, 0.0, 8.0))
    right_pier = _box_mesh((6.0, 12.0, 16.0), center=(8.0, 0.0, 8.0))
    top_span = _box_mesh((22.0, 12.0, 4.0), center=(0.0, 0.0, 18.0))  # 10mm gap between piers
    bridge = trimesh.boolean.union([left_pier, right_pier, top_span])
    rep = analyze_printability(bridge, nozzle_mm=0.4, samples=400, part_name="bridge_part", material="PLA")
    cats = {f["category"] for f in rep["findings"]}
    assert "printable_bridge" in cats


def test_case6_truly_floating_geometry_detected() -> None:
    lower = _box_mesh((20.0, 20.0, 5.0), center=(0.0, 0.0, 2.5))
    floating = _box_mesh((10.0, 10.0, 5.0), center=(0.0, 0.0, 20.0))
    mesh = trimesh.util.concatenate([lower, floating])
    rep = analyze_printability(mesh, nozzle_mm=0.4, samples=200, part_name="float_part")
    cats = {f["category"] for f in rep["findings"]}
    assert "floating_region" in cats


def test_case7_support_policy_automatic_vs_strict_support_free(tmp_path: Path) -> None:
    # Overhang T-piece: allowed with automatic, blocked if strict_support_free sees support extrusion
    stem = _box_mesh((8.0, 8.0, 20.0), center=(0.0, 0.0, 10.0))
    cap = _box_mesh((30.0, 30.0, 4.0), center=(0.0, 0.0, 22.0))
    t_mesh = trimesh.boolean.union([stem, cap])
    stl = tmp_path / "t_piece.stl"
    t_mesh.export(stl)

    brief_auto = DesignBrief(description="Sculpture", support_policy="automatic")
    plan_auto = plan_purpose_driven_manufacturing(brief_auto)
    assert plan_auto["manufacturing_configuration"]["supports"] is True

    brief_strict = DesignBrief(description="Sculpture", support_policy="strict_support_free")
    plan_strict = plan_purpose_driven_manufacturing(brief_strict)
    assert plan_strict["manufacturing_configuration"]["supports"] is False

    # Mock executor that tries to emit support extrusion under strict_support_free -> must be rejected
    import zipfile

    def _bad_executor(profiles, art, out_3mf):
        with zipfile.ZipFile(out_3mf, "w") as zf:
            zf.writestr("Metadata/project_settings.config", json.dumps({"enable_support": "1", "layer_height": "0.20", "wall_loops": "3", "sparse_infill_density": "15%"}))
            zf.writestr("Metadata/plate_1.gcode", "; layer num/total_layer_count: 1/1\n; CHANGE_LAYER\n; FEATURE: Support\n" + ("G1 X10 Y10 Z0.2 E0.5\n" * 10))

    with pytest.raises(RuntimeError, match="strict_support_free"):
        slice_artifact(tmp_path, artifact_path=stl, support_policy="strict_support_free", executor=_bad_executor, update_project=False, force=True)


def test_case8_dedicated_support_material_compatibility() -> None:
    cfg = {
        "ams_units": [
            {
                "ams_id": "0",
                "trays": [
                    {"slot": 1, "occupied": True, "material": "PLA", "brand": "Bambu PLA Basic"},
                    {"slot": 2, "occupied": True, "material": "Support For PLA", "brand": "Bambu Support For PLA"},
                ],
            }
        ],
        "nozzles": {"left": {"diameter_mm": 0.4, "material": "tungsten_carbide"}},
    }
    rec_pla = recommend_support_filament("pla", cfg, support_policy="dedicated_support_material")
    assert rec_pla["mode"] == "dedicated_interface"
    assert rec_pla["loaded_match"] is not None
    assert rec_pla["manual_bambu_preparation_required"] is True
    rec_abs = recommend_support_filament("abs", cfg, support_policy="dedicated_support_material")
    assert rec_abs["loaded_match"] is None


# ---------------------------------------------------------------------------
# Phase O Cases 9-13: Orientation, Multipart, Batch, Sequential, H2D Reach
# ---------------------------------------------------------------------------

def test_case9_orientation_planar_faces_and_strength_scoring() -> None:
    # Tall thin bracket standing up vs flat
    bracket = _box_mesh((60.0, 10.0, 80.0))
    rows = compare_orientations(bracket, objective="strength", support_policy="prefer_support_free", include_planar_faces=True)
    assert len(rows) >= 6
    best = next(r for r in rows if r["recommended"])
    assert best["height_mm"] <= 15.0  # lying flat (height 10 mm) beats 80 mm standing


def test_cases10_to_13_build_plate_layout_sequential_and_h2d_reach() -> None:
    # Case 10 & 12: Multipart + mixed size
    parts = [
        {"name": "enclosure_base", "extents_mm": [120.0, 90.0, 35.0], "quantity": 1},
        {"name": "enclosure_lid", "extents_mm": [120.0, 90.0, 10.0], "quantity": 1},
        {"name": "mount_clip", "extents_mm": [20.0, 20.0, 15.0], "quantity": 4},
    ]
    layout = plan_build_plate_layout(parts, clumping_detection=True, allow_sequential=True)
    assert layout["plate_count"] >= 1
    assert not layout["unplaceable"]
    # Dense 6-part plate cannot satisfy 96 mm sequential clearance -> safely keeps 'by layer'
    assert layout["sequential_printing"]["recommended_sequence"] == "by layer"

    # Case 11: Multiple identical brackets well spaced -> sequential compatible when <= 47.4 mm tall
    two_short = [
        {"name": "b1", "center_x_mm": 40.0, "center_y_mm": 40.0, "width_mm": 20.0, "depth_mm": 20.0, "height_mm": 30.0},
        {"name": "b2", "center_x_mm": 200.0, "center_y_mm": 40.0, "width_mm": 20.0, "depth_mm": 20.0, "height_mm": 30.0},
    ]
    seq_ok = evaluate_sequential_printing(two_short)
    assert seq_ok["compatible"] is True
    assert seq_ok["recommended_sequence"] == "by object"

    # Case 13: Near-bed-capacity & clumping exclude area check
    bad_left = check_h2d_nozzle_reach((10.0, 10.0, 340.0, 100.0), nozzle_mode="single_left", clumping_detection=True)
    assert bad_left["fits"] is False
    bad_exclude = check_h2d_nozzle_reach((160.0, 312.0, 220.0, 324.0), nozzle_mode="single_left", clumping_detection=True)
    assert bad_exclude["fits"] is False
    assert any("exclude area" in msg for msg in bad_exclude["issues"])


# ---------------------------------------------------------------------------
# Track 6B Phases B & C: Dimensional Acceptance & Known-Object Scoping
# ---------------------------------------------------------------------------

def test_dimensional_gate_blocks_publication_and_scopes_camaro_keywords(tmp_path: Path) -> None:
    # Non-1967 car must NOT match 1967 Camaro proportions
    assert lookup_known_proportions("2024 Porsche 911 GT3RS") is None
    assert lookup_known_proportions("1967 Chevrolet Camaro SS") is not None

    proj = tmp_path / "camaro_gate"
    staged = proj / "candidates" / "cand_1" / "candidate.stl"
    staged.parent.mkdir(parents=True, exist_ok=True)
    # Wrong aspect ratio cube (180x180x180) for 1967 Camaro
    _box_mesh((180.0, 180.0, 180.0)).export(staged)
    sha = file_sha256(staged)
    dim = assess_dimensional_accuracy([180.0, 180.0, 180.0], description="1967 Camaro SS", dimension_axis="length", requested_size_mm=180.0)
    assert dim["passed"] is False

    (proj / "project.json").write_text(json.dumps({"name": "camaro_gate", "project_type": "generative", "published_revision": "rev0"}), encoding="utf-8")
    cand_rec = {
        "candidate_id": "cand_1",
        "eligible": True,
        "model": "trellis2",
        "quality": "balanced",
        "stl_path": str(staged),
        "stl_sha256": sha,
        "readiness": "GEOMETRY_VALIDATED",
        "design_fidelity_status": "NO_MEANINGFUL_DAMAGE",
        "dimensional_accuracy": dim,
        "visual_review": {"requirements_sha256": "req1"},
    }
    (proj / "candidates" / "cand_1" / "candidate.json").write_text(json.dumps(cand_rec), encoding="utf-8")
    (proj / "reports").mkdir(parents=True, exist_ok=True)
    (proj / "reports" / "candidates.json").write_text(json.dumps({"candidates": [cand_rec]}), encoding="utf-8")

    # Manual visual approval alone MUST NOT override confirmed dimensional failure
    with pytest.raises(PermissionError, match="Dimensional validation failed"):
        publish_candidate(proj, "cand_1", manual_visual_sha=sha, manual_requirements_sha="req1")

    # Explicit user dimension revision + reason allows publication
    pub = publish_candidate(
        proj,
        "cand_1",
        manual_visual_sha=sha,
        manual_requirements_sha="req1",
        approved_dimension_revision=True,
        dimension_revision_reason="Intentional stylized chibi Camaro",
    )
    assert pub["published"] is True


# ---------------------------------------------------------------------------
# Addendum 2: Adaptive Ironing, Clumping Detection & Wall Generator Live Slice Verification
# ---------------------------------------------------------------------------

def test_adaptive_ironing_and_clumping_verified_in_live_3mf_and_gcode(tmp_path: Path) -> None:
    # Precision flat-top block (40x40x12 -> 1600 mm^2 exposed top) triggers 'topmost' or 'top' ironing
    block = _box_mesh((40.0, 40.0, 12.0))
    stl = tmp_path / "flat_block.stl"
    block.export(stl)

    pa = analyze_printability(block, nozzle_mm=0.4, part_name="flat_block", material="PLA")
    assert pa["surface_metrics"]["exposed_horizontal_top_area_mm2"] >= 1500.0

    brief = DesignBrief(description="Precision calibration gauge block", purpose_kind="precision", manufacturing_objective="precision", material="pla")
    plan = plan_purpose_driven_manufacturing(brief, printability=pa)
    adv = plan["advanced_settings"]["overrides"]
    assert adv["ironing_type"] in {"top", "topmost"}
    assert adv["enable_wrapping_detection"] == "1"
    assert adv["interlocking_beam"] == "0"

    proj = tmp_path / "ironing_live_proj"
    proj.mkdir(parents=True, exist_ok=True)
    rep = slice_artifact(proj, artifact_path=stl, manufacturing_config=plan["manufacturing_configuration"], update_project=False, force=True)
    assert rep["verified"] is True
    tp = rep["toolpath_inspection"]
    assert tp["ironing_extrusion_segments"] > 0
    assert tp["applied_settings"]["ironing_type"] in {"top", "topmost"}
    assert tp["applied_settings"]["enable_wrapping_detection"] == "1"


# ---------------------------------------------------------------------------
# Phase H: Home Assistant Credential Alias & Safe Error Handling
# ---------------------------------------------------------------------------

def test_home_assistant_credential_aliases_and_no_token_leak(tmp_path: Path) -> None:
    cred_file = tmp_path / "creds.json"
    secret_tok = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.SECRET_DO_NOT_LEAK"
    cred_file.write_text(json.dumps({"source": "home_assistant", "base_url": "http://127.0.0.1:9", "ha_token": secret_tok}), encoding="utf-8")
    with patch("studio.printer_intelligence.credentials_path", return_value=cred_file):
        res = fetch_printer_telemetry()
    assert res["connection_verified"] is False
    assert secret_tok not in json.dumps(res)
