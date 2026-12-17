"""Comparative benchmarks for Track 7A / 7A.1.

Development seeds are 0-4. Held-out seeds are 100-104. The search was not
adjusted against the held-out seeds. Synthetic regret is not a print result.
Optimum is computed over the exact finite Cartesian product of the active
parameter space so regret is strictly >= 0.
"""

from __future__ import annotations

import itertools
import time
from functools import lru_cache
from typing import Any, Callable

import numpy as np

from studio.intent import DesignBrief
from studio.optimizer.apms_track7 import run_track7_apms
from studio.optimizer.challengers import (
    run_coordinate,
    run_legacy,
    run_mixed_bo,
    run_nsga2,
    run_random,
)
from studio.optimizer.compiler import compile_configuration
from studio.optimizer.contract import effort_budget, fingerprint
from studio.optimizer.search import _maximin, run_apms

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

DOMAINS: dict[str, list[Any]] = {
    "layer_height_mm": [0.12, 0.16, 0.20, 0.24],
    "infill_density_pct": [10, 20, 30],
    "infill_pattern": ["gyroid", "cubic", "grid"],
    "wall_loops": [3, 4, 5],
    "ironing_type": ["no ironing", "topmost"],
    "wall_generator": ["classic", "arachne"],
}


def _base() -> dict[str, Any]:
    return {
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
        "locked_structural": {"min_wall_loops": 3},
        "advanced_settings": {
            "overrides": {
                "ironing_type": "no ironing",
                "enable_wrapping_detection": "1",
                "interlocking_beam": "0",
                "wall_generator": "classic",
            }
        },
        "process_settings": [],
        "family": "baseline",
        "name": "baseline",
    }


def _compile(updates: dict[str, Any], family: str) -> dict[str, Any]:
    config = compile_configuration(_base(), {**updates, "family": family, "name": family})
    config["baseline_shell_thickness_mm"] = dict(config["shell_thickness_mm"])
    overrides = (config.get("advanced_settings") or {}).get("overrides") or {}
    config.setdefault("ironing_type", overrides.get("ironing_type", "no ironing"))
    config.setdefault("wall_generator", overrides.get("wall_generator", "classic"))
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


@lru_cache(maxsize=1)
def _full_grid() -> tuple[dict[str, Any], ...]:
    """Exact finite Cartesian product of the active benchmark parameter space (432 configs)."""
    keys = list(DOMAINS.keys())
    rows: list[dict[str, Any]] = []
    for combo in itertools.product(*(DOMAINS[k] for k in keys)):
        updates = dict(zip(keys, combo))
        cfg = _compile(updates, "grid")
        cfg["fingerprint"] = cfg["configuration_fingerprint"]
        rows.append(cfg)
    return tuple(rows)


def _seed_landscape(seed: int) -> dict[str, Any]:
    """Deterministic per-seed landscape parameters so held-out seeds vary structure, not a constant shift."""
    rng = np.random.default_rng(int(seed) + 17)
    target_layer = float(rng.choice([0.16, 0.24]))
    target_pattern = str(rng.choice(["cubic", "grid"]))
    target_infill = int(rng.choice([10, 30]))
    target_walls = int(rng.choice([3, 4]))
    layer_scale = float(rng.uniform(32.0, 52.0))
    infill_weight = float(rng.uniform(0.25, 0.55))
    wall_weight = float(rng.uniform(0.8, 2.2))
    pair_bonus = float(rng.uniform(35.0, 65.0))
    return {
        "target_layer": target_layer,
        "target_pattern": target_pattern,
        "target_infill": target_infill,
        "target_walls": target_walls,
        "layer_scale": layer_scale,
        "infill_weight": infill_weight,
        "wall_weight": wall_weight,
        "pair_bonus": pair_bonus,
    }


def _score(scenario: str, config: dict[str, Any], seed: int) -> dict[str, Any]:
    layer = float(config["layer_height_mm"])
    infill = int(config["infill_density_pct"])
    walls = int(config["wall_loops"])
    pattern = str(config["infill_pattern"])
    overrides = (config.get("advanced_settings") or {}).get("overrides") or {}
    ironing = str(overrides.get("ironing_type", config.get("ironing_type", "no ironing")))
    wall_gen = str(overrides.get("wall_generator", config.get("wall_generator", "classic")))
    land = _seed_landscape(seed)

    time_s = land["layer_scale"] / layer + land["infill_weight"] * infill + land["wall_weight"] * walls
    mass = 8.0 + 0.15 * infill + 0.4 * walls
    feasible = walls >= 3
    failed = False

    if scenario in {"interaction", "dominated_pair"}:
        # Both layer and pattern interact; seed varies the optimal pair & penalty weights.
        t_layer = 0.24 if scenario == "dominated_pair" and seed in {0, 100} else land["target_layer"]
        t_pattern = "cubic" if scenario == "dominated_pair" and seed in {0, 100} else land["target_pattern"]
        time_s = 80.0 + abs(layer - t_layer) * 200.0 + (0.0 if pattern == t_pattern else 30.0) + 0.1 * infill
        if scenario == "dominated_pair":
            only_layer = abs(layer - t_layer) < 1e-6 and pattern != t_pattern
            only_pattern = pattern == t_pattern and abs(layer - t_layer) >= 1e-6
            if only_layer or only_pattern:
                time_s += 25.0
            if pattern == t_pattern and abs(layer - t_layer) < 1e-6:
                time_s = 30.0 + 0.05 * infill
    elif scenario == "categorical_infill":
        time_s += 0.0 if pattern == land["target_pattern"] else 18.0
    elif scenario == "walls_infill":
        time_s += 22.0 if (walls == land["target_walls"] and infill == land["target_infill"]) else 40.0
    elif scenario == "narrow_feasible":
        feasible = walls == land["target_walls"] and abs(layer - land["target_layer"]) < 1e-6
    elif scenario == "invalid":
        failed = walls == 5
    elif scenario == "none_feasible":
        feasible = False
    elif scenario == "baseline_optimal":
        time_s = 10.0 + abs(layer - 0.20) * 120.0 + abs(infill - 20) * 0.8 + abs(walls - 4) * 3.0 + (0.0 if pattern == "gyroid" else 6.0) + (0.0 if ironing == "no ironing" else 4.0) + (0.0 if wall_gen == "classic" else 3.0)
    elif scenario == "ironing":
        if ironing == "no ironing":
            time_s -= 5.0
        mass += 0.2 if ironing != "no ironing" else 0.0
    elif scenario == "variable_cost":
        time_s += (8.0 if wall_gen == "arachne" else 0.0) + (0.15 * infill if pattern == "gyroid" else 0.0)
    elif scenario == "large_space":
        if abs(layer - land["target_layer"]) < 1e-6 and pattern == land["target_pattern"] and wall_gen == "arachne":
            time_s -= land["pair_bonus"] * 0.4
    elif scenario == "unknown_evidence":
        return {"time_s": None, "material_g": mass, "feasible": False, "failed": False, "unknown": True}

    if scenario == "near_tie":
        time_s = 50.0 + 0.01 * walls

    return {
        "time_s": float(time_s),
        "material_g": float(mass),
        "feasible": bool(feasible and not failed),
        "failed": bool(failed),
        "unknown": False,
    }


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


REGRET_TOLERANCE = 1e-6


def _compute_regret(value: float | None, optimum: float | None, *, context: str) -> float | None:
    """Compute non-negative regret; fail loudly on materially negative regret."""
    if value is None or optimum is None:
        return None
    diff = float(value) - float(optimum)
    if diff < -REGRET_TOLERANCE:
        raise ValueError(f"Benchmark integrity failure ({context}): negative regret {diff:.6g} < -{REGRET_TOLERANCE}")
    return 0.0 if diff < 0.0 else diff


def _selected_time(result: dict[str, Any]) -> float | None:
    selected = result.get("selected") or {}
    value = ((selected.get("objectives") or {}).get("time_s") or {}).get("value")
    return None if value is None else float(value)


def _optimum(scenario: str, seed: int, proposals: list[dict[str, Any]] | None = None) -> float | None:
    """Exact minimum over the full finite Cartesian product (plus any explicit proposals)."""
    values: list[float] = []
    for config in list(_full_grid()) + list(proposals or []):
        outcome = _score(scenario, config, seed)
        if outcome["feasible"] and not outcome["failed"] and outcome["time_s"] is not None:
            values.append(float(outcome["time_s"]))
    return min(values) if values else None


class _ScenarioProblem:
    """Adapter exposing a scenario/seed landscape to the challenger optimizers."""

    def __init__(self, scenario: str, seed: int) -> None:
        self.scenario = scenario
        self.seed = seed
        self.parameter_names = list(DOMAINS.keys())
        self._grid = [dict(row) for row in _full_grid()]

    def kind(self, name: str) -> str:
        return "categorical" if name in {"infill_pattern", "ironing_type", "wall_generator"} else "numeric"

    def domain(self, name: str) -> list[Any]:
        return list(DOMAINS[name])

    def baseline(self) -> dict[str, Any]:
        row = _compile({}, "baseline")
        row["fingerprint"] = row["configuration_fingerprint"]
        return row

    def applicable(self, candidate: dict[str, Any]) -> bool:
        return True

    def grid(self) -> list[dict[str, Any]]:
        return self._grid

    def legacy_order(self) -> list[dict[str, Any]]:
        first = self.baseline()
        second = _compile({"layer_height_mm": 0.16}, "legacy")
        second["fingerprint"] = second["configuration_fingerprint"]
        return [first, second]

    def rejected(self, candidate: dict[str, Any], reason: str) -> dict[str, Any]:
        return {
            "fingerprint": candidate.get("fingerprint") or fingerprint(candidate),
            "feasible": False,
            "failed": False,
            "invalid": True,
            "reason": reason,
            "time_s": None,
            "material_g": None,
            "eval_seconds": 0.0,
        }

    def evaluate(self, candidate: dict[str, Any]) -> dict[str, Any]:
        # Compile if mutated by a challenger (e.g. coordinate/nsga2/bo)
        cfg = candidate if candidate.get("configuration_fingerprint") and "advanced_settings" in candidate else _compile(
            {k: candidate[k] for k in DOMAINS if k in candidate},
            "challenger",
        )
        outcome = _score(self.scenario, cfg, self.seed)
        return {
            "fingerprint": cfg["configuration_fingerprint"],
            "candidate": {k: cfg.get(k) for k in ("layer_height_mm", "wall_loops", "infill_density_pct", "infill_pattern")},
            "feasible": outcome["feasible"],
            "failed": outcome["failed"],
            "invalid": False,
            "time_s": outcome["time_s"],
            "material_g": outcome["material_g"],
            "eval_seconds": 0.0,
        }


def _run_maximin_challenger(problem: _ScenarioProblem, budget: int) -> dict[str, Any]:
    started = time.perf_counter()
    base = problem.baseline()
    chosen = _maximin(problem.grid(), [base], DOMAINS, max(0, budget - 1))
    rows = [problem.evaluate(base)]
    for cand in chosen[: max(0, budget - 1)]:
        rows.append(problem.evaluate(cand))
    return {
        "optimizer": "maximin",
        "evaluations": len(rows),
        "feasible": sum(1 for r in rows if r.get("feasible") and not r.get("failed")),
        "rows": rows,
        "elapsed_s": time.perf_counter() - started,
    }


def _challenger_best_time(result: dict[str, Any]) -> float | None:
    times = [
        float(r["time_s"])
        for r in (result.get("rows") or [])
        if r.get("feasible") and not r.get("failed") and r.get("time_s") is not None
    ]
    return min(times) if times else None


def run_track7a_suite(
    *,
    seeds: tuple[int, ...] = (0, 1, 2),
    held_out: tuple[int, ...] = (100, 101),
    budget_name: str = "standard",
    include_challengers: bool = True,
    budgets: tuple[int, ...] | None = None,
) -> dict[str, Any]:
    proposals = _proposals()
    brief = DesignBrief(description="benchmark bracket")
    budget = effort_budget(budget_name)
    started = time.perf_counter()
    families: dict[str, Any] = {}
    challenger_regrets: dict[str, list[float]] = {
        "track6c_first_feasible": [],
        "track7_apms": [],
        "track7a_apms": [],
        "seeded_random": [],
        "coordinate": [],
        "maximin": [],
        "nsga2_challenger": [],
        "mixed_variable_bo": [],
    }

    for scenario in SCENARIOS:
        rows = []
        for seed in list(seeds) + list(held_out):
            optimum = _optimum(scenario, seed, proposals)
            current = run_apms(proposals, _evaluate(scenario, seed), objective="fastest", budget=budget, brief=brief, features={"blockers": []})
            previous = run_track7_apms(proposals, _evaluate(scenario, seed), objective="fastest", budget=budget, brief=brief, features={"blockers": []})
            t7a = _selected_time(current)
            t7 = _selected_time(previous)
            r7a = _compute_regret(t7a, optimum, context=f"{scenario}:seed={seed}:track7a")
            r7 = _compute_regret(t7, optimum, context=f"{scenario}:seed={seed}:track7")
            row_entry: dict[str, Any] = {
                "seed": seed,
                "held_out": seed in held_out,
                "optimum_s": optimum,
                "track7a_s": t7a,
                "track7_s": t7,
                "track7a_regret_s": r7a,
                "track7_regret_s": r7,
                "track7a_verified": bool((current.get("selected") or {}).get("verified")),
                "incorrect_acceptance": bool((current.get("selected") or {}).get("verified")) and optimum is None,
            }
            if include_challengers and seed in held_out:
                prob = _ScenarioProblem(scenario, seed)
                b_trials = int(budget["max_trials"])
                c_res = {
                    "track6c_first_feasible": _challenger_best_time(run_legacy(prob, b_trials)),
                    "track7_apms": t7,
                    "track7a_apms": t7a,
                    "seeded_random": _challenger_best_time(run_random(prob, b_trials, seed)),
                    "coordinate": _challenger_best_time(run_coordinate(prob, b_trials)),
                    "maximin": _challenger_best_time(_run_maximin_challenger(prob, b_trials)),
                    "nsga2_challenger": _challenger_best_time(run_nsga2(prob, b_trials, seed)),
                    "mixed_variable_bo": _challenger_best_time(run_mixed_bo(prob, b_trials, seed)),
                }
                row_entry["challengers_s"] = c_res
                if optimum is not None:
                    for opt_name, val in c_res.items():
                        if val is not None:
                            reg = _compute_regret(val, optimum, context=f"{scenario}:seed={seed}:{opt_name}")
                            if reg is not None:
                                challenger_regrets[opt_name].append(reg)
            rows.append(row_entry)

        held = [row for row in rows if row["held_out"] and row["track7a_regret_s"] is not None and row["track7_regret_s"] is not None]
        families[scenario] = {
            "runs": rows,
            "held_out_track7a_mean_regret_s": None if not held else sum(row["track7a_regret_s"] for row in held) / len(held),
            "held_out_track7_mean_regret_s": None if not held else sum(row["track7_regret_s"] for row in held) / len(held),
        }

    comparable = [name for name, row in families.items() if row["held_out_track7a_mean_regret_s"] is not None and row["held_out_track7_mean_regret_s"] is not None]
    improved = [name for name in comparable if families[name]["held_out_track7a_mean_regret_s"] < families[name]["held_out_track7_mean_regret_s"] - 1e-6]

    budget_sweep: dict[str, Any] = {}
    if budgets:
        for b_count in budgets:
            b_cfg = effort_budget(budget_name, max_trials=int(b_count))
            regrets_7a: list[float] = []
            for scenario in ("separable", "interaction", "dominated_pair", "walls_infill", "large_space"):
                for seed in held_out:
                    opt = _optimum(scenario, seed, proposals)
                    res = run_apms(proposals, _evaluate(scenario, seed), objective="fastest", budget=b_cfg, brief=brief, features={"blockers": []})
                    val = _selected_time(res)
                    if opt is not None and val is not None:
                        reg = _compute_regret(val, opt, context=f"sweep:{scenario}:seed={seed}:budget={b_count}")
                        if reg is not None:
                            regrets_7a.append(reg)
            budget_sweep[str(b_count)] = {
                "mean_regret_s": None if not regrets_7a else round(sum(regrets_7a) / len(regrets_7a), 4),
                "samples": len(regrets_7a),
            }

    return {
        "scenarios": len(SCENARIOS),
        "wall_clock_s": round(time.perf_counter() - started, 4),
        "improved_held_out_scenarios": improved,
        "comparable_scenarios": comparable,
        "families": {name: {key: value for key, value in row.items() if key != "runs"} for name, row in families.items()},
        "challenger_summary": {
            name: {
                "held_out_mean_regret_s": None if not vals else round(sum(vals) / len(vals), 4),
                "feasible_count": len(vals),
            }
            for name, vals in challenger_regrets.items()
        },
        "budget_sweep": budget_sweep,
        "physical_manufacturing_claim": False,
        "reference": "Exact global minimum over the 432-configuration Cartesian product of active benchmark parameters.",
    }
