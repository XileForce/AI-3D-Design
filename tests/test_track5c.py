"""Track 5C manufacturing integration and multi-view reference contract."""

from __future__ import annotations

import json
import time
import zipfile
from pathlib import Path

from studio.intent import DesignBrief, DesignRequest, brief_from_request, normalize_manufacturing_objective
from studio.manufacturing import enforce_planned_cad, open_prepared_with_recheck, verify_design_features
from studio.multiview import (
    assess_multiview_capability,
    benchmark_template,
    build_multiview_geometry_prompt,
    dimensional_acceptance,
    informative_view,
    classify_subject,
    register_reference_set,
    select_reconstruction_workflow,
    validate_reference_consistency,
)
from studio.planner import optimize_slicing_configurations, plan_purpose_driven_manufacturing
from studio.printer_intelligence import (
    fetch_printer_telemetry,
    normalize_h2d_telemetry,
    plan_dual_nozzle_assignment,
    prepare_bambu_project_record,
    recommend_loaded_material,
)
from studio.slicer import slice_artifact


def _telemetry(now: float, *, right: bool = True) -> dict:
    nozzles = {"left": {"diameter_mm": 0.4, "material": "hardened_steel", "flow_variant": "standard"}}
    if right:
        nozzles["right"] = {"diameter_mm": 0.4, "material": "hardened_steel", "flow_variant": "high_flow"}
    return {
        "timestamp_epoch": now,
        "print": {
            "online": True,
            "model": "Bambu Lab H2D",
            "firmware": "01.08.00.00",
            "nozzles": nozzles,
            "ams": {
                "ams": [
                    {
                        "id": "0",
                        "nozzle_target": "left",
                        "tray": [
                            {"id": "0", "tray_type": "PLA", "tray_sub_brands": "Bambu PLA Basic", "tray_color": "000000FF", "color_name": "black", "remain": 80},
                            {"id": "1", "tray_type": "PLA", "tray_sub_brands": "Bambu PLA Basic", "tray_color": "FFFFFFFF", "color_name": "white", "remain": 4},
                            {"id": "2", "tray_type": "PETG", "tray_sub_brands": "Bambu PETG HF", "tray_color": "AAAAAAFF", "remain": 50},
                        ],
                    }
                ]
            },
        },
    }


def _write_bracket(project: Path) -> None:
    (project / "src").mkdir(parents=True)
    (project / "src" / "design.py").write_text(
        """
import build123d as bd
from components.library import structural_gusset
from studio.design import Component, Design, Parameters

WARNINGS = []
params = Parameters(gusset_thickness_mm=2.4, length_mm=40, width_mm=28, height_mm=6)

def build(p: Parameters) -> Design:
    plate = bd.Box(p.length_mm, p.width_mm, p.height_mm, align=(bd.Align.MIN, bd.Align.CENTER, bd.Align.MIN))
    gusset = structural_gusset(22, 14, p.gusset_thickness_mm).shape
    return Design(
        name="strong-bracket",
        description="Loaded bracket",
        parts=[Component(name="body", shape=plate + gusset, material="petg", color="#3A7CA5")],
    )
""",
        encoding="utf-8",
    )


def _fake_3mf(path: Path, config: dict) -> None:
    gcode = "; layer num/total_layer_count: 1/12\n" + ("G1 X1 Y1 E0.02\n" * 20)
    settings = {
        "layer_height": f"{float(config['layer_height_mm']):.2f}",
        "wall_loops": str(int(config["wall_loops"])),
        "sparse_infill_density": f"{int(config['infill_density_pct'])}%",
    }
    info = (
        '<?xml version="1.0"?><config><plate><metadata key="prediction" value="900"/>'
        '<metadata key="weight" value="18.0"/><metadata key="outside" value="false"/></plate></config>'
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("Metadata/plate_1.gcode", gcode)
        archive.writestr("Metadata/slice_info.config", info)
        archive.writestr("Metadata/process_overrides.json", json.dumps(settings))


def test_unknown_objective_is_rejected() -> None:
    try:
        normalize_manufacturing_objective("ludicrous")
    except ValueError as exc:
        assert "automatic" in str(exc)
    else:
        raise AssertionError("Unknown objectives must not become balanced.")


def test_strong_bracket_reinforcement_and_applied_slice(tmp_path: Path) -> None:
    project = tmp_path / "strong-bracket"
    _write_bracket(project)
    brief = DesignBrief(
        description="Wall bracket",
        intended_use="shelf bracket",
        purpose_kind="functional",
        expected_loads="4 kg downward",
        load_direction="down",
        known_dimensions_mm={"length": 40, "width": 28},
        material="petg",
        manufacturing_objective="strength",
    )
    result = enforce_planned_cad(project, brief, quality="draft")
    assert result is not None
    assert result["status"] == "completed"
    assert result["load_rating"] == "none"
    assert result["geometry_verification"]["ok"] is True
    assert "structural_gusset" in result["geometry_verification"]["present"]
    assert result["parameter_overrides"]["gusset_thickness_mm"] == 3.2
    assert (project / "src" / "design.py").read_text(encoding="utf-8").count("structural_gusset") >= 1
    plan = result["manufacturing_plan"]
    assert plan["evidence"]["engineering_estimates"]["load_rating"] == "unverified"
    config = plan["manufacturing_configuration"]
    assert config["wall_loops"] >= 4
    assert config["infill_pattern"] == "gyroid"
    stl = next((project / "exports" / "stl").glob("*.stl"))
    captured = {}
    bbl = tmp_path / "BBL"
    for folder in ("machine", "process", "filament"):
        (bbl / folder).mkdir(parents=True)
    (bbl / "machine" / "Bambu Lab H2D 0.4 nozzle.json").write_text(json.dumps({"printer_model": "H2D", "nozzle_diameter": ["0.4"]}), encoding="utf-8")
    (bbl / "process" / "0.20mm Standard @BBL H2D.json").write_text(json.dumps({"layer_height": "0.20"}), encoding="utf-8")
    (bbl / "filament" / "Bambu PETG HF @BBL H2D.json").write_text(json.dumps({"filament_type": "PETG", "filament_flow_ratio": "0.95"}), encoding="utf-8")
    # Bare "petg" resolves to the Generic PETG family default, never to Bambu PETG HF.
    (bbl / "filament" / "Generic PETG @BBL H2D.json").write_text(json.dumps({"filament_type": "PETG", "filament_flow_ratio": "0.98"}), encoding="utf-8")

    def _executor(profiles, artifact, out_3mf):
        captured["walls"] = profiles["process"].get("wall_loops")
        _fake_3mf(out_3mf, config)

    report = slice_artifact(
        project,
        artifact_path=stl,
        manufacturing_config=config,
        executor=_executor,
        update_project=False,
        system_dir=bbl,
    )
    assert report["verified"] is True
    assert report["live_slicer"] is False
    assert report["applied_settings"]["ok"] is True
    assert report["variable_layer_height_applied"] is False
    assert captured["walls"] == str(config["wall_loops"])


def test_decorative_plan_keeps_detail_and_does_not_claim_variable_layers() -> None:
    brief = DesignBrief(description="display sculpture", purpose_kind="decorative", manufacturing_objective="visual_quality", surface_appearance="high_detail")
    plan = plan_purpose_driven_manufacturing(brief, {"nozzles": {"left": {"diameter_mm": 0.4, "material": "hardened_steel", "provenance": "manually_configured"}}, "build_plate": {"selected": "Textured PEI"}, "calibration_profiles": {}, "stale": False})
    config = plan["manufacturing_configuration"]
    assert config["layer_height_mm"] == 0.12
    assert config["infill_density_pct"] <= 10
    assert config["variable_layer_height_proposed"] is True
    assert config["variable_layer_height_applied"] is False
    assert config["hardware_change_required"] is True


def test_precision_preserves_calibration_without_applying_it() -> None:
    brief = DesignBrief(
        description="electronics enclosure",
        purpose_kind="precision",
        dimensional_accuracy="precision",
        known_dimensions_mm={"width": 80, "depth": 50},
        material="petg",
        manufacturing_objective="precision",
    )
    cfg = {
        "nozzles": {"left": {"diameter_mm": 0.4, "material": "hardened_steel"}},
        "build_plate": {"selected": "Smooth PEI"},
        "calibration_profiles": {"petg": {"flow_ratio": 0.98, "k_factor": 0.02}},
        "stale": False,
    }
    plan = plan_purpose_driven_manufacturing(brief, cfg)
    config = plan["manufacturing_configuration"]
    assert config["mating_clearance_mm"] == 0.20
    assert config["calibration_profile"]["flow_ratio"] == 0.98
    assert config["calibration_applied_as_override"] is False
    assert any(row["key"] == "nozzle_temperature" and row["status"] == "unsupported" for row in config["process_settings"])
    assert verify_design_features(Path("."), plan)["load_rating"] == "none"


def test_inventory_color_quantity_stale_and_missing(tmp_path: Path) -> None:
    now = time.time()
    fresh = normalize_h2d_telemetry(_telemetry(now), now_ts=now)
    assert fresh["connection_verified"] is False
    assert fresh["connection_class"] == "submitted"
    black = DesignBrief(description="clip", material="pla", color_preferences=["black"])
    match = recommend_loaded_material(black, fresh, estimated_grams=30)
    assert match["status"] == "loaded_match"
    assert "black" in str(match["assigned_spool"]).lower() or match["assigned_spool"]["color_hex"].startswith("000000")
    short = recommend_loaded_material(black, fresh, estimated_grams=900)
    assert short["status"] == "blocker"
    assert any("below" in row["reason"] for row in short["rejected_loaded"])
    stale = normalize_h2d_telemetry(_telemetry(now - 7200), now_ts=now)
    stale_rec = recommend_loaded_material(black, stale, estimated_grams=30)
    assert stale_rec["blocker"] == "inventory_stale"
    missing = recommend_loaded_material(DesignBrief(description="bracket", material="asa", material_preferences=["asa"]), fresh, use_loaded_only=True)
    assert missing["status"] == "blocker"
    assert missing["assigned_spool"] is None
    partial = normalize_h2d_telemetry(_telemetry(now, right=False), manual_config=fresh, now_ts=now)
    assert partial["nozzles"]["right"]["diameter_mm"] == 0.4
    unrouted = {
        "timestamp_epoch": now,
        "print": {"online": True, "nozzles": {"left": {"diameter_mm": 0.4, "material": "hardened_steel"}}, "ams": {"ams": [{"id": "1", "tray": [{"id": "0", "tray_type": "PLA", "remain": 90}]}]}},
    }
    unknown = normalize_h2d_telemetry(unrouted, now_ts=now)
    assignment = plan_dual_nozzle_assignment([{"name": "clip", "material": "pla", "printable_size_mm": (20, 20, 10)}], unknown)
    assert assignment["assignments"][0]["nozzle"] is None
    assert assignment["assignments"][0]["routing_known"] is False
    fixture = tmp_path / "fixture.json"
    fixture.write_text(json.dumps(_telemetry(now)), encoding="utf-8")
    fetched = fetch_printer_telemetry({"telemetry_source": "fixture", "fixture_path": str(fixture), "nozzles": {}, "build_plate": {}})
    assert fetched["connection_class"] == "fixture"
    assert fetched["connection_verified"] is False


def test_unmet_constraints_are_not_published(tmp_path: Path) -> None:
    brief = DesignBrief(description="bracket", purpose_kind="functional", expected_loads="2 kg", time_constraint_hours=0.2, material_limit_grams=10, material="petg")
    opt = optimize_slicing_configurations(
        tmp_path,
        brief,
        slice_runner=lambda _project, _cand: {"verified": True, "estimated_time_minutes": 40, "estimated_filament_grams": 25},
    )
    assert opt["status"] == "constraints_unmet"
    assert opt["selected"] is None
    assert not (tmp_path / "reports" / "prepared_project.json").exists()
    unavailable = optimize_slicing_configurations(tmp_path, brief, engine="track6c")
    assert unavailable["status"] == "verification_unavailable"
    assert unavailable["selected"] is None
    assert all(row["metrics"].get("source") != "analytical_estimate" for row in unavailable["alternatives"])


def test_opening_prepared_project_warns_when_nozzle_changes(tmp_path: Path) -> None:
    now = time.time()
    cfg = normalize_h2d_telemetry(_telemetry(now), now_ts=now)
    config = {"material": "pla", "nozzle_mm": 0.4, "supported_process_overrides": []}
    record = prepare_bambu_project_record(tmp_path, geometry_revision="rev1", printer_config=cfg, selected_config=config, slicing_evidence={"verified": True, "artifact_sha256": "abc"})
    assert (tmp_path / "reports" / "prepared_history" / "rev1.json").is_file()
    changed = json.loads(json.dumps(cfg))
    changed["nozzles"]["left"]["diameter_mm"] = 0.6
    from studio.printer_intelligence import save_printer_config
    from unittest.mock import patch

    opened = {"called": False}

    def _open(_project):
        opened["called"] = True
        return _project / "exports" / "3mf" / "old.3mf"

    with patch("studio.manufacturing.load_printer_config", return_value=changed):
        result = open_prepared_with_recheck(tmp_path, _open)
    assert result["opened"] is False
    assert result["status"] == "hardware_mismatch"
    assert opened["called"] is False
    assert record["auto_print_permitted"] is False
    assert (tmp_path / "reports" / "prepared_project.json").is_file()


def test_brief_roundtrip_keeps_intended_use_fields() -> None:
    request = DesignRequest(
        project_name="bracket",
        description="bracket",
        manufacturing_objective="fastest_acceptable",
        expected_loads="1 kg",
        load_direction="down",
        color_preferences=["black"],
        use_loaded_only=True,
        hardware_changes_acceptable=False,
        manufacturing_objectives="under 4 hours and less than 80 grams",
        known_dimensions_mm={"length": 80},
    )
    brief = brief_from_request(request)
    assert brief.manufacturing_objective == "fastest_acceptable"
    assert normalize_manufacturing_objective(brief.manufacturing_objective) == "fastest"
    assert brief.expected_loads == "1 kg"
    assert brief.color_preferences == ["black"]
    assert brief.use_loaded_only is True
    assert brief.time_constraint_hours == 4
    assert brief.material_limit_grams == 80
    assert brief.known_dimensions_mm["length"] == 80


def test_multiview_contract_and_native_workflow(tmp_path: Path) -> None:
    assert classify_subject("1967 Camaro") == "vehicle"
    assert informative_view("vehicle") == "three_quarter"
    images = []
    for label, color in (("front", (20, 20, 20)), ("left", (20, 20, 20))):
        path = tmp_path / f"{label}.png"
        from PIL import Image

        Image.new("RGB", (64, 64), color).save(path)
        images.append({"path": str(path), "view_label": label, "origin": "supplied_photograph"})
    recorded = register_reference_set(tmp_path, images)
    assert len(recorded["images"]) == 2
    assert recorded["images"][0]["factual_geometry"] == "supplied"
    assert recorded["discarded"] == []
    capability = assess_multiview_capability(None, None)
    assert capability["ready"] is False
    assert capability["live_generation_verified"] is False
    fallback = select_reconstruction_workflow("exceptional", "1967 Camaro", ["front", "left", "back", "right"], capability)
    assert fallback["multiview_reconstruction"] is False
    assert "not multi-view geometry reconstruction" in fallback["reason"]
    ready = assess_multiview_capability({ "Pixal3DMultiViewConditioning": {} }, ["pixal3d_multiview_int8_convrot.safetensors"])
    chosen = select_reconstruction_workflow("exceptional", "1967 Camaro", ["front", "left"], ready)
    assert chosen["workflow"] == "native_pixal3d_multiview"
    assert chosen["multiview_reconstruction"] is True
    prompt = build_multiview_geometry_prompt(view_images={"front": "front.png", "left": "left.png"}, seed=1, quality="balanced", generation_id="mv1")
    assert prompt["8"]["class_type"] == "Pixal3DMultiViewConditioning"
    assert prompt["3"]["inputs"]["unet_name"] == "pixal3d_multiview_int8_convrot.safetensors"
    assert prompt["8"]["inputs"]["front"][0] != prompt["8"]["inputs"]["left"][0]
    assert "back" not in prompt["8"]["inputs"]
    try:
        build_multiview_geometry_prompt(view_images={"three_quarter": "tq.png"}, seed=1, quality="draft", generation_id="bad")
    except ValueError as exc:
        assert "cardinal" in str(exc).lower() or "Three-quarter" in str(exc) or "three-quarter" in str(exc).lower()
    else:
        raise AssertionError("A three-quarter image must not enter a cardinal slot.")
    quick = select_reconstruction_workflow("quick", "1967 Camaro", [], capability)
    assert quick["workflow"] == "single_view"
    wide = tmp_path / "wide.png"
    from PIL import Image

    Image.new("RGB", (64, 64), (250, 250, 250)).save(wide)
    Image.new("RGB", (64, 64), (5, 5, 5)).save(tmp_path / "filled.png")
    consistency = validate_reference_consistency(
        [
            {"path": str(tmp_path / "front.png"), "view_label": "front"},
            {"path": str(tmp_path / "filled.png"), "view_label": "left"},
        ]
    )
    assert consistency["hidden_surfaces_verified"] is False
    scale = dimensional_acceptance({"length": 4690, "width": 1800, "height": 1400, "wheelbase": 2740}, {"length": 195.4})
    assert scale["accurate"] is False
    assert scale["length_only_scale"] is True
    assert dimensional_acceptance(None, {"length": 100})["status"] == "not_available"
    bench = benchmark_template()
    assert bench["live_generation_verified"] is False
    assert bench["cases"]["camaro_1967"]["known_dimensions_mm"] is None
    assert bench["cases"]["camaro_1967"]["conditions"]["native_multiview"]["status"] == "not_executed"
