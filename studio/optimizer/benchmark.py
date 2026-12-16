"""Synthetic manufacturing problems for optimizer comparison.

A better synthetic score is not evidence of a better physical print.
Reference point for hypervolume is fixed at (500 seconds, 500 grams).
"""

from __future__ import annotations

import time
from typing import Any

from studio.intent import DesignBrief
from studio.optimizer.challengers import pareto_points, run_coordinate, run_exhaustive, run_legacy, run_mixed_bo, run_nsga2, run_random
from studio.optimizer.contract import effort_budget, fingerprint
from studio.optimizer.search import run_apms

REFERENCE = (500.0, 500.0)
SEEDS = (1, 2, 3, 4, 5)


class SyntheticProblem:
    def __init__(self, family: str) -> None:
        self.family = family
        self.scale = 20.0 if family == "A" else 400.0
        self.parameter_names = ["layer_height_mm", "wall_loops", "infill_density_pct", "infill_pattern", "support"]
        self._domains = {
            "layer_height_mm": [0.12, 0.20, 0.24],
            "wall_loops": [3, 4, 5],
            "infill_density_pct": [10, 20, 30],
            "infill_pattern": ["gyroid", "cubic"],
            "support": ["off", "on"],
        }

    def kind(self, name: str) -> str:
        return "categorical" if name in {"infill_pattern", "support"} else "numeric"

    def domain(self, name: str) -> list[Any]:
        return list(self._domains[name])

    def baseline(self) -> dict[str, Any]:
        return {
            "layer_height_mm": 0.20,
            "wall_loops": 4,
            "infill_density_pct": 20,
            "infill_pattern": "gyroid",
            "support": "off",
            "support_density": None,
        }

    def applicable(self, candidate: dict[str, Any]) -> bool:
        if candidate.get("support") != "on" and candidate.get("support_density") not in (None, 0):
            return False
        return True

    def grid(self) -> list[dict[str, Any]]:
        rows = []
        for layer in self.domain("layer_height_mm"):
            for walls in self.domain("wall_loops"):
                for infill in self.domain("infill_density_pct"):
                    for pattern in self.domain("infill_pattern"):
                        for support in self.domain("support"):
                            candidate = {
                                "layer_height_mm": layer,
                                "wall_loops": walls,
                                "infill_density_pct": infill,
                                "infill_pattern": pattern,
                                "support": support,
                                "support_density": 20 if support == "on" else None,
                            }
                            candidate["fingerprint"] = fingerprint(candidate)
                            rows.append(candidate)
        # An inactive conditional setting, counted as invalid when an optimizer proposes it.
        inactive = dict(self.baseline())
        inactive["support_density"] = 30
        inactive["fingerprint"] = fingerprint(inactive)
        rows.append(inactive)
        return rows

    def legacy_order(self) -> list[dict[str, Any]]:
        first = self.baseline()
        first["fingerprint"] = fingerprint(first)
        slower = dict(first)
        slower["layer_height_mm"] = 0.12
        slower["fingerprint"] = fingerprint(slower)
        return [first, slower]

    def known_optimum(self) -> dict[str, Any]:
        feasible = [self.evaluate(row) for row in self.grid() if self.applicable(row)]
        feasible = [row for row in feasible if row.get("feasible") and not row.get("failed")]
        return min(feasible, key=lambda row: row["time_s"])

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
        started = time.perf_counter()
        identity = {key: candidate.get(key) for key in ("layer_height_mm", "wall_loops", "infill_density_pct", "infill_pattern", "support", "support_density")}
        if not self.applicable(candidate):
            row = self.rejected(candidate, "support density is inactive while supports are off")
            row["eval_seconds"] = time.perf_counter() - started
            return row
        failed = candidate["infill_density_pct"] == 30 and candidate["infill_pattern"] == "cubic"
        layer = float(candidate["layer_height_mm"])
        if self.family == "A":
            time_s = self.scale / layer + 2 * candidate["wall_loops"] + 0.4 * candidate["infill_density_pct"]
        else:
            time_s = self.scale * layer + 2 * candidate["wall_loops"] + 0.4 * candidate["infill_density_pct"]
        if layer == 0.12 and candidate["wall_loops"] == 5:
            time_s += 80.0
        if candidate["support"] == "on":
            time_s += 40.0
        if candidate["infill_pattern"] == "gyroid":
            time_s += 3.0
        material = 8.0 + 0.2 * candidate["infill_density_pct"] + 0.5 * candidate["wall_loops"]
        if candidate["support"] == "on":
            material += 4.0
        feasible = candidate["wall_loops"] >= 4
        return {
            "fingerprint": candidate.get("fingerprint") or fingerprint(identity),
            "candidate": identity,
            "feasible": feasible and not failed,
            "failed": failed,
            "invalid": False,
            "time_s": None if failed else time_s,
            "material_g": None if failed else material,
            "stair_mm": None if failed else layer * 12.0,
            "eval_seconds": time.perf_counter() - started,
            "evidence_class": "slicer_derived",
        }


def hypervolume(rows: list[dict[str, Any]], reference: tuple[float, float] = REFERENCE) -> float:
    points = []
    for row in pareto_points(rows):
        source = row["source"]
        points.append((float(source["time_s"]), float(source["material_g"])))
    points = [point for point in points if point[0] < reference[0] and point[1] < reference[1]]
    points.sort(key=lambda point: point[0])
    area = 0.0
    best_mass = reference[1]
    for time_s, mass in points:
        if mass < best_mass:
            area += (reference[0] - time_s) * (best_mass - mass)
            best_mass = mass
    return area


def _apms_result(problem: SyntheticProblem, budget: int) -> dict[str, Any]:
    from studio.optimizer.compiler import configuration_fingerprint

    baseline = problem.baseline()
    config = {
        "material": "pla",
        "nozzle_mm": 0.4,
        "layer_height_mm": baseline["layer_height_mm"],
        "wall_loops": baseline["wall_loops"],
        "top_shell_layers": 6,
        "bottom_shell_layers": 5,
        "infill_density_pct": baseline["infill_density_pct"],
        "infill_pattern": baseline["infill_pattern"],
        "seam_position": "aligned",
        "brim_type": "auto_brim",
        "support_strategy": "none",
        "supports": False,
        "support_policy": "automatic",
        "objective": "fastest",
        "locked_structural": {"min_wall_loops": 4, "min_infill_density_pct": 10},
        "advanced_settings": {"overrides": {"ironing_type": "no ironing", "enable_wrapping_detection": "1", "interlocking_beam": "0", "wall_generator": "classic"}},
        "process_settings": [],
        "name": "baseline",
        "family": "baseline",
    }
    proposals = []
    seed = dict(config)
    seed["configuration_fingerprint"] = configuration_fingerprint(seed)
    seed["baseline_shell_thickness_mm"] = {"top": 1.2, "bottom": 1.0}
    proposals.append(seed)
    for name in ("layer_height_mm", "infill_density_pct", "wall_loops", "infill_pattern"):
        current = baseline[name]
        domain = problem.domain(name)
        index = domain.index(current)
        for step, label in ((-1, "down"), (1, "up")):
            neighbor = index + step
            if neighbor < 0 or neighbor >= len(domain):
                continue
            trial = dict(seed)
            trial[name] = domain[neighbor]
            trial["family"] = f"{name}_{label}"
            trial["name"] = trial["family"]
            trial["configuration_fingerprint"] = configuration_fingerprint(trial)
            proposals.append(trial)
    weak = dict(seed)
    weak["wall_loops"] = 3
    weak["family"] = "wall_loops_down"
    weak["name"] = "walls_below_floor"
    weak["configuration_fingerprint"] = configuration_fingerprint(weak)
    proposals.append(weak)
    brief = DesignBrief(description="synthetic bracket", manufacturing_objective="fastest")

    def evaluate(candidate: dict[str, Any]) -> dict[str, Any]:
        mapped = dict(baseline)
        mapped.update({
            "layer_height_mm": candidate["layer_height_mm"],
            "wall_loops": candidate["wall_loops"],
            "infill_density_pct": candidate["infill_density_pct"],
            "infill_pattern": candidate["infill_pattern"],
        })
        outcome = problem.evaluate(mapped)
        return {
            "verified": bool(outcome.get("feasible") and not outcome.get("failed")),
            "stats": {"prediction_seconds": outcome.get("time_s"), "filament_grams": outcome.get("material_g")},
            "toolpath_inspection": {"support_extrusion_segments": 0},
            "applied_settings": {"ok": True, "missing": [], "mismatches": []},
            "eval_seconds": outcome.get("eval_seconds"),
            "fidelity": "verified" if outcome.get("feasible") else "failed",
        }

    started = time.perf_counter()
    result = run_apms(
        proposals, evaluate, objective="fastest", budget=effort_budget("standard", max_trials=budget, max_seconds=30),
        brief=brief, features={"blockers": []},
    )
    rows = []
    for row in result["alternatives"]:
        if row.get("fidelity") == "screen":
            rows.append({"fingerprint": row["fingerprint"], "feasible": False, "failed": False, "invalid": True, "time_s": None, "material_g": None, "eval_seconds": 0.0})
            continue
        objectives = row.get("objectives") or {}
        rows.append({
            "fingerprint": row["fingerprint"],
            "feasible": bool(row.get("verified")),
            "failed": not row.get("verified") and row.get("error") is None and row.get("fidelity") != "screen",
            "invalid": False,
            "time_s": (objectives.get("time_s") or {}).get("value"),
            "material_g": (objectives.get("material_g") or {}).get("value"),
            "eval_seconds": row.get("eval_seconds") or 0.0,
        })
    selected = result.get("selected") or {}
    selected_time = ((selected.get("objectives") or {}).get("time_s") or {}).get("value")
    return {
        "optimizer": "apms",
        "evaluations": result["budget"]["new_trials"],
        "feasible": sum(1 for row in rows if row.get("feasible")),
        "failed": sum(1 for row in rows if row.get("failed")),
        "invalid": sum(1 for row in rows if row.get("invalid")),
        "unique": len({row["fingerprint"] for row in rows}),
        "elapsed_s": time.perf_counter() - started,
        "overhead_s": max(0.0, time.perf_counter() - started - sum(row.get("eval_seconds") or 0 for row in rows)),
        "rows": rows,
        "selected_time_s": selected_time,
        "stopping_reason": result["stopping_reason"],
        "optimality": "not_claimed",
    }


def _selected_time(result: dict[str, Any]) -> float | None:
    if result.get("selected_time_s") is not None:
        return float(result["selected_time_s"])
    feasible = [row for row in result["rows"] if row.get("feasible") and row.get("time_s") is not None]
    if result["optimizer"] == "track6c_first_feasible":
        return None if not feasible else float(feasible[0]["time_s"])
    if not feasible:
        return None
    return float(min(row["time_s"] for row in feasible))


def run_benchmark_suite(budget: int = 8) -> dict[str, Any]:
    families = {}
    for family in ("A", "B"):
        problem = SyntheticProblem(family)
        optimum = problem.known_optimum()
        runs = {
            "track6c_first_feasible": run_legacy(problem, budget),
            "exhaustive_capped": run_exhaustive(problem, budget),
            "coordinate": run_coordinate(problem, budget),
            "apms": _apms_result(problem, budget),
        }
        seeded = {"seeded_random": [], "nsga2_challenger": [], "mixed_variable_bo": []}
        for seed in SEEDS:
            seeded["seeded_random"].append(run_random(problem, budget, seed))
            seeded["nsga2_challenger"].append(run_nsga2(problem, budget, seed))
            seeded["mixed_variable_bo"].append(run_mixed_bo(problem, budget, seed))
        summary = {}
        for name, result in runs.items():
            selected = _selected_time(result)
            summary[name] = _summarize(result, selected, optimum)
        for name, results in seeded.items():
            selected_values = [value for value in (_selected_time(result) for result in results) if value is not None]
            summary[name] = {
                "runs": len(results),
                "mean_selected_time_s": sum(selected_values) / len(selected_values) if selected_values else None,
                "mean_regret_s": None if not selected_values else sum(value - optimum["time_s"] for value in selected_values) / len(selected_values),
                "mean_hypervolume": sum(hypervolume(result["rows"]) for result in results) / len(results),
                "mean_overhead_s": sum(result["overhead_s"] for result in results) / len(results),
                "mean_feasible_rate": sum(result["feasible"] / max(1, result["evaluations"]) for result in results) / len(results),
            }
        families[family] = {
            "known_optimum_time_s": optimum["time_s"],
            "known_optimum": optimum["candidate"],
            "summary": summary,
            "held_out": family == "B",
        }
    apms_better = all(
        families[name]["summary"]["apms"]["regret_s"] < families[name]["summary"]["track6c_first_feasible"]["regret_s"]
        for name in ("A", "B")
    )
    return {
        "reference_point": {"time_s": REFERENCE[0], "material_g": REFERENCE[1]},
        "budget": budget,
        "seeds": list(SEEDS),
        "families": families,
        "apms_beats_legacy_on_held_out_families": apms_better,
        "physical_manufacturing_claim": False,
        "note": "Synthetic regret is not a physical print result. qNEHVI was not run. The Bayesian row is a NumPy one-hot surrogate.",
    }


def _summarize(result: dict[str, Any], selected: float | None, optimum: dict[str, Any]) -> dict[str, Any]:
    evaluations = max(1, int(result.get("evaluations") or len(result.get("rows") or [])))
    return {
        "selected_time_s": selected,
        "regret_s": None if selected is None else selected - float(optimum["time_s"]),
        "hypervolume": hypervolume(result["rows"]),
        "feasible_rate": result["feasible"] / evaluations,
        "invalid_rate": result["invalid"] / max(1, len(result["rows"])),
        "unique": result["unique"],
        "elapsed_s": result["elapsed_s"],
        "overhead_s": result["overhead_s"],
        "evaluations": result.get("evaluations"),
    }
