"""Track 5B tests for H2D printer intelligence and purpose-driven design/manufacturing."""

from __future__ import annotations

import json
import threading
import time
import urllib.request
from pathlib import Path
from unittest.mock import patch

from studio import serve
from studio.intent import DesignBrief, assess_brief_questions
from studio.outcomes import record_print_outcome
from studio.planner import optimize_slicing_configurations, plan_purpose_driven_manufacturing
from studio.printer_intelligence import (
    default_printer_config,
    load_printer_config,
    normalize_h2d_telemetry,
    plan_dual_nozzle_assignment,
    prepare_bambu_project_record,
    recheck_prepared_project,
    recommend_loaded_material,
    save_printer_config,
)


def _sample_telemetry(now_ts: float) -> dict:
    return {
        "timestamp_epoch": now_ts,
        "access_code": "SECRET_SHOULD_NOT_PERSIST",
        "print": {
            "online": True,
            "model": "Bambu Lab H2D",
            "firmware": "01.02.03.00",
            "nozzles": {
                "left": {"diameter_mm": 0.4, "material": "hardened_steel", "flow_variant": "standard"},
                "right": {"diameter_mm": 0.4, "material": "hardened_steel", "flow_variant": "high_flow"},
            },
            "ams": {
                "ams": [
                    {
                        "id": "0",
                        "nozzle_target": "left",
                        "humidity_raw": 22,
                        "temp": 45,
                        "drying_active": True,
                        "tray": [
                            {"id": "0", "tray_type": "PLA", "tray_sub_brands": "Bambu PLA Basic", "tray_color": "000000FF", "remain": 75, "cali_idx": 1, "k": 0.02},
                            {"id": "1", "tray_type": "PETG", "tray_sub_brands": "Bambu PETG HF", "tray_color": "FFFFFFFF", "remain": 40},
                        ],
                    }
                ]
            },
            "vt_tray": {"id": "ext", "tray_type": "TPU", "tray_sub_brands": "Bambu TPU 95A HF", "remain": 60, "nozzle_target": "right"},
        },
    }


def test_telemetry_normalization_and_provenance(tmp_path: Path) -> None:
    now = time.time()
    cfg = normalize_h2d_telemetry(_sample_telemetry(now), now_ts=now)
    assert cfg["connection_status"] == "online"
    assert cfg["stale"] is False
    assert cfg["nozzles"]["left"]["diameter_mm"] == 0.4
    assert cfg["nozzles"]["left"]["provenance"] == "reported"
    assert cfg["build_plate"]["requires_user_selection"] is True
    assert cfg["build_plate"]["provenance"] == "unavailable"
    assert len(cfg["ams_units"]) == 1
    assert cfg["ams_units"][0]["trays"][0]["estimated_remaining_grams"] == 750.0

    # Stale detection
    stale_cfg = normalize_h2d_telemetry(_sample_telemetry(now - 7200), now_ts=now, stale_after_seconds=3600)
    assert stale_cfg["stale"] is True

    # Persistence strips credentials
    cfg_path = tmp_path / "printer_config.json"
    saved = save_printer_config(cfg, path=cfg_path)
    assert "access_code" not in saved
    loaded = load_printer_config(path=cfg_path)
    assert loaded["firmware_version"] == "01.02.03.00"


def test_inventory_material_recommendation_never_substitutes_unsafe() -> None:
    now = time.time()
    cfg = normalize_h2d_telemetry(_sample_telemetry(now), now_ts=now)

    # High-temp outdoor bracket: PLA/PETG in AMS are unsuitable -> should NOT substitute PLA
    hot_brief = DesignBrief(
        description="Under-hood sensor bracket",
        intended_use="car engine bay mount",
        purpose_kind="functional",
        operating_temp_c=95.0,
        outdoor_exposure=True,
        material="asa",
    )
    rec = recommend_loaded_material(hot_brief, cfg, use_loaded_only=True)
    assert rec["status"] == "blocker"
    assert rec["blocker"] == "no_suitable_loaded_material"
    assert rec["recommended_material"] == "asa"
    assert rec["assigned_spool"] is None

    # Flexible TPU request routes to external right-extruder spool, never AMS
    flex_brief = DesignBrief(description="Vibration damper", required_flexibility="flexible")
    flex_rec = recommend_loaded_material(flex_brief, cfg)
    assert flex_rec["status"] == "loaded_match"
    assert flex_rec["recommended_material"] == "tpu_95a"
    assert flex_rec["assigned_spool"]["ams_id"] == "external"


def test_dual_nozzle_assignment_and_envelope() -> None:
    now = time.time()
    cfg = normalize_h2d_telemetry(_sample_telemetry(now), now_ts=now)
    parts = [
        {"name": "frame", "material": "petg", "printable_size_mm": (120, 80, 40)},
        {"name": "bumper", "material": "tpu_95a", "printable_size_mm": (120, 80, 15)},
    ]
    plan = plan_dual_nozzle_assignment(parts, cfg)
    assert plan["bambu_assignment_verified"] is False
    assert plan["assignments"][0]["nozzle"] == "left"
    assert plan["assignments"][1]["nozzle"] == "right"
    assert plan["estimated_tool_changes"] == 1


def test_purpose_driven_plan_evidence_and_slicing_optimization(tmp_path: Path) -> None:
    now = time.time()
    cfg = normalize_h2d_telemetry(_sample_telemetry(now), now_ts=now)
    cfg["calibration_profiles"] = {"petg": {"flow_ratio": 0.96, "k_factor": 0.032}}

    brief = DesignBrief(
        description="Wall-mounted tool bracket",
        intended_use="heavy drill mount",
        purpose_kind="functional",
        expected_loads="5 kg downward",
        impact_resistance="high",
        material="petg",
        time_constraint_hours=1.5,
    )
    questions = assess_brief_questions(brief)
    assert len(questions) == 1  # missing fit-critical dimensions

    hook_called = []

    def sim_hook(b: DesignBrief, p: dict) -> dict:
        hook_called.append(b.description)
        return {"status": "mock_fea_ok", "max_deflection_mm": 0.12}

    plan = plan_purpose_driven_manufacturing(brief, cfg, simulation_hook=sim_hook)
    assert hook_called == ["Wall-mounted tool bracket"]
    assert plan["preserved_calibration_profile"]["flow_ratio"] == 0.96
    assert plan["evidence"]["engineering_estimates"]["load_rating"] == "unverified"
    assert plan["evidence"]["slicer_verified_settings"] is None
    assert plan["evidence"]["physical_test_evidence"]["status"] == "none_performed"

    def fake_slicer(_proj: Path, cand: dict) -> dict:
        mins = 120.0 if cand["name"] == "strength_layer_bond" else 55.0
        return {"estimated_time_minutes": mins, "estimated_filament_grams": 42.0, "verified": True}

    opt = optimize_slicing_configurations(tmp_path, brief, cfg, slice_runner=fake_slicer, engine="track6c")
    assert opt["resolved_objective"] == "strength"
    assert len(opt["alternatives"]) == 3
    assert all(row["config"]["wall_loops"] >= 4 for row in opt["alternatives"])
    assert opt["selected"]["config"]["name"].startswith("strength")
    assert opt["selected"]["config"]["wall_loops"] >= 4
    assert opt["selected"]["slicer_verified"] is True

    blocked = optimize_slicing_configurations(
        tmp_path,
        DesignBrief(description="bracket", purpose_kind="functional", expected_loads="5 kg", time_constraint_hours=0.1, material="petg"),
        cfg,
        slice_runner=lambda _proj, _cand: {"estimated_time_minutes": 55.0, "estimated_filament_grams": 42.0, "verified": True},
    )
    assert blocked["status"] == "constraints_unmet"
    assert blocked["selected"] is None

    prep = prepare_bambu_project_record(
        tmp_path,
        geometry_revision="rev_001",
        printer_config=cfg,
        selected_config=opt["selected"]["config"],
        slicer_version="2.0.0-mock",
        slicing_evidence=opt["selected"]["metrics"],
    )
    assert prep["auto_print_permitted"] is False
    assert (tmp_path / "reports" / "prepared_project.json").is_file()

    # Mutate nozzle -> recheck must catch mismatch
    changed_cfg = json.loads(json.dumps(cfg))
    changed_cfg["nozzles"]["left"]["diameter_mm"] = 0.6
    recheck = recheck_prepared_project(prep, changed_cfg)
    assert recheck["ok"] is False
    assert any("left nozzle changed" in m for m in recheck["mismatches"])

    outcome = record_print_outcome(tmp_path, notes="success", fit_accuracy="good")
    assert outcome["notes"] == "success"
    assert outcome["calibration_overwrite"] is False


def test_webui_printer_api_roundtrip(tmp_path: Path) -> None:
    project = Path("projects/demos/modular_enclosure").resolve()
    (tmp_path / ".cache").mkdir(parents=True, exist_ok=True)
    (tmp_path / ".cache" / "active_project.txt").write_text(str(project), encoding="utf-8")
    with (
        patch.object(serve, "workspace_root", return_value=tmp_path),
        patch("studio.printer_intelligence.workspace_root", return_value=tmp_path),
    ):
        srv = serve.ThreadingHTTPServer(("127.0.0.1", 0), serve._ViewerHandler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/printer", timeout=5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            assert "printer" in data

            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/printer/plan",
                data=json.dumps({"objective": "balanced", "purpose_kind": "functional"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                plan_data = json.loads(resp.read().decode("utf-8"))
            assert plan_data["plan"]["purpose_kind"] == "functional"
            assert len(plan_data["slicing"]["alternatives"]) == 3
        finally:
            srv.shutdown()
            srv.server_close()
