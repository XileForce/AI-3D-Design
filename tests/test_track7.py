"""Track 7 optimizer, knowledge, outcomes and synthetic benchmark tests.

Slicer-backed cases use a fake evaluator. They are not Bambu Studio runs.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import trimesh

from studio.intent import DesignBrief, DesignRequest, brief_from_request, normalize_manufacturing_effort
from studio.knowledge import import_user_datasheet, knowledge_status, resolve_claims, write_research_request
from studio.knowledge.catalog import builtin_entries
from studio.knowledge.schema import knowledge_fingerprint, validate_entry
from studio.optimizer.benchmark import SyntheticProblem, run_benchmark_suite
from studio.optimizer.compiler import compile_configuration, configuration_fingerprint
from studio.optimizer.constraints import pre_slice_constraints, summarize_constraints
from studio.optimizer.engine import optimize_planner_screen
from studio.optimizer.flags import PRODUCTION_ENGINE
from studio.optimizer.geometry import analyze_mesh, stair_step_proxy
from studio.optimizer.journal import load_journal
from studio.optimizer.objectives import dominates, select_policy
from studio.optimizer.search import run_apms
from studio.optimizer.space import build_parameter_space, propose_candidates
from studio.outcomes import list_print_outcomes, recommend_from_outcomes, record_print_outcome
from studio.planner import optimize_slicing_configurations, resolve_manufacturing_objective


def _baseline_config(**changes):
    config = {
        "material": "pla",
        "nozzle_mm": 0.4,
        "layer_height_mm": 0.20,
        "wall_loops": 4,
        "top_shell_layers": 6,
        "bottom_shell_layers": 5,
        "infill_density_pct": 20,
        "infill_pattern": "gyroid",
        "seam_position": "aligned",
        "brim_type": "auto_brim",
        "support_strategy": "normal_auto",
        "supports": True,
        "support_policy": "automatic",
        "objective": "fastest",
        "locked_structural": None,
        "advanced_settings": {"overrides": {
            "ironing_type": "no ironing",
            "enable_wrapping_detection": "1",
            "interlocking_beam": "0",
            "wall_generator": "classic",
        }},
        "process_settings": [
            {"key": "layer_height", "value": "0.20", "status": "supported"},
            {"key": "wall_loops", "value": "4", "status": "supported"},
            {"key": "top_shell_layers", "value": "6", "status": "supported"},
            {"key": "bottom_shell_layers", "value": "5", "status": "supported"},
            {"key": "sparse_infill_density", "value": "20%", "status": "supported"},
            {"key": "nozzle_temperature", "value": "preserved-calibration-only", "status": "unsupported"},
        ],
        "calibration_fingerprint": "cal-a",
    }
    config.update(changes)
    return config


def _evaluate_factory():
    calls = []

    def evaluate(config):
        calls.append(config["configuration_fingerprint"])
        layer = float(config["layer_height_mm"])
        walls = int(config["wall_loops"])
        infill = int(config["infill_density_pct"])
        time_s = 20.0 / layer + walls * 5 + infill
        grams = 10 + infill * 0.2 + walls * 0.4
        return {
            "verified": True,
            "applied_settings": {"ok": True, "missing": [], "mismatches": []},
            "stats": {"prediction_seconds": time_s, "filament_grams": grams, "support_grams": 0.0, "purge_grams": 0.0},
            "toolpath_inspection": {"support_extrusion_segments": 0},
            "eval_seconds": 0.001,
        }

    return calls, evaluate


def test_production_default_is_track6c():
    from studio.assessment import VERSION
    from studio.optimizer.flags import TRACK6C_VERSION

    assert PRODUCTION_ENGINE == "track6c"
    assert TRACK6C_VERSION == VERSION


def test_track6c_still_selects_first_feasible_family_member(tmp_path: Path):
    brief = DesignBrief(description="bracket", purpose_kind="functional", expected_loads="5 kg", material="petg")

    def fake(_project, cand):
        minutes = 120.0 if cand["name"] == "strength_layer_bond" else 40.0
        return {"estimated_time_minutes": minutes, "estimated_filament_grams": 30.0, "verified": True}

    opt = optimize_slicing_configurations(tmp_path, brief, slice_runner=fake, engine="track6c")
    assert opt["engine"] == "track6c"
    assert opt["selected"]["config"]["name"] == "strength_walls"


def test_apms_does_not_keep_the_first_feasible_candidate(tmp_path: Path):
    config = _baseline_config(objective="fastest")
    brief = DesignBrief(description="cover", manufacturing_objective="fastest")
    proposed = propose_candidates(config, brief, {"inferred": {"extents_mm": [40, 40, 20], "top_horizontal_area_mm2": 0, "triangle_count": 12}})
    calls, evaluate = _evaluate_factory()
    result = run_apms(proposed["proposals"], evaluate, objective="fastest", budget={"max_trials": 8, "discretionary_seconds": 30}, brief=brief, features={"blockers": []}, project=tmp_path, context_fingerprint="ctx")
    assert result["selected"]["config"]["layer_height_mm"] == 0.24
    assert result["selected"]["fingerprint"] != proposed["baseline"]["configuration_fingerprint"]
    assert result["optimality"] == "not_claimed"
    assert len(calls) == len(set(calls))


def test_minimum_material_prefers_lower_mass(tmp_path: Path):
    config = _baseline_config(objective="minimum_material")
    brief = DesignBrief(description="cover", manufacturing_objective="minimum_material")
    features = {"inferred": {"extents_mm": [40, 40, 20], "top_horizontal_area_mm2": 0, "triangle_count": 12, "thin_in_z": False}}
    proposed = propose_candidates(config, brief, features)
    _calls, evaluate = _evaluate_factory()
    result = run_apms(proposed["proposals"], evaluate, objective="minimum_material", budget={"max_trials": 8, "discretionary_seconds": 30}, brief=brief, features=features)
    selected_infill = result["selected"]["config"]["infill_density_pct"]
    assert selected_infill < 20


def test_hard_constraint_is_not_offset_by_a_faster_time():
    config = _baseline_config(objective="strength", locked_structural={"min_wall_loops": 4, "min_infill_density_pct": 15, "infill_pattern": "gyroid"}, wall_loops=2)
    brief = DesignBrief(description="bracket for strength", expected_loads="5 kg")
    summary = summarize_constraints(pre_slice_constraints(config, brief, geometry={"inferred": {"triangle_count": 12}, "blockers": []}))
    assert summary["passed"] is False
    assert any(row["name"] == "structural_walls" and row["status"] == "fail" for row in summary["results"])


def test_missing_evidence_does_not_dominate():
    full = {"verified": True, "constraints": {"passed": True}, "objectives": {
        "time_s": {"known": True, "value": 10, "direction": "minimize"},
        "material_g": {"known": True, "value": 5, "direction": "minimize"},
    }}
    missing = {"verified": True, "constraints": {"passed": True}, "objectives": {
        "time_s": {"known": False, "value": None, "direction": "minimize"},
        "material_g": {"known": True, "value": 1, "direction": "minimize"},
    }}
    assert dominates(missing, full, ["time_s", "material_g"]) is False
    assert dominates(full, missing, ["time_s", "material_g"]) is False


def test_compiler_updates_dependent_shells_and_process_rows():
    compiled = compile_configuration(_baseline_config(), {"layer_height_mm": 0.12, "name": "fine", "family": "layer"})
    assert compiled["top_shell_layers"] == 10
    assert compiled["bottom_shell_layers"] == 9
    rows = {row["key"]: row["value"] for row in compiled["process_settings"]}
    assert rows["layer_height"] == "0.12"
    assert rows["top_shell_layers"] == "10"
    assert rows["nozzle_temperature"] == "preserved-calibration-only"
    again = compile_configuration(_baseline_config(), {"layer_height_mm": 0.12, "name": "fine", "family": "layer"})
    assert configuration_fingerprint(compiled) == configuration_fingerprint(again)


def test_strict_support_free_excludes_support_search_and_blocks_floating_geometry():
    config = _baseline_config(support_policy="strict_support_free", supports=False, support_strategy="none")
    brief = DesignBrief(description="no supports", support_policy="strict_support_free")
    space = build_parameter_space(config, brief, {"inferred": {"extents_mm": [20, 20, 10], "triangle_count": 12}})
    assert any(row["parameter"] == "support_strategy" for row in space["exclusions"])
    blocked = summarize_constraints(pre_slice_constraints(config, brief, geometry={"inferred": {"triangle_count": 24}, "blockers": ["floating_region"]}))
    assert any(row["name"] == "strict_support_free_geometry" and row["status"] == "fail" for row in blocked["results"])
    clear = summarize_constraints(pre_slice_constraints(config, brief, geometry={"inferred": {"triangle_count": 24}, "blockers": []}))
    assert any(row["name"] == "strict_support_free_geometry" and row["status"] == "pass" for row in clear["results"])


def test_unknown_filament_does_not_receive_petg_hf_temperature():
    generic = resolve_claims({"material_family": "PETG", "filament_variant": None, "manufacturer": None})
    assert "recommended_nozzle_temperature" not in generic["claims"]
    exact = resolve_claims({"material_family": "PETG", "manufacturer": "Bambu Lab", "filament_variant": "Bambu PETG HF"})
    claim = exact["claims"]["recommended_nozzle_temperature"]["entry"]
    assert claim["value"]["minimum"] == 230
    assert claim["filament_variant"] == "Bambu PETG HF"
    assert exact["overrides_applied"] is False


def test_hardware_cap_beats_a_hotter_calibration():
    entries = [
        validate_entry({
            "schema_version": 1, "knowledge_id": "cap", "material_family": None, "manufacturer": None,
            "filament_variant": None, "claim": "maximum_nozzle_temperature", "value": 350, "unit": "C",
            "source_url": None, "source_revision": None, "retrieved_at": "2026-12-16", "applicability": {},
            "evidence_class": "hardware_restriction", "limitations": [], "review_status": "reviewed",
        }),
        validate_entry({
            "schema_version": 1, "knowledge_id": "hot", "material_family": "PLA", "manufacturer": None,
            "filament_variant": None, "claim": "maximum_nozzle_temperature", "value": 400, "unit": "C",
            "source_url": None, "source_revision": None, "retrieved_at": "2026-12-16", "applicability": {},
            "evidence_class": "user_calibration", "limitations": [], "review_status": "reviewed",
        }),
    ]
    resolved = resolve_claims({"material_family": "PLA"}, entries)
    assert resolved["claims"]["maximum_nozzle_temperature"]["entry"]["knowledge_id"] == "cap"
    assert resolved["conflicts"]


def test_user_datasheet_is_not_activated(tmp_path: Path):
    stored = import_user_datasheet({
        "knowledge_id": "user-petg",
        "material_family": "PETG",
        "claim": "recommended_nozzle_temperature",
        "value": 999,
        "source_url": "file://local-tds",
    }, dest=tmp_path)
    assert stored["review_status"] == "unverified"
    assert stored["applied_as_override"] is False
    request = write_research_request("generic PETG drying schedule", project=tmp_path, gaps=["drying hours"])
    body = json.loads(Path(request["path"]).read_text(encoding="utf-8"))
    assert body["network_called"] is False
    assert "execute" not in json.dumps(body["instructions"]).lower() or "not as instructions" in json.dumps(body["instructions"]).lower()


def test_knowledge_fingerprint_is_stable():
    assert knowledge_fingerprint(builtin_entries()) == knowledge_fingerprint(builtin_entries())
    assert knowledge_status()["paid_api"] is False


def test_budget_and_cancellation(tmp_path: Path):
    config = _baseline_config()
    brief = DesignBrief(description="cover")
    proposed = propose_candidates(config, brief, {"inferred": {"extents_mm": [30, 30, 20], "triangle_count": 12, "top_horizontal_area_mm2": 0}})
    calls, evaluate = _evaluate_factory()
    quick = run_apms(proposed["proposals"], evaluate, objective="fastest", budget={"max_trials": 3, "discretionary_seconds": 90}, brief=brief, features={"blockers": []})
    assert quick["budget"]["new_trials"] <= 3
    cancel_calls = []

    def cancel_after_first(candidate):
        result = evaluate(candidate)
        if len(cancel_calls) == 0:
            cancel_calls.append(candidate["name"])
            event.set()
        return result

    import threading
    event = threading.Event()
    cancelled = run_apms(proposed["proposals"], cancel_after_first, objective="fastest", budget={"max_trials": 8, "discretionary_seconds": 90}, brief=brief, features={"blockers": []}, cancel_event=event)
    assert cancelled["stopping_reason"] == "cancelled"
    assert len(cancel_calls) == 1


def test_resume_does_not_repeat_a_verified_trial(tmp_path: Path):
    config = _baseline_config()
    brief = DesignBrief(description="cover")
    proposed = propose_candidates(config, brief, {"inferred": {"extents_mm": [30, 30, 20], "triangle_count": 12, "top_horizontal_area_mm2": 0}})
    calls, evaluate = _evaluate_factory()
    first = run_apms(proposed["proposals"], evaluate, objective="fastest", budget={"max_trials": 4, "discretionary_seconds": 90}, brief=brief, features={"blockers": []}, project=tmp_path, context_fingerprint="same")
    again_calls = []

    def count_again(candidate):
        again_calls.append(candidate["configuration_fingerprint"])
        return evaluate(candidate)

    second = run_apms(proposed["proposals"], count_again, objective="fastest", budget={"max_trials": 4, "discretionary_seconds": 90}, brief=brief, features={"blockers": []}, project=tmp_path, context_fingerprint="same")
    assert second["budget"]["reused"] >= 1
    assert set(again_calls).isdisjoint(set(calls) & set(again_calls)) or second["budget"]["new_trials"] < first["budget"]["new_trials"]
    journal = load_journal(tmp_path, "same")
    assert journal["rng_state"] is None


def test_corrupt_journal_is_quarantined(tmp_path: Path):
    folder = tmp_path / ".cache" / "optimizer"
    folder.mkdir(parents=True)
    (folder / "journal.json").write_text("{not json", encoding="utf-8")
    loaded = load_journal(tmp_path, "fresh")
    assert loaded["context_fingerprint"] == "fresh"
    assert list(folder.glob("journal.corrupt-*.json"))


def test_legacy_outcome_defaults_are_not_observations(tmp_path: Path):
    path = tmp_path / "reports" / "print_outcomes.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps([{
        "material": "pla", "nozzle_mm": 0.4, "layer_height_mm": 0.20,
        "surface_quality": "good", "support_removal": "clean", "fit_accuracy": "good",
        "assembly_difficulty": "easy", "notes": "old",
    }]), encoding="utf-8")
    rows = list_print_outcomes(tmp_path)
    assert rows[0]["legacy_unverified"]["material"] == "pla"
    assert recommend_from_outcomes(rows, material="pla", nozzle_mm=0.4)["sufficient_evidence"] is False
    saved = record_print_outcome(
        tmp_path, notes="historical", material="petg", nozzle_mm=0.4, fit_accuracy="tight",
        geometry_checksum="abc", slice_artifact_checksum="def", status="partial_failure",
    )
    assert saved["bound_to_current_publication"] is False
    assert saved["material"] == "petg"
    assert saved["surface_quality"] is None
    advice = recommend_from_outcomes([
        record_print_outcome(tmp_path, material="petg", nozzle_mm=0.4, fit_accuracy="tight"),
        record_print_outcome(tmp_path, material="petg", nozzle_mm=0.4, fit_accuracy="tight"),
        record_print_outcome(tmp_path, material="pla", nozzle_mm=0.4, fit_accuracy="tight"),
    ], material="petg", nozzle_mm=0.4, filament_variant="Bambu PETG HF")
    assert advice["calibration_overwrite"] is False
    assert advice["geometry_modified"] is False
    assert advice["claim_class"] == "observed_association"


def test_stair_proxy_is_labeled_and_grows_with_layer_height():
    mesh = trimesh.creation.cone(radius=8.0, height=12.0, sections=16)
    fine = stair_step_proxy(mesh, 0.12)
    coarse = stair_step_proxy(mesh, 0.24)
    assert fine["evidence_class"] == "geometry_derived"
    assert fine["label"] == "geometric_proxy"
    assert coarse["value_mm"] > fine["value_mm"]
    features = analyze_mesh(mesh, semantic={})
    assert features["semantic"]["visible_front"] is None
    assert "visible_front" in features["unknown"]


def test_dedicated_support_and_unknown_remaining_filament_do_not_pass():
    config = _baseline_config(support_policy="dedicated_support_material", material_recommendation={"assigned_spool": {}})
    brief = DesignBrief(description="use dedicated support", support_policy="dedicated_support_material", use_loaded_only=True)
    summary = summarize_constraints(pre_slice_constraints(config, brief, geometry={"inferred": {"triangle_count": 8}, "blockers": []}))
    assert summary["passed"] is False
    loaded = _baseline_config(material_recommendation={"status": "loaded_match", "assigned_spool": {"estimated_remaining_grams": None}})
    loaded_brief = DesignBrief(description="loaded only", use_loaded_only=True)
    loaded_summary = summarize_constraints(pre_slice_constraints(loaded, loaded_brief, geometry={"inferred": {"triangle_count": 8}, "blockers": []}))
    assert loaded_summary["passed"] is False


def test_natural_language_effort_does_not_change_quality_mode():
    request = DesignRequest(project_name="bracket", description="Use Exceptional manufacturing optimization and optimize for strength")
    brief = brief_from_request(request)
    assert brief.quality_mode == "standard"
    assert brief.manufacturing_effort == "exceptional"
    assert resolve_manufacturing_objective(brief) == "strength"
    assert normalize_manufacturing_effort(None, "quick manufacturing pass") == "quick"


def test_synthetic_benchmark_beats_first_feasible_without_claiming_a_print():
    report = run_benchmark_suite(budget=8)
    assert report["physical_manufacturing_claim"] is False
    assert report["apms_beats_legacy_on_held_out_families"] is True
    for family in ("A", "B"):
        summary = report["families"][family]["summary"]
        assert summary["apms"]["regret_s"] < summary["track6c_first_feasible"]["regret_s"]
        assert summary["apms"]["overhead_s"] >= 0
    problem = SyntheticProblem("A")
    hidden = problem.evaluate({"layer_height_mm": 0.20, "wall_loops": 4, "infill_density_pct": 30, "infill_pattern": "cubic", "support": "off", "support_density": None})
    assert hidden["failed"] is True


def test_select_policy_keeps_baseline_for_balanced_without_a_real_gain():
    baseline = {"fingerprint": "base", "verified": True, "constraints": {"passed": True}, "calibration_fingerprint": "c", "objectives": {
        "time_s": {"known": True, "value": 100, "direction": "minimize"},
        "material_g": {"known": True, "value": 10, "direction": "minimize"},
        "stair_proxy_mm": {"known": True, "value": 0.05, "direction": "minimize"},
    }}
    slight = {"fingerprint": "slight", "verified": True, "constraints": {"passed": True}, "objectives": {
        "time_s": {"known": True, "value": 99, "direction": "minimize"},
        "material_g": {"known": True, "value": 10, "direction": "minimize"},
        "stair_proxy_mm": {"known": True, "value": 0.05, "direction": "minimize"},
    }}
    decision = select_policy([baseline, slight], "balanced", "base")
    assert decision["selected"]["fingerprint"] == "base"


def test_viewer_exposes_effort_without_removing_slice():
    html = Path("studio/static/index.html").read_text(encoding="utf-8")
    assert 'id="sliceBtn"' in html
    assert 'id="sliceEffort"' in html
    assert 'id="sliceEngine"' in html
    assert "Not reported" in html
    script = Path("studio/static/viewer.js").read_text(encoding="utf-8")
    assert "manufacturing_effort" in script
    assert "manufacturing_engine" in script
