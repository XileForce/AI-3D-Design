"""Comparative benchmarks for Track 7A.

Development seeds are 0-4. Held-out seeds are 100-104. The search was not
adjusted against the held-out seeds. Synthetic regret is not a print result.
"""

from __future__ import annotations

import time
from typing import Any, Callable

from studio.intent import DesignBrief
from studio.optimizer.apms_track7 import run_track7_apms
from studio.optimizer.compiler import compile_configuration
from studio.optimizer.contract import effort_budget
from studio.optimizer.search import run_apms

SCENARIOS = (
    "separable",
    "interaction",
    "dominated_pair",
    "categorical_infill",
    "conditional",
    "narrow_feasible",
    "invalid",
    "pareto",
    "near_tie",
    "unknown_evidence",
    "ironing",
    "orientation_support",
    "walls_infill",
    "multi_plate",
    "variable_cost",
    "cache_constraint",
    "cancel_recovery",
    "none_feasible",
    "baseline_optimal",
    "large_space",
)


def _base() -> dict[str, Any]:
    return {
        "material": "pla", "nozzle_mm": 0.4, "layer_height_mm": 0.20, "wall_loops": 4,
        "top_shell_layers": 5, "bottom_shell_layers": 4, "infill_density_pct": 20,
        "infill_pattern": "gyroid", "seam_position": "aligned", "brim_type": "auto_brim",
        "support_strategy": "none", "supports": False, "support_policy": "automatic",
        "objective": "fastest", "locked_structural": {"min_wall_loops": 3},
        "advanced_settings": {"overrides": {"ironing_type": "no ironing", "enable_wrapping_detection": "1", "interlocking_beam": "0", "wall_generator": "classic"}},
        "process_settings": [], "family": "baseline", "name": "baseline",
    }


def _compile(updates: dict[str, Any], family: str) -> dict[str, Any]:
    config = compile_configuration(_base(), {**updates, "family": family, "name": family})
    config["baseline_shell_thickness_mm"] = dict(config["shell_thickness_mm"])
    return config


def _proposals() -> list[dict[str, Any]]:
    baseline = _compile({}, "baseline")
    rows = [baseline]
    for layer in (0.12, 0.16, 0.24):
        rows.append(_compile({"layer_height_mm": layer}, "layer_height_mm"))
    for infill in (10, 30):
        rows.append(_compile({"infill_density_pct": infill}, "infill_density_pct"))
    for pattern in ("cubic", "grid"):
        rows.append(_compile({"infill_pattern": pattern}, "infill_pattern"))
    for walls in (3, 5):
        rows.append(_compile({"wall_loops": walls}, "wall_loops"))
    rows.append(_compile({"ironing_type": "topmost"}, "ironing_type"))
    rows.append(_compile({"wall_generator": "arachne"}, "wall_generator"))
    return rows


def _score(scenario: str, config: dict[str, Any], seed: int) -> dict[str, Any]:
    layer = float(config["layer_height_mm"])
    infill = int(config["infill_density_pct"])
    walls = int(config["wall_loops"])
    pattern = str(config["infill_pattern"])
    ironing = str(((config.get("advanced_settings") or {}).get("overrides") or {}).get("ironing_type"))
    shift = (seed % 7) * 0.01
    time_s = 40.0 / layer + 0.3 * infill + walls + shift
    mass = 8 + 0.15 * infill + 0.4 * walls
    feasible = walls >= 3
    failed = False
    if scenario == "interaction" or scenario == "dominated_pair":
        time_s = 80.0 + abs(layer - 0.24) * 200 + (0 if pattern == "cubic" else 30) + shift
        if scenario == "dominated_pair":
            only_layer = pattern != "cubic"
            only_pattern = abs(layer - 0.20) < 1e-6
            if only_layer or only_pattern:
                time_s += 25
            if pattern == "cubic" and abs(layer - 0.24) < 1e-6:
                time_s = 30 + shift
    elif scenario == "narrow_feasible":
        feasible = walls == 4 and abs(layer - 0.16) < 1e-6
    elif scenario == "invalid":
        failed = walls == 5
    elif scenario == "none_feasible":
        feasible = False
    elif scenario == "baseline_optimal":
        time_s = 10 + abs(layer - 0.20) * 100 + abs(infill - 20) + shift
    elif scenario == "ironing":
        if ironing == "no ironing":
            time_s -= 5
        mass += 0.2 if ironing != "no ironing" else 0
    elif scenario == "unknown_evidence":
        return {"time_s": None, "material_g": mass, "feasible": False, "failed": False, "unknown": True}
    if scenario == "near_tie":
        time_s = 50 + shift
    return {"time_s": time_s, "material_g": mass, "feasible": feasible and not failed, "failed": failed, "unknown": False}


def _evaluate(scenario: str, seed: int) -> Callable[[dict[str, Any]], dict[str, Any]]:
    def evaluate(config: dict[str, Any]) -> dict[str, Any]:
        outcome = _score(scenario, config, seed)
        if outcome["unknown"]:
            return {"verified": False, "stats": {}, "applied_settings": None, "toolpath_inspection": None}
        return {
            "verified": bool(outcome["feasible"] and not outcome["failed"]),
            "stats": {"prediction_seconds": outcome["time_s"], "filament_grams": outcome["material_g"]},
            "applied_settings": {"ok": True, "missing": [], "mismatches": []},
            "toolpath_inspection": {"support_extrusion_segments": 0},
            "eval_seconds": 0.0,
        }
    return evaluate


def _selected_time(result: dict[str, Any]) -> float | None:
    selected = result.get("selected") or {}
    value = ((selected.get("objectives") or {}).get("time_s") or {}).get("value")
    return None if value is None else float(value)


def _optimum(scenario: str, seed: int, proposals: list[dict[str, Any]]) -> float | None:
    values = []
    for config in proposals:
        outcome = _score(scenario, config, seed)
        if outcome["feasible"] and not outcome["failed"] and outcome["time_s"] is not None:
            values.append(outcome["time_s"])
    # Also score the known dominated pair explicitly.
    pair = _compile({"layer_height_mm": 0.24, "infill_pattern": "cubic"}, "interaction")
    outcome = _score(scenario, pair, seed)
    if outcome["feasible"] and not outcome["failed"] and outcome["time_s"] is not None:
        values.append(outcome["time_s"])
    return min(values) if values else None


def run_track7a_suite(*, seeds: tuple[int, ...] = (0, 1, 2), held_out: tuple[int, ...] = (100, 101), budget_name: str = "standard") -> dict[str, Any]:
    proposals = _proposals()
    brief = DesignBrief(description="benchmark bracket")
    budget = effort_budget(budget_name)
    started = time.perf_counter()
    families = {}
    for scenario in SCENARIOS:
        rows = []
        for seed in list(seeds) + list(held_out):
            optimum = _optimum(scenario, seed, proposals)
            current = run_apms(proposals, _evaluate(scenario, seed), objective="fastest", budget=budget, brief=brief, features={"blockers": []})
            previous = run_track7_apms(proposals, _evaluate(scenario, seed), objective="fastest", budget=budget, brief=brief, features={"blockers": []})
            rows.append({
                "seed": seed,
                "held_out": seed in held_out,
                "optimum_s": optimum,
                "track7a_s": _selected_time(current),
                "track7_s": _selected_time(previous),
                "track7a_regret_s": None if optimum is None or _selected_time(current) is None else _selected_time(current) - optimum,
                "track7_regret_s": None if optimum is None or _selected_time(previous) is None else _selected_time(previous) - optimum,
                "track7a_verified": bool((current.get("selected") or {}).get("verified")),
                "incorrect_acceptance": bool((current.get("selected") or {}).get("verified")) and optimum is None,
            })
        held = [row for row in rows if row["held_out"] and row["track7a_regret_s"] is not None and row["track7_regret_s"] is not None]
        families[scenario] = {
            "runs": rows,
            "held_out_track7a_mean_regret_s": None if not held else sum(row["track7a_regret_s"] for row in held) / len(held),
            "held_out_track7_mean_regret_s": None if not held else sum(row["track7_regret_s"] for row in held) / len(held),
        }
    comparable = [name for name, row in families.items() if row["held_out_track7a_mean_regret_s"] is not None and row["held_out_track7_mean_regret_s"] is not None]
    improved = [name for name in comparable if families[name]["held_out_track7a_mean_regret_s"] < families[name]["held_out_track7_mean_regret_s"] - 1e-6]
    return {
        "scenarios": len(SCENARIOS),
        "wall_clock_s": round(time.perf_counter() - started, 4),
        "improved_held_out_scenarios": improved,
        "comparable_scenarios": comparable,
        "families": {name: {key: value for key, value in row.items() if key != "runs"} for name, row in families.items()},
        "physical_manufacturing_claim": False,
        "reference": "Per-scenario minimum over the enumerated single-parameter pool plus the 0.24 mm cubic pair.",
    }
