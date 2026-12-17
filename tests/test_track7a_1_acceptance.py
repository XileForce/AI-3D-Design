"""Track 7A.1 end-to-end acceptance tests.

Every claimed capability is verified with an executable test.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import trimesh

from studio.intent import DesignBrief
from studio.optimizer.compiler import compile_configuration
from studio.optimizer.contract import effort_budget
from studio.optimizer.engine import prepare_with_engine
from studio.optimizer.journal import clear_cancel, load_journal, request_cancel
from studio.optimizer.search import run_apms
from studio.optimizer.space import propose_candidates
from studio.optimizer.track7a_bench import _score, run_track7a_suite
from studio.qualification.fixtures import build_fixtures
from studio.workstation import run_harness


def _config(**changes):
    base = {
        "material": "pla",
        "nozzle_mm": 0.4,
        "layer_height_mm": 0.20,
        "wall_loops": 4,
        "top_shell_layers": 5,
        "bottom_shell_layers": 4,
        "infill_density_pct": 20,
        "infill_pattern": "gyroid",
        "seam_position": "aligned",
        "brim_type": "auto_brim",
        "support_strategy": "none",
        "supports": False,
        "support_policy": "automatic",
        "objective": "fastest",
        "locked_structural": None,
        "advanced_settings": {
            "overrides": {
                "ironing_type": "no ironing",
                "enable_wrapping_detection": "1",
                "interlocking_beam": "0",
                "wall_generator": "classic",
            }
        },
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


def _verified_report(time_s: float = 60.0, grams: float = 12.0) -> dict:
    return {
        "verified": True,
        "stats": {"prediction_seconds": time_s, "filament_grams": grams},
        "applied_settings": {"ok": True, "missing": [], "mismatches": []},
        "toolpath_inspection": {"support_extrusion_segments": 0},
        "sliced_3mf": "memory.3mf",
        "artifact_sha256": "abc",
        "settings_fingerprint": "settings",
    }


def test_workstation_harness_mock_slicing_and_resume(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp("t7a")
    calls: list[tuple[str, str]] = []

    def mock_slicer(project_dir: Path, *, artifact_path: Path, manufacturing_config: dict, **kwargs) -> dict:
        calls.append((artifact_path.stem, str(manufacturing_config.get("name"))))
        if artifact_path.stem == "unsupported_island" and manufacturing_config.get("support_policy") == "strict_support_free":
            raise RuntimeError("strict_support_free geometry review required: floating_region")
        layer = float(manufacturing_config.get("layer_height_mm", 0.20))
        return _verified_report(time_s=round(24.0 / layer, 2), grams=14.5)

    report_path = tmp_path / "workstation.json"
    report = run_harness(report_path, budget=3, mode="smoke", slicer=mock_slicer)
    assert report["bambu_studio"]["slicing_performed"] is True
    assert report["bambu_studio"]["mock_executor_used"] is True
    assert report["statuses"]["slicer_run"] == "MOCK_VERIFIED"
    assert report["statuses"]["real_slicer_verified"] is False
    assert report["exit_code"] == 0
    assert report_path.with_suffix(".md").is_file()
    assert len(report["slicing_runs"]) == 15  # 5 smoke fixtures * 3 arms
    island_rows = [r for r in report["slicing_runs"] if r["fixture"] == "unsupported_island"]
    assert all(not r["verified"] for r in island_rows)

    # Simulate partial checkpoint and resume: only remaining steps should execute.
    state_path = report_path.with_suffix(".state.json")
    state = json.loads(state_path.read_text(encoding="utf-8"))
    keys = list(state["completed"].keys())
    trimmed = {k: state["completed"][k] for k in keys[:6]}
    state["completed"] = trimmed
    state_path.write_text(json.dumps(state), encoding="utf-8")

    calls.clear()
    resumed = run_harness(report_path, budget=3, mode="smoke", resume=True, slicer=mock_slicer)
    assert resumed["resumed_from_checkpoint"] is True
    assert resumed["skipped_completed_steps"] == 6
    assert len(resumed["slicing_runs"]) == 15
    assert len(calls) < 15 * 3  # skipped the 6 already-completed arms


def test_workstation_harness_real_slicer_status_when_studio_present(tmp_path_factory, monkeypatch):
    tmp_path = tmp_path_factory.mktemp("t7a")
    fake_exe = tmp_path / "bambu-studio.exe"
    fake_exe.write_text("exe", encoding="utf-8")
    monkeypatch.setattr("studio.workstation.discover_studio", lambda: {"executable": str(fake_exe), "version": "02.09.02.65"})

    def fake_real_slice(project_dir: Path, *, artifact_path: Path, manufacturing_config: dict, **kwargs) -> dict:
        if artifact_path.stem == "unsupported_island" and manufacturing_config.get("support_policy") == "strict_support_free":
            raise RuntimeError("strict_support_free geometry review required: floating_region")
        return _verified_report(time_s=95.0, grams=11.0)

    monkeypatch.setattr("studio.workstation.slice_artifact", fake_real_slice)
    report = run_harness(tmp_path / "real.json", budget=3, mode="smoke")
    assert report["statuses"]["slicer_run"] == "REAL_SLICER_VERIFIED"
    assert report["statuses"]["real_slicer_verified"] is True
    assert report["exit_code"] == 0


def test_procedural_fixtures_have_genuine_geometry(tmp_path: Path):
    rows = {r["name"]: r for r in build_fixtures(tmp_path)}

    bracket = trimesh.load(rows["functional_bracket"]["path"], force="mesh")
    assert bracket.is_watertight
    assert bracket.volume < float(np.prod(bracket.extents)) * 0.55

    enclosure = trimesh.load(rows["thin_wall_enclosure"]["path"], force="mesh")
    assert enclosure.is_watertight
    assert enclosure.volume < float(np.prod(enclosure.extents)) * 0.35

    bridge = trimesh.load(rows["bridge"]["path"], force="mesh")
    assert bridge.is_watertight
    assert bridge.volume < float(np.prod(bridge.extents)) * 0.55

    overhang = trimesh.load(rows["overhang"]["path"], force="mesh")
    assert overhang.is_watertight
    downward_sloped = [n for n in overhang.face_normals if -0.95 < n[2] < -0.15]
    assert len(downward_sloped) >= 16

    sup_req = trimesh.load(rows["support_required"]["path"], force="mesh")
    sup_free = trimesh.load(rows["support_free_corrected"]["path"], force="mesh")
    assert sup_free.is_watertight
    assert sup_free.volume > sup_req.volume * 1.15

    assert Path(rows["multi_part_assembly"]["path"]).is_file()
    assert all(Path(p).is_file() for p in rows["multi_part_assembly"]["parts"])
    assert Path(rows["mixed_plate"]["path"]).is_file()
    assert len(rows["mixed_plate"]["parts"]) == 3


def test_benchmark_nonnegative_regret_seed_variation_and_challengers():
    suite = run_track7a_suite(seeds=(0, 1), held_out=(100, 101), budgets=(3, 8, 18))
    for name, row in suite["families"].items():
        r7a = row["held_out_track7a_mean_regret_s"]
        r7 = row["held_out_track7_mean_regret_s"]
        if r7a is not None:
            assert r7a >= 0.0, f"Negative regret in {name}: {r7a}"
        if r7 is not None:
            assert r7 >= 0.0, f"Negative regret in {name}: {r7}"

    expected_optimizers = {
        "track6c_first_feasible",
        "track7_apms",
        "track7a_apms",
        "seeded_random",
        "coordinate",
        "maximin",
        "nsga2_challenger",
        "mixed_variable_bo",
    }
    assert set(suite["challenger_summary"].keys()) == expected_optimizers
    assert set(suite["budget_sweep"].keys()) == {"3", "8", "18"}

    cfg_pair = compile_configuration(_config(), {"layer_height_mm": 0.24, "infill_pattern": "cubic", "family": "pair", "name": "pair"})
    scores = [_score("interaction", cfg_pair, s)["time_s"] for s in (0, 1, 100, 101)]
    assert max(scores) - min(scores) > 10.0


def test_engine_never_calls_evaluate_post_search(tmp_path: Path, monkeypatch):
    calls = {"n": 0}

    def fake_slice(project, manufacturing_config=None, **kwargs):
        calls["n"] += 1
        return _verified_report(time_s=100.0 / float(manufacturing_config["layer_height_mm"]), grams=12.0)

    monkeypatch.setattr("studio.slicer.slice_artifact", fake_slice)
    brief = DesignBrief(description="cover", manufacturing_objective="fastest", manufacturing_effort="quick")
    config = _config(objective="fastest")
    plan = {"resolved_objective": "fastest", "geometry_analysis": {"blockers": [], "components": []}}
    selected, _comparisons, info = prepare_with_engine(
        tmp_path, brief, plan, [config], engine="apms", effort="quick", max_trials=3,
    )
    assert selected is not None
    assert calls["n"] <= 3
    assert info["budget"]["new_trials"] <= 3


def test_interrupt_and_resume_exact_equivalence(tmp_path: Path):
    proposals = propose_candidates(
        _config(),
        DesignBrief(description="cover", manufacturing_objective="fastest"),
        {"inferred": {"extents_mm": [40, 40, 20], "triangle_count": 12, "top_horizontal_area_mm2": 0}},
    )["proposals"]
    brief = DesignBrief(description="cover")
    budget = effort_budget("standard")
    full_evals: list[str] = []

    def evaluate_full(config):
        full_evals.append(config["configuration_fingerprint"])
        return _verified_report(time_s=100.0 / float(config["layer_height_mm"]))

    full = run_apms(
        proposals, evaluate_full, objective="fastest", budget=budget, brief=brief,
        features={"blockers": []}, project=tmp_path / "full", context_fingerprint="exact",
    )

    partial_root = tmp_path / "partial"
    partial_evals: list[str] = []

    def evaluate_stop(config):
        partial_evals.append(config["configuration_fingerprint"])
        if len(partial_evals) == 2:
            request_cancel(partial_root)
        return _verified_report(time_s=100.0 / float(config["layer_height_mm"]))

    stopped = run_apms(
        proposals, evaluate_stop, objective="fastest", budget=budget, brief=brief,
        features={"blockers": []}, project=partial_root, context_fingerprint="exact",
    )
    assert stopped["stopping_reason"] == "cancelled"
    journal = load_journal(partial_root, "exact")
    assert journal["search_state"]["new_trials"] == 2
    assert len(journal["pending"]) > 0
    assert all(isinstance(item, dict) and "phase" in item and "fingerprint" in item for item in journal["pending"])

    clear_cancel(partial_root)
    resumed_evals: list[str] = []

    def evaluate_resume(config):
        resumed_evals.append(config["configuration_fingerprint"])
        return _verified_report(time_s=100.0 / float(config["layer_height_mm"]))

    resumed = run_apms(
        proposals, evaluate_resume, objective="fastest", budget=budget, brief=brief,
        features={"blockers": []}, project=partial_root, context_fingerprint="exact",
    )
    assert resumed["selected"]["fingerprint"] == full["selected"]["fingerprint"]
    assert resumed["budget"]["new_trials"] == full["budget"]["new_trials"]
    assert partial_evals + resumed_evals == full_evals
