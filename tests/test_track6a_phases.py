"""Regression tests for Track 6A Phases D, E, H, I, J."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image
import trimesh

from studio.candidates import select_best_candidate
from studio.comfy_client import handoff_smoke_prompt
from studio.image_gen import build_view_prompt
from studio.intent import DesignBrief
from studio.multiview import validate_reference_consistency
from studio.planner import build_manufacturing_configuration
from studio.printer_intelligence import default_printer_config, printer_credential_status, save_credentials
from studio.slicer import read_embedded_process_settings
from studio.specs import assess_dimensional_accuracy


def test_camaro_dimensional_accuracy_rejects_distorted_and_accepts_stock() -> None:
    # Track 6 distorted Camaro candidates (length=180mm, width/height severely off)
    for bad_extents in ([139.90, 180.0, 94.09], [109.72, 180.0, 87.83], [174.05, 180.0, 77.10]):
        res = assess_dimensional_accuracy(
            bad_extents,
            description="1967 Chevrolet Camaro",
            dimension_axis="length",
            requested_size_mm=180.0,
        )
        assert res["checked"] is True
        assert res["passed"] is False
        assert res["status"] == "FAIL_PROPORTIONAL_DISTORTION"
        assert res["max_error_pct"] > 50.0

    # Stock 1967 Camaro proportions at 180mm length: 180 x 70.7 x 50.2 mm
    good = assess_dimensional_accuracy(
        [70.7, 180.0, 50.2],
        description="1967 Chevrolet Camaro",
        dimension_axis="length",
        requested_size_mm=180.0,
    )
    assert good["checked"] is True
    assert good["passed"] is True
    assert good["status"] == "PASS"
    assert good["max_error_pct"] < 1.0

    # Candidate selection ranks accurate candidate first and blocks auto-acceptance on distorted ones
    qual = {"qualified": True, "status": "qualified"}
    vr = {"available": True, "review_status": "consistent", "severity": "none", "confirmed_findings": [], "mandatory_requirements_failed": [], "critic_qualification": qual}
    bad_cand = {"candidate_id": "bad", "model": "trellis2", "seed": 1, "eligible": True, "readiness": "VALIDATED_WITH_WARNINGS", "design_fidelity_status": "NO_MEANINGFUL_DAMAGE", "dimensional_accuracy": {"checked": True, "passed": False, "status": "FAIL_PROPORTIONAL_DISTORTION"}, "visual_review": vr, "stats": {"components": 1}, "checks": []}
    good_cand = {**bad_cand, "candidate_id": "good", "dimensional_accuracy": good}
    sel = select_best_candidate([bad_cand, good_cand])
    assert sel["selected"] == "good"
    assert sel["automatic_acceptance"] is True

    sel_bad_only = select_best_candidate([bad_cand])
    assert sel_bad_only["automatic_acceptance"] is False


def test_multiview_reference_consistency_rejects_collage_and_duplicate_views(tmp_path: Path) -> None:
    # 1. Multi-panel 2x2 collage should be rejected
    collage = tmp_path / "front.png"
    arr = np.zeros((128, 128, 3), dtype=np.uint8)
    arr[10:50, 10:50] = 200
    arr[78:118, 10:50] = 200
    arr[10:50, 78:118] = 200
    arr[78:118, 78:118] = 200
    Image.fromarray(arr).save(collage)

    # 2. Duplicate left view identical to a single front panel
    single_front = tmp_path / "single_front.png"
    arr_f = np.zeros((128, 128, 3), dtype=np.uint8)
    arr_f[30:98, 30:98] = 200
    Image.fromarray(arr_f).save(single_front)
    dup_left = tmp_path / "dup_left.png"
    Image.fromarray(arr_f).save(dup_left)

    res_collage = validate_reference_consistency([{"path": str(collage), "view_label": "front"}], category="vehicle")
    assert res_collage["consistent"] is False
    assert any("multiple separated panels" in msg for msg in res_collage["deterministic_issues"])

    res_dup = validate_reference_consistency(
        [{"path": str(single_front), "view_label": "front"}, {"path": str(dup_left), "view_label": "left"}],
        category="vehicle",
    )
    assert res_dup["consistent"] is False
    assert any("near-identical" in msg for msg in res_dup["deterministic_issues"])
    assert any("too narrow" in msg for msg in res_dup["deterministic_issues"])

    prompt = build_view_prompt("1967 Camaro", "left")
    assert "no collage" in prompt.lower()
    assert "single view only" in prompt.lower()


def test_handoff_smoke_prompt_uses_real_birefnet_when_image_provided() -> None:
    graph = handoff_smoke_prompt("01_figurine.png")
    classes = {node["class_type"] for node in graph.values()}
    assert "LoadBackgroundRemovalModel" in classes
    assert "RemoveBackground" in classes
    assert "EmptyImage" not in classes


def test_vase_visual_quality_disables_supports_and_parses_json_project_settings(tmp_path: Path) -> None:
    brief = DesignBrief(description="Twisted ribbed decorative vase", manufacturing_objective="visual_quality", material="pla")
    cfg = build_manufacturing_configuration(
        brief,
        default_printer_config(),
        objective="visual_quality",
        material_rec={"recommended_material": "pla", "status": "ok", "assigned_spool": {"brand": "Bambu"}},
        preserved_calibration=None,
    )
    assert cfg["support_strategy"] == "none"
    assert cfg["supports"] is False

    # Verify read_embedded_process_settings parses JSON inside Metadata/project_settings.config
    zpath = tmp_path / "sliced.3mf"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("Metadata/project_settings.config", json.dumps({"layer_height": "0.12", "wall_loops": "2", "enable_support": "0"}))
    parsed = read_embedded_process_settings(zpath)
    assert parsed["layer_height"] == "0.12"
    assert parsed["wall_loops"] == "2"
    assert parsed["enable_support"] == "0"


def test_printer_credentials_stay_outside_repo_and_redact_secrets(tmp_path: Path) -> None:
    cred_file = tmp_path / "AI-3D-Design" / "printer_credentials.json"
    with patch("studio.printer_intelligence.credentials_path", return_value=cred_file):
        save_credentials({"mqtt": {"host": "192.168.1.50", "serial": "01P00A", "access_code": "secret123"}})
        st = printer_credential_status()
        assert st["exists"] is True
        assert st["mqtt_configured"] is True
        assert "secret123" not in json.dumps(st)


def test_home_assistant_multi_entity_bambulab_sync(tmp_path: Path) -> None:
    import io
    from studio.printer_intelligence import default_printer_config, fetch_printer_telemetry

    fake_states = [
        {"entity_id": "binary_sensor.h2d_test_online", "state": "on", "attributes": {}},
        {"entity_id": "sensor.h2d_test_printer_name", "state": "Test H2D", "attributes": {}},
        {"entity_id": "sensor.h2d_test_serial_number", "state": "0948TEST", "attributes": {}},
        {"entity_id": "sensor.h2d_test_left_nozzle_size", "state": "0.4", "attributes": {}},
        {"entity_id": "sensor.h2d_test_left_nozzle_type", "state": "tungsten_carbide", "attributes": {}},
        {"entity_id": "sensor.h2d_test_right_nozzle_size", "state": "0.4", "attributes": {}},
        {"entity_id": "sensor.h2d_test_right_nozzle_type", "state": "high_flow_hardened_steel", "attributes": {}},
        {"entity_id": "sensor.h2d_test_active_nozzle", "state": "right", "attributes": {}},
        {"entity_id": "sensor.h2d_test_print_bed_type", "state": "textured_plate", "attributes": {}},
        {"entity_id": "sensor.h2d_test_ams_1_tray_1", "state": "Generic PETG", "attributes": {"color": "#2850E0FF", "active": True, "remaining_weight_g": 850.0}},
        {"entity_id": "sensor.h2d_test_ams_1_tray_2", "state": "Empty", "attributes": {"empty": True}},
        {"entity_id": "sensor.h2d_test_externalspool_external_spool", "state": "Bambu TPU for AMS", "attributes": {"color": "#000000FF", "empty": False}},
    ]

    class _Resp(io.BytesIO):
        def __enter__(self):
            return self
        def __exit__(self, *_a):
            return False

    with (
        patch("studio.printer_intelligence.load_credentials", return_value={"home_assistant": {"url": "http://127.0.0.1:8123", "token": "tok"}}),
        patch("urllib.request.urlopen", return_value=_Resp(json.dumps(fake_states).encode("utf-8"))),
    ):
        res = fetch_printer_telemetry({**default_printer_config(), "telemetry_source": "home_assistant"})
    assert res["connection_verified"] is True
    assert res["connection_class"] == "live_home_assistant"
    assert res["nozzles"]["left"]["material"] == "tungsten_carbide"
    assert res["nozzles"]["right"]["flow_variant"] == "high_flow"
    assert res["ams_units"][0]["trays"][0]["brand"] == "Generic PETG"
    assert res["external_spool"]["brand"] == "Bambu TPU for AMS"
