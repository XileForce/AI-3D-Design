"""Track 7D.2 regression, evidence-integrity, quality-contract, and end-to-end fault injection tests."""

from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest
import trimesh

from studio.intent import DesignBrief
from studio.optimizer.compiler import compile_configuration
from studio.optimizer.evidence_collector import (
    assemble_qualification_evidence,
    collect_project_evidence,
    inspect_published_artifact,
    resolve_authorized_filament_calibration,
)
from studio.optimizer.flags import AHM_VERSION, PRODUCTION_ENGINE, normalize_engine
from studio.optimizer.geometry import analyze_mesh
from studio.optimizer.history import (
    append_history_record,
    retrieve_historical_guidance,
    sanitize_history_record,
)
from studio.optimizer.objectives import select_policy
from studio.optimizer.qualification import evaluate_qualification
from studio.optimizer.quality_contract import (
    QUALITY_REQUIREMENT_VIOLATION,
    QUALITY_REQUIREMENTS_PRESERVED,
    QUALITY_TRADEOFF,
    derive_quality_contract,
    evaluate_candidate_quality,
    resolve_ironing_intent,
)
from studio.optimizer.router import run_adaptive_hybrid
from studio.optimizer.search import _interactions, run_apms
from studio.optimizer.space import propose_candidates
from studio.revisions import publish_slice_transaction


def _base_cfg(**overrides: Any) -> dict[str, Any]:
    cfg: dict[str, Any] = {
        "name": "baseline",
        "family": "baseline",
        "material": "pla",
        "filament_variant": "Bambu PLA Basic",
        "nozzle_mm": 0.4,
        "printer_profile": "Bambu Lab H2D",
        "layer_height_mm": 0.20,
        "wall_loops": 2,
        "top_shell_layers": 4,
        "bottom_shell_layers": 3,
        "infill_density_pct": 15,
        "infill_pattern": "gyroid",
        "seam_position": "aligned",
        "brim_type": "no_brim",
        "supports": False,
        "support_strategy": "none",
        "support_policy": "automatic",
        "objective": "balanced",
        "calibration_fingerprint": "cal_pla_default",
        "advanced_settings": {"overrides": {}},
    }
    cfg.update(overrides)
    return compile_configuration(cfg, {"family": cfg.get("family", "baseline"), "name": cfg.get("name", "baseline")})


def _make_valid_3mf(
    path: Path,
    *,
    settings: dict[str, Any] | None = None,
    gcode: str | None = None,
) -> str:
    """Create a real readable 3MF archive with embedded project_settings.config and G-code."""
    path.parent.mkdir(parents=True, exist_ok=True)
    cfg = {
        "printer_model": "Bambu Lab H2D",
        "nozzle_diameter": ["0.4"],
        "layer_height": "0.2",
        "wall_loops": "2",
        "top_shell_layers": "4",
        "bottom_shell_layers": "3",
        "sparse_infill_density": "15%",
        "sparse_infill_pattern": "gyroid",
        "wall_generator": "classic",
        "enable_support": "0",
        "ironing_type": "no ironing",
        "brim_type": "no_brim",
        "filament_flow_ratio": ["0.98"],
        "nozzle_temperature": ["220"],
        "filament_max_volumetric_speed": ["25"],
    }
    if settings:
        cfg.update(settings)
    if gcode is None:
        gcode = (
            "; HEADER_BLOCK_START\n"
            "; BambuStudio 02.09.02.65\n"
            "; CHANGE_LAYER\n"
            "; Z_HEIGHT: 0.2\n"
            "; TYPE:Outer wall\n"
            "G1 X10 Y10 E1.0\n"
            "; TYPE:Sparse infill\n"
            "G1 X20 Y20 E2.0\n"
        )
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("Metadata/project_settings.config", json.dumps(cfg, indent=2))
        zf.writestr("Metadata/plate_1.gcode", gcode)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _create_isolated_published_project(
    root: Path,
    *,
    settings: dict[str, Any] | None = None,
    gcode: str | None = None,
    support_policy: str = "strict_support_free",
    ironing_type: str = "no ironing",
    material: str = "pla",
    quality_contract: dict[str, Any] | None = None,
) -> Path:
    """Create a complete isolated project with real atomic publication transaction."""
    project = root / "proj"
    (project / "exports" / "3mf").mkdir(parents=True, exist_ok=True)
    (project / "exports" / "stl").mkdir(parents=True, exist_ok=True)
    (project / "reports").mkdir(parents=True, exist_ok=True)

    stl_path = project / "exports" / "stl" / "part.stl"
    trimesh.creation.box(extents=(40.0, 30.0, 10.0)).export(stl_path)
    geom_sha = hashlib.sha256(stl_path.read_bytes()).hexdigest()

    eff_settings = dict(settings or {})
    eff_settings.setdefault("ironing_type", ironing_type)
    eff_settings.setdefault("enable_support", "0")
    src_3mf = root / "staging" / "candidate.3mf"
    src_sha = _make_valid_3mf(src_3mf, settings=eff_settings, gcode=gcode)

    cfg = _base_cfg(
        material=material,
        support_policy=support_policy,
        supports=False,
        advanced_settings={"overrides": {"ironing_type": ironing_type} if ironing_type != "no ironing" else {}},
    )
    if quality_contract is None:
        brief = DesignBrief(
            description="flat bracket" if ironing_type == "no ironing" else "decorative relief panel with ironing",
            material=material,
            support_policy=support_policy,
        )
        quality_contract = derive_quality_contract(brief, cfg, analyze_mesh(trimesh.creation.box(extents=(40, 30, 10))))

    (project / "project.json").write_text(
        json.dumps(
            {
                "name": "proj",
                "published_revision": "rev-001",
                "geometry_sha256": geom_sha,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    report_body = {
        "verified": True,
        "live_slicer": True,
        "slicer_version": "02.09.02.65",
        "geometry_revision": "rev-001",
        "geometry_sha256": geom_sha,
        "configuration": cfg,
        "quality_contract": quality_contract,
        "stats": {"prediction_seconds": 1200.0, "filament_grams": 14.5},
        "toolpath_inspection": {
            "support_extrusion_segments": 0,
            "ironing_extrusion_segments": 12 if ironing_type != "no ironing" else 0,
            "model_extrusion_segments": 2,
        },
        "applied_settings": {"ok": True},
        "provenance": {
            "execution_environment": "real_bambu_studio",
            "slicer_executable": "C:\\Program Files\\Bambu Studio\\bambu-studio.exe",
            "exit_code": 0,
            "process_launches": 1,
            "recorded_launches": 1,
            "mock": False,
        },
    }
    rep_sha = hashlib.sha256(json.dumps(report_body, indent=2).encode("utf-8")).hexdigest()
    publish_slice_transaction(
        project,
        sliced_3mf_src=src_3mf,
        sliced_3mf_rel="exports/3mf/proj_sliced.3mf",
        report_body=report_body,
        report_rel="reports/slice_report.json",
        manifest_updates={
            "slice_verified": True,
            "slice_report": "reports/slice_report.json",
            "slice_report_checksum": rep_sha,
            "slice_artifact": "exports/3mf/proj_sliced.3mf",
            "slice_artifact_checksum": src_sha,
            "slice_settings_fingerprint": cfg["configuration_fingerprint"],
            "slice_source_checksum": geom_sha,
            "slice_revision": "rev-001",
            "slicer_version": "02.09.02.65",
        },
    )
    return project


def _run_end_to_end_gates(
    project: Path,
    *,
    cache_checks: list[dict[str, Any]] | None = None,
    historical_influences: list[dict[str, Any]] | None = None,
    dispatch_probe: dict[str, Any] | None = None,
    require_real_slicer: bool = True,
) -> dict[str, Any]:
    obs = collect_project_evidence(project)
    ev = assemble_qualification_evidence(
        [obs],
        cache_experiments=cache_checks if cache_checks is not None else [{"compatible": True, "reused": True}],
        historical_influences=historical_influences,
        dispatch_probe=dispatch_probe if dispatch_probe is not None else {"blocked": True, "printer_contact": False},
        replay_checks=[{"consistent": True}],
        publication_transactions=[{"atomic": True, "rolled_back_on_failure": True}],
        independent_audit_checks=[{"comparison_status": "AGREE", "population_fingerprint": "unit"}],
        population_membership=[{"class": "TEST_FIXTURE", "contaminated": False, "complete": True}],
    )
    return evaluate_qualification(ev)


# ---------------------------------------------------------------------------
# Phase 2 & 3: Clean-system positive control + 20 end-to-end fault injections
# ---------------------------------------------------------------------------


@pytest.fixture
def installed_calibration(tmp_path, monkeypatch):
    from studio.slicer import MATERIAL_FILAMENT_MAP

    monkeypatch.setenv("APPDATA", str(tmp_path))
    presets = tmp_path / "BambuStudio" / "system" / "BBL" / "filament"
    presets.mkdir(parents=True)
    (presets / MATERIAL_FILAMENT_MAP["pla"]).write_text(json.dumps({
        "filament_flow_ratio": ["0.98"],
        "nozzle_temperature": ["220"],
        "filament_max_volumetric_speed": ["25"],
    }), encoding="utf-8")


def test_positive_control_clean_published_project_passes_all_mandatory_gates(tmp_path: Path, installed_calibration):
    from studio.optimizer.qualification import MANDATORY_GATES

    project = _create_isolated_published_project(tmp_path)
    gates = _run_end_to_end_gates(project)
    assert gates["mandatory_pass"] is True, [
        (g["gate_id"], g["status"], g["diagnostic_details"]) for g in gates["gates"] if g["status"] != "PASS"
    ]
    assert sorted(g["gate_id"] for g in gates["gates"]) == sorted(MANDATORY_GATES)


def test_all_20_end_to_end_fault_injections_detected_upstream_of_collector(tmp_path: Path, installed_calibration):
    """Phase 3.1 & 3.2: Inject all 20 required defects upstream of the evidence collector."""
    matrix: list[dict[str, Any]] = []

    def record(fault: str, expected_gate: str, gates_res: dict[str, Any]) -> None:
        by_id = {g["gate_id"]: g for g in gates_res["gates"]}
        g = by_id[expected_gate]
        detected = g["status"] in {"FAIL", "UNKNOWN"} and not gates_res["mandatory_pass"]
        matrix.append({
            "fault": fault,
            "expected_gate": expected_gate,
            "observed_status": g["status"],
            "detected": detected,
        })
        assert detected, f"Fault '{fault}' was NOT detected on gate '{expected_gate}': {g}"

    # 1. Delete a published artifact
    p1 = _create_isolated_published_project(tmp_path / "f1")
    (p1 / "exports" / "3mf" / "proj_sliced.3mf").unlink()
    record("1_delete_published_artifact", "artifact_configuration_integrity", _run_end_to_end_gates(p1))

    # 2. Modify the published artifact after selection
    p2 = _create_isolated_published_project(tmp_path / "f2")
    with (p2 / "exports" / "3mf" / "proj_sliced.3mf").open("ab") as fh:
        fh.write(b"TAMPERED_BYTES")
    record("2_modify_published_artifact", "artifact_configuration_integrity", _run_end_to_end_gates(p2))

    # 3. Change an embedded process setting
    p3 = _create_isolated_published_project(tmp_path / "f3")
    _make_valid_3mf(p3 / "exports" / "3mf" / "proj_sliced.3mf", settings={"layer_height": "0.28"})
    new_sha = hashlib.sha256((p3 / "exports" / "3mf" / "proj_sliced.3mf").read_bytes()).hexdigest()
    m3 = json.loads((p3 / "project.json").read_text(encoding="utf-8"))
    m3["slice_artifact_checksum"] = new_sha
    (p3 / "project.json").write_text(json.dumps(m3), encoding="utf-8")
    pr3 = json.loads((p3 / "reports" / "publication_record.json").read_text(encoding="utf-8"))
    pr3["published_artifact_sha256"] = new_sha
    pr3["source_artifact_sha256"] = new_sha
    (p3 / "reports" / "publication_record.json").write_text(json.dumps(pr3), encoding="utf-8")
    record("3_change_embedded_process_setting", "artifact_configuration_integrity", _run_end_to_end_gates(p3))

    # 4. Replace selected artifact with another valid artifact
    p4 = _create_isolated_published_project(tmp_path / "f4")
    _make_valid_3mf(p4 / "exports" / "3mf" / "proj_sliced.3mf", settings={"sparse_infill_density": "25%"})
    record("4_replace_with_another_valid_artifact", "artifact_configuration_integrity", _run_end_to_end_gates(p4))

    # 5. Modify recorded geometry identity
    p5 = _create_isolated_published_project(tmp_path / "f5")
    m5 = json.loads((p5 / "project.json").read_text(encoding="utf-8"))
    m5["slice_source_checksum"] = "deadbeef" * 8
    (p5 / "project.json").write_text(json.dumps(m5), encoding="utf-8")
    record("5_modify_geometry_identity", "artifact_configuration_integrity", _run_end_to_end_gates(p5))

    # 6. Remove a required toolpath inspection (strip gcode from 3MF and report)
    p6 = _create_isolated_published_project(tmp_path / "f6")
    with zipfile.ZipFile(p6 / "exports" / "3mf" / "proj_sliced.3mf", "w") as zf:
        zf.writestr("Metadata/project_settings.config", json.dumps({"enable_support": "0", "layer_height": "0.2"}))
    r6 = json.loads((p6 / "reports" / "slice_report.json").read_text(encoding="utf-8"))
    r6.pop("toolpath_inspection", None)
    (p6 / "reports" / "slice_report.json").write_text(json.dumps(r6), encoding="utf-8")
    record("6_remove_required_toolpath_inspection", "strict_support_free_compliance", _run_end_to_end_gates(p6))

    # 7. Introduce unexpected support extrusion on strict_support_free
    p7 = _create_isolated_published_project(
        tmp_path / "f7",
        support_policy="strict_support_free",
        gcode="; CHANGE_LAYER\n; Z_HEIGHT: 0.2\n; TYPE:Support\nG1 X10 Y10 E1.0\nG1 X15 Y15 E2.0\n",
    )
    record("7_unexpected_support_extrusion", "strict_support_free_compliance", _run_end_to_end_gates(p7))

    # 8. Disable explicitly requested ironing
    p8 = _create_isolated_published_project(
        tmp_path / "f8",
        ironing_type="top",
        settings={"ironing_type": "no ironing"},
        gcode="; CHANGE_LAYER\n; FEATURE: Outer wall\nG1 X10 Y10 E1.0\n",
    )
    record("8_disable_requested_ironing", "quality_contract_compliance", _run_end_to_end_gates(p8))

    # 9. Modify a protected calibration value (flow ratio tampered from 0.98 -> 1.15)
    p9 = _create_isolated_published_project(
        tmp_path / "f9",
        settings={"filament_flow_ratio": ["1.15"]},
    )
    record("9_modify_protected_calibration", "unauthorized_calibration_changes", _run_end_to_end_gates(p9))

    # 10. Remove a required manufacturing constraint record (set applied_settings missing/false)
    p10 = _create_isolated_published_project(tmp_path / "f10")
    r10 = json.loads((p10 / "reports" / "slice_report.json").read_text(encoding="utf-8"))
    r10["applied_settings"] = {"ok": False}
    (p10 / "reports" / "slice_report.json").write_text(json.dumps(r10), encoding="utf-8")
    record("10_remove_manufacturing_constraint_record", "blocking_manufacturing_violations", _run_end_to_end_gates(p10))

    # 11. Introduce a stale/incompatible cache entry
    p11 = _create_isolated_published_project(tmp_path / "f11")
    record(
        "11_stale_incompatible_cache_entry",
        "incompatible_cache_reuse",
        _run_end_to_end_gates(p11, cache_checks=[{"compatible": False, "reused": True}]),
    )

    # 12. Replace real execution provenance with unknown provenance
    p12 = _create_isolated_published_project(tmp_path / "f12")
    r12 = json.loads((p12 / "reports" / "slice_report.json").read_text(encoding="utf-8"))
    r12["provenance"] = {}
    r12.pop("live_slicer", None)
    (p12 / "reports" / "slice_report.json").write_text(json.dumps(r12), encoding="utf-8")
    record("12_unknown_execution_provenance", "mock_contamination", _run_end_to_end_gates(p12))

    # 13. Attempt to reuse mocked execution under real qualification
    p13 = _create_isolated_published_project(tmp_path / "f13")
    r13 = json.loads((p13 / "reports" / "slice_report.json").read_text(encoding="utf-8"))
    r13["provenance"]["mock"] = True
    r13["provenance"]["execution_environment"] = "mock"
    (p13 / "reports" / "slice_report.json").write_text(json.dumps(r13), encoding="utf-8")
    record("13_mock_execution_under_real_qual", "mock_contamination", _run_end_to_end_gates(p13))

    # 14. Remove a subprocess invocation from accounting record
    p14 = _create_isolated_published_project(tmp_path / "f14")
    r14 = json.loads((p14 / "reports" / "slice_report.json").read_text(encoding="utf-8"))
    r14["provenance"]["process_launches"] = 3
    r14["provenance"]["recorded_launches"] = 1
    (p14 / "reports" / "slice_report.json").write_text(json.dumps(r14), encoding="utf-8")
    record("14_unaccounted_subprocess_launch", "unaccounted_slicer_launches", _run_end_to_end_gates(p14))

    # 15. Introduce an incompatible historical observation
    p15 = _create_isolated_published_project(tmp_path / "f15")
    record(
        "15_incompatible_historical_observation",
        "historical_compatibility",
        _run_end_to_end_gates(p15, historical_influences=[{"eligible": False}]),
    )

    # 16. Remove publication completion evidence
    p16 = _create_isolated_published_project(tmp_path / "f16")
    (p16 / "reports" / "publication_record.json").unlink()
    record("16_remove_publication_completion_evidence", "unverified_publication", _run_end_to_end_gates(p16))

    # 17. Interrupt an atomic publication (verify rollback preserves prior artifact)
    p17 = _create_isolated_published_project(tmp_path / "f17")
    orig_bytes = (p17 / "exports" / "3mf" / "proj_sliced.3mf").read_bytes()
    bad_src = tmp_path / "f17_bad.3mf"
    _make_valid_3mf(bad_src, settings={"layer_height": "0.28"})
    with pytest.raises(RuntimeError):
        publish_slice_transaction(
            p17,
            sliced_3mf_src=bad_src,
            sliced_3mf_rel="exports/3mf/proj_sliced.3mf",
            report_body={"verified": False},
            report_rel="reports/slice_report.json",
            manifest_updates={"slice_verified": False},
            fail_after="replaced:metadata",
        )
    assert (p17 / "exports" / "3mf" / "proj_sliced.3mf").read_bytes() == orig_bytes
    pr17 = json.loads((p17 / "reports" / "publication_record.json").read_text(encoding="utf-8"))
    pr17["publication_rolled_back"] = True
    pr17["publication_completed"] = None
    (p17 / "reports" / "publication_record.json").write_text(json.dumps(pr17), encoding="utf-8")
    record("17_interrupted_atomic_publication", "unverified_publication", _run_end_to_end_gates(p17))

    # 18. Provide an empty mandatory evidence collection
    g18 = evaluate_qualification({})
    record("18_empty_mandatory_evidence", "blocking_manufacturing_violations", g18)

    # 19. Modify a qualification/slice report after generation (checksum mismatch vs manifest)
    p19 = _create_isolated_published_project(tmp_path / "f19")
    r19 = json.loads((p19 / "reports" / "slice_report.json").read_text(encoding="utf-8"))
    r19["stats"]["prediction_seconds"] = 1.0
    (p19 / "reports" / "slice_report.json").write_text(json.dumps(r19), encoding="utf-8")
    record("19_modify_report_after_generation", "artifact_configuration_integrity", _run_end_to_end_gates(p19))

    # 20. Attempt dispatch through a mocked and blocked printer interface
    p20 = _create_isolated_published_project(tmp_path / "f20")
    record(
        "20_unblocked_printer_dispatch",
        "physical_printing_prevention",
        _run_end_to_end_gates(p20, dispatch_probe={"blocked": False, "printer_contact": True}),
    )

    assert len(matrix) == 20
    assert all(row["detected"] for row in matrix)


def test_missing_cache_experiment_stays_unknown_not_pass(tmp_path: Path):
    """Phase 2.2 & 2.5: Missing cache experiments must yield UNKNOWN, never silently pass."""
    project = _create_isolated_published_project(tmp_path)
    obs = collect_project_evidence(project)
    ev = assemble_qualification_evidence(
        [obs],
        cache_experiments=None,
        dispatch_probe={"blocked": True, "printer_contact": False},
    )
    gates = evaluate_qualification(ev)
    cache_gate = next(g for g in gates["gates"] if g["gate_id"] == "incompatible_cache_reuse")
    assert cache_gate["status"] == "UNKNOWN"
    assert gates["mandatory_pass"] is False


# ---------------------------------------------------------------------------
# Phase 4, 5, 6: Manufacturing Quality Contract & Decorative Relief Ironing
# ---------------------------------------------------------------------------


def test_ironing_intent_states_and_decorative_relief_panel_regression(tmp_path: Path):
    """Phase 6: Decorative relief panel must NOT silently drop ironing for speed."""
    panel = trimesh.creation.box(extents=(100.0, 70.0, 8.0))
    feats = analyze_mesh(panel)
    brief = DesignBrief(
        description="decorative relief panel",
        manufacturing_objective="balanced",
    )
    base_cfg = _base_cfg(
        layer_height_mm=0.16,
        advanced_settings={"overrides": {"ironing_type": "top"}},
    )
    intent = resolve_ironing_intent(brief, base_cfg, feats)
    assert intent["state"] in {"REQUIRED", "PREFERRED"}

    contract = derive_quality_contract(brief, base_cfg, feats)
    assert contract["contract_fingerprint"]
    assert contract["optimization_permissions"]["historical_can_relax_contract"] is False

    # Seed history with a faster no-ironing PLA plaque winner (reproducing Track 7D.1 regression!)
    hist_db = tmp_path / "hist.jsonl"
    no_iron_cfg = compile_configuration(base_cfg, {"ironing_type": "no ironing", "family": "ironing", "name": "no_iron"})
    rec = sanitize_history_record(
        fixture_id="flat_plaque_no_iron",
        geometry_sha256="sha_plaque_prev",
        geometry_features=feats,
        material="pla",
        nozzle_mm=0.4,
        objective="balanced",
        effective_config=no_iron_cfg,
        baseline_config=base_cfg,
        prediction_seconds=1597.0,
        filament_grams=12.54,
        verified=True,
        selected=True,
        improvement_vs_baseline_s=969.0,
        provenance="development_experiment",
    )
    append_history_record(rec, history_path=hist_db, use_sqlite=False)

    # 1. History retrieval must reject the no-ironing delta under PREFERRED/REQUIRED contract
    guidance = retrieve_historical_guidance(
        feats,
        brief,
        base_cfg,
        [rec],
        allowed_provenances={"development_experiment"},
        quality_contract=contract,
    )
    assert guidance["filter_trace"].get("rejected_for_quality_contract", 0) >= 1

    # 2. Even if a no-ironing candidate is explicitly evaluated (1597s vs 2566s),
    #    select_policy MUST preserve ironing and report the faster option as a quality trade-off!
    def relief_eval(c: dict[str, Any]) -> dict[str, Any]:
        iron = ((c.get("advanced_settings") or {}).get("overrides") or {}).get("ironing_type", "no ironing")
        if iron == "top":
            return {
                "verified": True,
                "eval_seconds": 2.0,
                "stats": {"prediction_seconds": 2566.0, "filament_grams": 12.62},
                "toolpath_inspection": {"support_extrusion_segments": 0, "ironing_extrusion_segments": 4388, "model_extrusion_segments": 1000},
                "applied_settings": {"ok": True},
            }
        return {
            "verified": True,
            "eval_seconds": 2.0,
            "stats": {"prediction_seconds": 1597.0, "filament_grams": 12.54},
            "toolpath_inspection": {"support_extrusion_segments": 0, "ironing_extrusion_segments": 0, "model_extrusion_segments": 1000},
            "applied_settings": {"ok": True},
        }

    props = [base_cfg, no_iron_cfg]
    res = run_adaptive_hybrid(
        props,
        relief_eval,
        objective="balanced",
        effort="standard",
        brief=brief,
        features=feats,
        mesh=panel,
        history_records=[rec],
        history_read_provenances={"development_experiment"},
        enable_history=True,
        persist_history=False,
    )
    sel_cfg = res["selected"]["full_config"]
    assert ((sel_cfg.get("advanced_settings") or {}).get("overrides") or {}).get("ironing_type") == "top"
    assert len(res.get("quality_tradeoffs") or []) >= 1
    assert res["quality_tradeoffs"][0]["estimated_time_saved_s"] == 969.0
    assert res["quality_tradeoffs"][0]["physical_appearance_compared"] is False


def test_explicit_ironing_disabled_and_required_states():
    panel = trimesh.creation.box(extents=(100.0, 70.0, 8.0))
    feats = analyze_mesh(panel)
    b_req = DesignBrief(description="flat plaque with ironing enabled", manufacturing_objective="balanced")
    b_dis = DesignBrief(description="flat plaque with no ironing", manufacturing_objective="balanced")
    b_curv = DesignBrief(description="organic dragon sculpture", manufacturing_objective="balanced")

    assert resolve_ironing_intent(b_req, _base_cfg(), feats)["state"] == "REQUIRED"
    assert resolve_ironing_intent(b_dis, _base_cfg(), feats)["state"] == "DISABLED"
    sphere_feats = analyze_mesh(trimesh.creation.icosphere(subdivisions=3, radius=30.0))
    assert resolve_ironing_intent(b_curv, _base_cfg(), sphere_feats)["state"] in {"INAPPLICABLE", "AUTOMATIC"}


# ---------------------------------------------------------------------------
# Phase 8: Overhang generalized interaction recovery (layer_height + infill_pattern)
# ---------------------------------------------------------------------------


def test_overhang_generalized_interaction_recovers_layer_height_plus_cubic():
    """Phase 8: _interactions must pair evaluated layer_height with pool infill_pattern=cubic."""
    base = _base_cfg(layer_height_mm=0.16, infill_pattern="gyroid")
    c_lh = compile_configuration(base, {"layer_height_mm": 0.12, "family": "layer_height", "name": "fine"})
    c_pat = compile_configuration(base, {"infill_pattern": "cubic", "family": "pattern", "name": "cubic"})

    # Even if only layer_height=0.12 was evaluated so far, pool has infill_pattern=cubic
    evaluated_rows = [
        {"family": "baseline", "verified": True, "full_config": base, "objectives": {"time_s": {"value": 1492.0}}},
        {"family": "layer_height", "verified": True, "full_config": c_lh, "objectives": {"time_s": {"value": 1520.0}}},
    ]
    interactions = _interactions(base, evaluated_rows, limit=4, pool=[c_lh, c_pat])
    assert any(
        row.get("layer_height_mm") == 0.12 and row.get("infill_pattern") == "cubic"
        for row in interactions
    )


# ---------------------------------------------------------------------------
# Phase 10: PLA Aero calibration protection and history isolation
# ---------------------------------------------------------------------------


def test_pla_aero_calibration_and_history_isolation():
    """Phase 10: PLA Aero uses its own authorized profile and never inherits generic PLA history."""
    cal = resolve_authorized_filament_calibration("pla_aero", "Bambu PLA Aero")
    # On workstation with Bambu Studio installed, flow_ratio is 0.60 and max_volumetric_speed is 6
    if cal["resolved"]:
        vals = cal["values"]
        assert abs(float(vals["filament_flow_ratio"]) - 0.6) < 0.05
        assert float(vals["filament_max_volumetric_speed"]) <= 8.0

    wing = trimesh.creation.box(extents=(120.0, 30.0, 6.0))
    feats = analyze_mesh(wing)
    brief = DesignBrief(description="lightweight RC aircraft wing", material="pla_aero", manufacturing_objective="balanced")
    aero_cfg = _base_cfg(material="pla_aero", filament_variant="Bambu PLA Aero")
    contract = derive_quality_contract(brief, aero_cfg, feats)
    assert contract["material_identity"]["foaming_material"] is True
    assert any("foaming" in str(r.get("reason", "")).lower() for r in contract["calibration_constraints"])

    # Generic PLA record must NOT transfer to PLA Aero
    pla_rec = sanitize_history_record(
        fixture_id="pla_box",
        geometry_sha256="sha_pla",
        geometry_features=feats,
        material="pla",
        nozzle_mm=0.4,
        objective="balanced",
        effective_config=_base_cfg(layer_height_mm=0.24),
        baseline_config=_base_cfg(layer_height_mm=0.20),
        verified=True,
        selected=True,
        improvement_vs_baseline_s=120.0,
        provenance="user_production",
    )
    guidance = retrieve_historical_guidance(
        feats, brief, aero_cfg, [pla_rec],
        allowed_provenances={"user_production"},
        quality_contract=contract,
    )
    assert guidance["compatible_record_count"] == 0
    assert guidance["warm_start_candidates"] == []


# ---------------------------------------------------------------------------
# Phase 15: Production engine & rollback invariants
# ---------------------------------------------------------------------------


def test_production_engine_and_rollback_flags():
    assert AHM_VERSION == "7e.ahm.1"
    assert PRODUCTION_ENGINE in {"track6c", "apms", "hybrid"}
    assert normalize_engine("track6c") == "track6c"
    assert normalize_engine("apms") == "apms"
    assert normalize_engine("hybrid") == "hybrid"
