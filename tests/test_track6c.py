"""Regression checks for the common manufacturing entry points."""
import json
from pathlib import Path
import zipfile

import pytest
import trimesh

from studio.intent import DesignBrief, DesignRequest, brief_from_request
from studio.manufacturing import prepare_design_manufacturing
from studio.planner import select_advanced_slicer_settings
from studio.printer_intelligence import prepare_bambu_project_record, recheck_prepared_project
from studio.slicer import inspect_gcode_toolpaths, slice_artifact


@pytest.mark.parametrize("text,explicit,expected", [
    ("prefer support-free", None, "prefer_support_free"),
    ("prefer support free", None, "prefer_support_free"),
    ("no supports", None, "strict_support_free"),
    ("no supports", "automatic", "automatic"),
    ("prefer support-free", "dedicated_support_material", "dedicated_support_material"),
])
def test_policy(text, explicit, expected):
    request = DesignRequest(project_name="stand", description=text, support_policy=explicit)
    assert brief_from_request(request).support_policy == expected


def test_absolute_relative_reset_tools_and_plate_boundaries(tmp_path):
    path = tmp_path/"paths.3mf"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("Metadata/plate_1.gcode", """M82
; CHANGE_LAYER
; layer num/total_layer_count: 1/2
G1 Z0.2
; FEATURE: Support
G1 E1
G1 X10 E0.7
G1 X12 E0.7 ; E12
G1 X20 E1.4
G92 E0
; FEATURE: Support interface
G1 Y3 E0.1
T1
; FEATURE: Brim
G1 Y8 E0.05
M83
; FEATURE: Ironing
G1 E-0.2
G1 X40
; FEATURE: Outer wall
G1 X20 E0.4
; CHANGE_LAYER
G1 Z0.4
; FEATURE: Bridge
G1 X40 E0.5
; FEATURE: Ironing
G1 X20 E0.5
; FEATURE: Prime tower
G1 X15 E0.5
""")
        z.writestr("Metadata/plate_2.gcode", """M83
G1 X10 Y10 Z0.2
; TYPE:Outer wall
G1 X20 E0.3
G1 Z0.4
G0 X50
G1 X65 E0.4
""")
    report = inspect_gcode_toolpaths(path)
    assert report["total_extrusion_moves"] == 9
    assert report["layer_count"] == 4
    assert report["support_extrusion_segments"] == 2
    assert report["support_interface_segments"] == report["brim_extrusion_segments"] == 1
    assert report["bridge_extrusion_segments"] == report["ironing_extrusion_segments"] == 1
    assert report["purge_or_skirt_segments"] == 1
    assert not report["plates"]["Metadata/plate_1.gcode"]["unsupported_islands"]
    assert report["plates"]["Metadata/plate_2.gcode"]["unsupported_islands"][0]["layer"] == 2


def test_automatic_analysis_and_calibration(tmp_path):
    path = tmp_path/"display.stl"
    trimesh.creation.box(extents=(40,40,6)).export(path)
    brief = DesignBrief(description="decorative display base")
    plan = prepare_design_manufacturing(brief, tmp_path, {}, artifact_path=path)
    config = plan["manufacturing_configuration"]
    assert plan["geometry_analysis"]["surface_metrics"]["topmost_horizontal_area_mm2"] == 1600
    assert config["advanced_settings"]["overrides"]["ironing_type"] == "topmost"
    assert "elefant_foot_compensation" not in config["advanced_settings"]["overrides"]
    brief.fit_critical_measurements = {"width":40}
    other = prepare_design_manufacturing(brief, tmp_path, {}, artifact_path=path)
    assert other["advanced_settings"]["overrides"]["ironing_type"] == "no ironing"
    assert other["manufacturing_configuration"]["brief"] != config["brief"]
    assert select_advanced_slicer_settings(brief, objective="balanced", material="pla",
                                           multi_material=True)["overrides"]["interlocking_beam"] == "0"


def test_strict_rejects_island_before_slicing(tmp_path):
    part = trimesh.creation.box(extents=(22,22,2))
    floating = trimesh.creation.box(extents=(5,5,2)).apply_translation([0,0,7])
    source = tmp_path/"floating.stl"
    trimesh.util.concatenate([part, floating]).export(source)
    with pytest.raises(RuntimeError, match="floating_region"):
        slice_artifact(tmp_path, artifact_path=source, update_project=False, support_policy="strict_support_free")
    assert not (tmp_path/"exports").exists()


def test_prepared_inventory_variant_change(tmp_path):
    cfg = {"ams_units":[{"trays":[{"occupied":True, "material":"PETG", "brand":"Generic PETG"}]}],
           "nozzles":{"right":{"diameter_mm":.4, "flow_variant":"standard"}}}
    prepare_bambu_project_record(tmp_path, geometry_revision="r1", printer_config=cfg, selected_config={"material":"petg"})
    record = json.loads((tmp_path/"reports/prepared_project.json").read_text(encoding="utf8"))
    assert recheck_prepared_project(record,cfg)["ok"]
    cfg["ams_units"][0]["trays"][0]["brand"] = "Bambu PETG HF"
    assert not recheck_prepared_project(record,cfg)["ok"]
    cfg["ams_units"][0]["trays"][0]["brand"] = "Generic PETG"
    cfg["nozzles"]["right"]["flow_variant"] = "high_flow"
    assert not recheck_prepared_project(record,cfg)["ok"]



def test_quality_refinement_is_distinct_from_manufacturing_only_changes():
    from studio.manufacturing import geometry_change_required

    brief = DesignBrief(description="Detailed dragon", quality_mode="standard")
    saved = brief.as_dict()
    brief.material = "petg"
    brief.support_policy = "prefer_support_free"
    assert not geometry_change_required(brief, saved)
    brief.quality_mode = "exceptional"
    assert geometry_change_required(brief, saved)


def test_cad_wall_failure_is_staged_and_resliced(tmp_path):
    from studio.bambu import studio_executable
    from studio.orchestrator import execute_design_request

    if not studio_executable():
        pytest.skip("Requires installed Bambu Studio and H2D presets")
    project = tmp_path / "tray"
    source = project / "src" / "design.py"
    source.parent.mkdir(parents=True)
    source.write_text("""import build123d as bd
from studio.design import Component, Design, Parameters
params = Parameters(wall_thickness_mm=.27)
def build(p):
    w=p.wall_thickness_mm
    shape=bd.Box(40,30,10,align=(bd.Align.CENTER,bd.Align.CENTER,bd.Align.MIN))-bd.Pos(0,0,6.5)*bd.Box(40-2*w,30-2*w,10)
    return Design(name="tray",description="Small decorative tray",
                  parts=[Component(name="tray",shape=shape,material="petg",expected_size_mm=(40,30,10))],
                  parameters=p.as_dict(),recommended_material="petg")
""", encoding="utf8")
    original = source.read_bytes()
    request = DesignRequest(project_name=str(project), description="Small decorative tray",
                            material="petg", support_policy="strict_support_free")
    result = execute_design_request(request)
    correction = result["correction"]
    assert correction["overrides"]["wall_thickness_mm"] >= .8
    assert Path(correction["previous_failure"]).is_dir()
    assert correction["trial_slice_sha256"] and result["slice"]["verified"]
    assert source.read_bytes() == original
    request.support_policy = "automatic"
    changed = execute_design_request(request)
    assert not changed["geometry_regenerated"]
    assert result["slice"]["artifact_sha256"] == changed["slice"]["artifact_sha256"]
    assert result["slice"]["settings_fingerprint"] != changed["slice"]["settings_fingerprint"]
