"""Track 7A regressions. Slicer evidence here is structured and explicit."""

from __future__ import annotations

import json
import random
from pathlib import Path

import trimesh

from studio.assessment import blockers
from studio.intent import DesignBrief
from studio.optimizer.compiler import compile_configuration
from studio.optimizer.constraints import post_slice_constraints, summarize_constraints
from studio.optimizer.contract import effort_budget
from studio.optimizer.engine import prepare_with_engine
from studio.optimizer.flags import APMS_VERSION, PRODUCTION_ENGINE
from studio.optimizer.identity import policy_identity, slice_identity
from studio.optimizer.journal import load_journal
from studio.optimizer.search import run_apms
from studio.optimizer.track7a_bench import run_track7a_suite
from studio.workstation import run_harness


def _config(**changes):
    base = {
        "material": "pla", "nozzle_mm": 0.4, "layer_height_mm": 0.20, "wall_loops": 4,
        "top_shell_layers": 5, "bottom_shell_layers": 4, "infill_density_pct": 20,
        "infill_pattern": "gyroid", "seam_position": "aligned", "brim_type": "auto_brim",
        "support_strategy": "none", "supports": False, "support_policy": "automatic",
        "objective": "fastest", "locked_structural": None,
        "advanced_settings": {"overrides": {"ironing_type": "no ironing", "enable_wrapping_detection": "1", "interlocking_beam": "0", "wall_generator": "classic"}},
        "process_settings": [
            {"key": "layer_height", "value": "0.20", "status": "supported"},
            {"key": "wall_loops", "value": "4", "status": "supported"},
            {"key": "top_shell_layers", "value": "5", "status": "supported"},
            {"key": "sparse_infill_density", "value": "20%", "status": "supported"},
        ],
    }
    base.update(changes)
    compiled = compile_configuration(base, {"family": "baseline", "name": "baseline"})
    compiled["baseline_shell_thickness_mm"] = dict(compiled["shell_thickness_mm"])
    return compiled


def _verified(time_s, grams=12.0):
    return {
        "verified": True,
        "stats": {"prediction_seconds": time_s, "filament_grams": grams},
        "applied_settings": {"ok": True, "missing": [], "mismatches": []},
        "toolpath_inspection": {"support_extrusion_segments": 0},
        "sliced_3mf": "memory.3mf",
        "artifact_sha256": "abc",
        "settings_fingerprint": "settings",
    }


def test_dynamic_interaction_wins_through_preparation(tmp_path, monkeypatch):
    def fake_slice(project, manufacturing_config=None, **kwargs):
        layer = float(manufacturing_config["layer_height_mm"])
        pattern = str(manufacturing_config["infill_pattern"])
        time_s = 180.0
        if abs(layer - 0.24) < 1e-6 and pattern == "cubic":
            time_s = 40.0
        elif abs(layer - 0.24) < 1e-6 or pattern == "cubic":
            time_s = 160.0
        report = _verified(time_s, 10 + manufacturing_config["infill_density_pct"] * 0.1)
        report["sliced_3mf"] = str(tmp_path / "slice.3mf")
        return report

    monkeypatch.setattr("studio.slicer.slice_artifact", fake_slice)
    brief = DesignBrief(description="cover", manufacturing_objective="fastest", manufacturing_effort="standard")
    config = _config(objective="fastest")
    plan = {"resolved_objective": "fastest", "geometry_analysis": {"blockers": [], "components": []}}
    selected, _comparisons, info = prepare_with_engine(
        tmp_path, brief, plan, [config], engine="apms", effort="standard",
    )
    assert selected is not None
    winner, report = selected
    assert winner["layer_height_mm"] == 0.24
    assert winner["infill_pattern"] == "cubic"
    assert winner["configuration_fingerprint"]
    assert report["stats"]["prediction_seconds"] == 40.0
    assert info["algorithm"] == APMS_VERSION
    assert info["promotion_status"] == "WORKSTATION_VERIFICATION_REQUIRED"


def test_layer_change_keeps_shell_thickness_and_process_rows():
    compiled = compile_configuration(_config(top_shell_layers=5, layer_height_mm=0.20), {"layer_height_mm": 0.12, "family": "layer", "name": "fine"})
    assert compiled["top_shell_layers"] >= 9
    assert compiled["shell_thickness_mm"]["top"] + 1e-6 >= 1.0
    rows = {row["key"]: row["value"] for row in compiled["process_settings"] if row["status"] == "supported"}
    assert rows["layer_height"] == "0.12"
    assert rows["top_shell_layers"] == str(compiled["top_shell_layers"])
    assert rows["wall_loops"] == str(compiled["wall_loops"])


def test_randomized_compiles_agree_with_themselves():
    rng = random.Random(7)
    for _ in range(25):
        layer = rng.choice((0.12, 0.16, 0.20, 0.24))
        walls = rng.randint(2, 6)
        infill = rng.choice((5, 10, 15, 20, 30))
        pattern = rng.choice(("gyroid", "cubic", "grid"))
        first = compile_configuration(_config(), {"layer_height_mm": layer, "wall_loops": walls, "infill_density_pct": infill, "infill_pattern": pattern, "family": "random", "name": "random"})
        second = compile_configuration(_config(), {"layer_height_mm": layer, "wall_loops": walls, "infill_density_pct": infill, "infill_pattern": pattern, "family": "random", "name": "random"})
        assert first["configuration_fingerprint"] == second["configuration_fingerprint"]
        assert first["top_shell_layers"] * layer + 1e-6 >= 5 * 0.20


def test_missing_applied_settings_and_toolpaths_block_publication():
    brief = DesignBrief(description="part")
    config = _config()
    missing = summarize_constraints(post_slice_constraints(config, brief, {"verified": True, "stats": {"prediction_seconds": 10, "filament_grams": 1}}))
    assert missing["passed"] is False
    assert any(row["name"] == "settings_applied" and row["status"] == "unknown" for row in missing["results"])
    assert any(row["name"] == "toolpath_complete" and row["status"] == "unknown" for row in missing["results"])
    no_support = summarize_constraints(post_slice_constraints(config, brief, {
        "verified": True,
        "stats": {"prediction_seconds": 10, "filament_grams": 1},
        "applied_settings": {"ok": True, "missing": [], "mismatches": []},
        "toolpath_inspection": {},
    }))
    assert any(row["name"] == "toolpath_complete" and row["status"] == "unknown" for row in no_support["results"])


def test_bridge_does_not_clear_a_distant_overhang():
    findings = [
        {"category": "printable_bridge", "severity": "info", "region": {"bounds_mm": [[0, 0, 10], [20, 5, 12]]}},
        {"category": "unsupported_horizontal", "severity": "warn", "region": {"bounds_mm": [[40, 0, 10], [60, 20, 14]]}},
    ]
    assert "unsupported_horizontal" in blockers({"findings": findings, "minimum_sampled_wall_mm": 1.2})
    covered = [
        {"category": "printable_bridge", "severity": "info", "region": {"bounds_mm": [[0, 0, 10], [20, 10, 12]]}},
        {"category": "unsupported_horizontal", "severity": "warn", "region": {"bounds_mm": [[0, 0, 10], [20, 10, 12]]}},
    ]
    assert "unsupported_horizontal" not in blockers({"findings": covered, "minimum_sampled_wall_mm": 1.2})


def test_slice_identity_ignores_effort_and_policy_identity_does_not():
    config = _config()
    left = slice_identity(config, geometry_sha="g", slicer_version="02.09.02.65", verification_version="6c.6")
    right = slice_identity(config, geometry_sha="g", slicer_version="02.09.02.65", verification_version="6c.6")
    assert left == right
    changed = slice_identity({**config, "material": "petg"}, geometry_sha="g", slicer_version="02.09.02.65", verification_version="6c.6")
    assert changed != left
    assert policy_identity(left, objective="fastest", effort="quick", constraints={}, algorithm=APMS_VERSION) != policy_identity(left, objective="fastest", effort="exceptional", constraints={}, algorithm=APMS_VERSION)


def test_corrupt_journal_and_resume_match_a_full_run(tmp_path):
    proposals = [_config()]
    from studio.optimizer.space import propose_candidates
    proposals = propose_candidates(_config(), DesignBrief(description="cover", manufacturing_objective="fastest"), {"inferred": {"extents_mm": [40, 40, 20], "triangle_count": 12, "top_horizontal_area_mm2": 0}})["proposals"]
    brief = DesignBrief(description="cover")
    budget = effort_budget("quick")

    def evaluate(config):
        return _verified(100.0 / float(config["layer_height_mm"]))

    full = run_apms(proposals, evaluate, objective="fastest", budget=budget, brief=brief, features={"blockers": []}, project=tmp_path / "full", context_fingerprint="same")
    partial_root = tmp_path / "partial"
    calls = {"n": 0}

    def stop_early(config):
        calls["n"] += 1
        if calls["n"] == 1:
            from studio.optimizer.journal import request_cancel
            request_cancel(partial_root)
        return evaluate(config)

    stopped = run_apms(proposals, stop_early, objective="fastest", budget=budget, brief=brief, features={"blockers": []}, project=partial_root, context_fingerprint="same")
    assert stopped["stopping_reason"] == "cancelled"
    from studio.optimizer.journal import clear_cancel
    clear_cancel(partial_root)
    resumed = run_apms(proposals, evaluate, objective="fastest", budget=budget, brief=brief, features={"blockers": []}, project=partial_root, context_fingerprint="same")
    assert resumed["selected"]["fingerprint"] == full["selected"]["fingerprint"]
    (partial_root / ".cache" / "optimizer" / "journal.json").write_text("{", encoding="utf-8")
    loaded = load_journal(partial_root, "same")
    assert loaded["context_fingerprint"] == "same"
    assert loaded["evaluations"] == {}


def test_required_ironing_is_not_removed_for_speed():
    config = _config()
    config["advanced_settings"]["overrides"]["ironing_type"] = "no ironing"
    brief = DesignBrief(description="keep ironing on the plaque")
    summary = summarize_constraints(__import__("studio.optimizer.constraints", fromlist=["pre_slice_constraints"]).pre_slice_constraints(config, brief, geometry={"inferred": {"triangle_count": 12}, "blockers": [], "ironing_required": True}))
    assert any(row["name"] == "required_finish" and row["status"] == "fail" for row in summary["results"])


def test_harness_does_not_claim_a_real_slice(tmp_path, monkeypatch):
    monkeypatch.setattr("studio.workstation.discover_studio", lambda: {"executable": None, "version": None})
    report = run_harness(tmp_path / "report.json", budget=3, mode="smoke")
    assert report["bambu_studio"]["slicing_performed"] is False
    assert report["statuses"]["real_slicer_verified"] is False
    assert report["exit_code"] == 2
    assert report["print_job_started"] is False
    assert PRODUCTION_ENGINE == "track6c"


def test_held_out_dominated_pair_is_investigated():
    suite = run_track7a_suite(seeds=(0,), held_out=(100,))
    pair = suite["families"]["dominated_pair"]
    assert pair["held_out_track7a_mean_regret_s"] is not None
    assert pair["held_out_track7a_mean_regret_s"] <= pair["held_out_track7_mean_regret_s"] + 1e-6
    assert suite["physical_manufacturing_claim"] is False


def test_portable_fixture_writes_a_mesh(tmp_path):
    from studio.qualification.fixtures import build_fixtures, optional_local_projects
    rows = build_fixtures(tmp_path)
    assert any(row["name"] == "unsupported_island" for row in rows)
    mesh = trimesh.load(tmp_path / "unsupported_island.stl", force="mesh")
    assert len(mesh.faces) > 0
    assert any(row["status"] in {"AVAILABLE", "FIXTURE_UNAVAILABLE"} for row in optional_local_projects())
    json.dumps(rows)
