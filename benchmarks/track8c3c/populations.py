"""Fresh Track 8C.3C populations with geometry-dependent objective interactions.

Historical-compatible Track 7E.2 semantics remain available for regression.
The inspected Track 8C.3B confirmation seeds are not reused.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from random import Random
from typing import Any, Iterable

from benchmarks.track7e1.problems import FAMILIES
from benchmarks.track7e2.problems import Problem
from benchmarks.track8c3b.populations import HistoricalProblem, meaningful_identity
from studio.optimizer.compiler import compile_configuration
from studio.optimizer.space import build_parameter_space

POPULATION_SPECS = {
    "development": {"start": 110000, "count_per_family": 100, "instances": 3000},
    "validation": {"start": 120000, "count_per_family": 100, "instances": 3000},
    "confirmation": {"start": 130000, "count_per_family": 200, "instances": 6000},
    "stress": {"start": 140000, "count_per_family": 40, "instances": 1200},
}

INSPECTED_8C3B_CONFIRMATION = {"start": 30000, "count_per_family": 200}


def seeds_for(split: str) -> list[int]:
    spec = POPULATION_SPECS[split]
    start = int(spec["start"])
    return list(range(start, start + int(spec["count_per_family"])))


def _sha(payload: Any) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode("utf-8")).hexdigest()


class InteractionProblem(Problem):
    """Geometry-dependent interactions that can change candidate rankings."""

    def __init__(self, family: str, seed: int, *, split: str = "development"):
        super().__init__(family, seed)
        self.population_kind = "interaction"
        self.split = split
        self.instance_id = f"interaction:{split}:{family}:{seed}"
        rng = Random((seed + 91) * 1301 + FAMILIES.index(family) * 733 + len(split) * 19)
        extents = [
            round(rng.uniform(16.0, 210.0), 3),
            round(rng.uniform(10.0, 150.0), 3),
            round(rng.uniform(5.0, 110.0), 3),
        ]
        triangles = int(rng.randrange(60, 22000))
        contact = round(rng.uniform(0.05, 0.95), 4)
        top_area = round(rng.uniform(2.0, 480.0), 3)
        volume = round(extents[0] * extents[1] * extents[2] * rng.uniform(0.16, 0.74), 3)
        surface = round(2.0 * (extents[0] * extents[1] + extents[1] * extents[2] + extents[0] * extents[2]) * rng.uniform(0.85, 1.7), 3)
        overhang = round(rng.uniform(0.0, 0.48), 4)
        thin = rng.random() < 0.32 or family in {"quality", "structural"}
        bridge = round(rng.uniform(0.0, 32.0), 3)
        inferred = {
            "triangle_count": triangles,
            "extents_mm": extents,
            "contact_ratio": contact,
            "top_horizontal_area_mm2": 160.0 if family == "ironing" else top_area,
            "height_mm": extents[2],
            "volume_mm3": volume,
            "surface_area_mm2": surface,
            "surface_area_to_volume": round(surface / max(volume, 1.0), 5),
            "overhang_severity_ratio": overhang,
            "max_bridge_mm": bridge,
            "min_wall_mm": 0.9 if thin else round(rng.uniform(1.6, 3.4), 3),
            "bed_contact_mm2": round(extents[0] * extents[1] * contact, 3),
            "curved_surface_pct": round(rng.uniform(0.0, 85.0), 3),
            "largest_contiguous_top_area_mm2": 160.0 if family == "ironing" else top_area,
            "footprint_mm2": round(extents[0] * extents[1], 3),
            "fine_geometry": bool(thin or triangles > 8000 or family == "quality"),
        }
        if family != "uncertain_geometry":
            self.features = dict(self.features)
            self.features["inferred"] = inferred
            self.features["thin_features"] = thin
            self.features["ironing_required"] = family == "ironing" or top_area >= 180
        materials = ("pla", "petg", "asa")
        if family != "material_incompatible":
            material = materials[rng.randrange(0, len(materials))]
            self.brief = replace(self.brief, material=material)
            self.base = dict(self.base)
            self.base["material"] = material
        quantity = rng.choice((1, 1, 5, 10, 25, 100))
        if family == "batch":
            quantity = rng.choice((20, 50, 100))
        finish = rng.choice(("functional", "standard", "smooth", "high_detail"))
        if family == "quality_floor":
            finish = "high_detail"
        nozzle = rng.choice((0.4, 0.4, 0.6))
        self.brief = replace(
            self.brief,
            expected_production_quantity=quantity,
            print_quantity=quantity,
            surface_appearance=finish,
            nozzle_mm=nozzle,
            description=f"{self.brief.description} {extents[0]:.0f}x{extents[1]:.0f}x{extents[2]:.0f}mm",
        )
        self.base["nozzle_mm"] = nozzle
        self.space = build_parameter_space(self.base, self.brief, self.features)
        self.baseline = compile_configuration(self.base)
        self._contact = contact
        self._overhang = overhang
        self._thin = thin
        self._bridge = bridge
        self._height = extents[2]
        self._top = float(inferred["top_horizontal_area_mm2"])
        self._fine = bool(inferred["fine_geometry"])
        self._material = str(self.brief.material)
        self._nozzle = float(nozzle)
        self._finish = finish
        self._quantity = int(quantity)
        self._footprint = float(inferred["footprint_mm2"])

    def score(self, config):
        seconds, grams, cost, feasible, verified = super().score(config)
        layer = float(config.get("layer_height_mm") or 0.2)
        walls = int(config.get("wall_loops") or 2)
        ironing = str(((config.get("advanced_settings") or {}).get("overrides") or {}).get("ironing_type") or config.get("ironing_type") or "no ironing")
        brim = str(config.get("brim_type") or "no_brim")
        support = str(config.get("support_strategy") or "none")
        rotation = tuple(config.get("rotation_deg") or ())
        layout = str(config.get("layout_mode") or "native")
        density = int(config.get("infill_density_pct") or 15)

        # Layer height interacts with fine geometry: fine parts pay for coarse layers.
        if self._fine and layer >= 0.24:
            seconds += 22.0 + 40.0 * (layer - 0.20)
        elif (not self._fine) and layer <= 0.16:
            seconds += 18.0

        # Contact area and adhesion.
        if self._contact < 0.22 and brim in {None, "no_brim", "none"}:
            seconds += 28.0
            if self._height > 70:
                feasible = False
        if self._contact >= 0.55 and brim not in {None, "no_brim", "none"}:
            seconds += 9.0

        # Material and bridge behavior.
        if self._bridge >= 12.0:
            if self._material == "petg" and layer <= 0.16:
                seconds += 16.0
            if self._material == "asa" and support == "none":
                seconds += 14.0
            if self._material == "pla" and support != "none":
                seconds -= 6.0

        # Height and stability.
        if self._height >= 80.0 and brim in {None, "no_brim", "none"}:
            seconds += 20.0
        if self._height >= 90.0 and walls < 3:
            feasible = False

        # Surface visibility and ironing.
        visible = self._finish in {"smooth", "high_detail"} or self._top >= 120.0
        if visible and ironing in {"no ironing", "none", ""}:
            seconds += 11.0
        if (not visible) and ironing not in {"no ironing", "none", ""}:
            seconds += 15.0

        # Orientation and supports.
        rotated = rotation not in {(), (0, 0, 0), (0.0, 0.0, 0.0)}
        if self._overhang > 0.30 and support == "none" and not rotated:
            seconds += 24.0 * self._overhang
            if self.family not in {"support_policy"} and self._overhang > 0.40:
                feasible = False
        if rotated and support != "none":
            seconds += 8.0

        # Structural interfaces and shells.
        if self.family == "structural" or self._thin:
            if walls < 3:
                feasible = False
            if density < 15:
                seconds += 12.0

        # Nozzle limits and extrusion.
        if self._nozzle >= 0.6 and layer < 0.16:
            feasible = False
        if self._nozzle >= 0.6 and layer >= 0.28:
            seconds -= 7.0

        # Quantity and bed arrangement.
        if self._quantity >= 25 and layout in {"native", "auto"}:
            seconds += 6.0
        if self._quantity >= 25 and layout not in {"native", "auto"}:
            seconds -= 4.0

        seconds = max(30.0, float(seconds))
        grams = float(grams) * (0.95 + 0.1 * walls / 4.0)
        cost = float(cost)
        return seconds, grams, cost, feasible, verified


class StressProblem(InteractionProblem):
    STRESS_KINDS = (
        "near_empty_feasible",
        "single_valid",
        "baseline_optimal",
        "deceptive_interaction",
        "cost_prediction_failure",
        "expensive_candidates",
        "noisy_duration",
        "limited_opportunity",
        "weak_geometry",
        "misleading_history",
        "material_shift",
        "geometry_shift",
    )

    def __init__(self, family: str, seed: int, *, split: str = "stress"):
        super().__init__(family, seed, split=split)
        self.population_kind = "stress"
        self.stress_kind = self.STRESS_KINDS[seed % len(self.STRESS_KINDS)]
        if self.stress_kind == "weak_geometry":
            self.features = dict(self.features)
            self.features["inferred"] = {}
        if self.stress_kind == "material_shift":
            self.brief = replace(self.brief, material="asa")
            self.base = dict(self.base)
            self.base["material"] = "asa"
            self._material = "asa"
        if self.stress_kind == "geometry_shift":
            self._fine = True
            self._thin = True
            self._height = max(self._height, 95.0)

    def score(self, config):
        seconds, grams, cost, feasible, verified = super().score(config)
        kind = self.stress_kind
        if kind == "near_empty_feasible":
            if config != self.baseline and int(config.get("wall_loops") or 0) != 4:
                feasible = False
        elif kind == "single_valid":
            feasible = config == self.baseline or (
                float(config.get("layer_height_mm") or 0) == float(self.baseline.get("layer_height_mm") or 0)
                and int(config.get("wall_loops") or 0) == int(self.baseline.get("wall_loops") or 0)
                and int(config.get("infill_density_pct") or 0) == 25
            )
        elif kind == "baseline_optimal":
            if config != self.baseline:
                seconds = float(seconds) + 35.0
        elif kind == "deceptive_interaction":
            layer = float(config.get("layer_height_mm") or 0.2)
            walls = int(config.get("wall_loops") or 2)
            if layer <= 0.16 and walls >= 4:
                seconds = float(seconds) + 50.0
            if layer >= 0.24 and walls <= 2:
                seconds = float(seconds) - 12.0
        elif kind == "cost_prediction_failure":
            cost = float(cost) * (3.5 if int(config.get("infill_density_pct") or 0) >= 25 else 0.4)
        elif kind == "expensive_candidates":
            cost = float(cost) + 40.0
        elif kind == "noisy_duration":
            seconds = float(seconds) + ((hash(self.key(config)) % 17) - 8)
        elif kind == "limited_opportunity":
            base = super().score(self.baseline)[0]
            seconds = float(base) - min(4.0, max(0.0, float(base) - float(seconds)) * 0.08)
        elif kind == "misleading_history":
            if int(config.get("infill_density_pct") or 0) == 15:
                seconds = float(seconds) + 20.0
        return max(20.0, float(seconds)), grams, cost, feasible, verified


def make_problem(family: str, seed: int, *, kind: str = "interaction", split: str = "development"):
    if kind == "historical_compatible":
        return HistoricalProblem(family, seed)
    if kind == "stress" or split == "stress":
        return StressProblem(family, seed, split=split)
    return InteractionProblem(family, seed, split=split)


def iter_instances(split: str, *, kind: str = "interaction", families: Iterable[str] | None = None):
    for family in (families or FAMILIES):
        for seed in seeds_for(split):
            yield make_problem(family, seed, kind=kind, split=split)


def ranking_signature(problem: Any) -> str:
    scored = []
    for cfg in problem.domain():
        seconds, _grams, _cost, feasible, verified = problem.score(cfg)
        scored.append((problem.key(cfg), round(float(seconds), 4), bool(feasible and verified)))
    scored.sort(key=lambda row: (not row[2], row[1], str(row[0])))
    return _sha(scored)


def diversity_report(problems: list[Any]) -> dict[str, Any]:
    identities = [meaningful_identity(problem) for problem in problems]
    rankings = [ranking_signature(problem) for problem in problems]
    feasible_regions = []
    optima = []
    hidden = []
    for problem in problems:
        region = []
        best = None
        best_key = None
        table = []
        for cfg in problem.domain():
            seconds, grams, cost, feasible, verified = problem.score(cfg)
            key = problem.key(cfg)
            table.append((key, seconds, grams, cost, feasible, verified))
            ok = bool(feasible and verified)
            region.append((key, ok))
            if ok and (best is None or seconds < best):
                best = float(seconds)
                best_key = key
        feasible_regions.append(_sha(region))
        optima.append(_sha(best_key))
        hidden.append(_sha(table))

    def uniq(key: str) -> int:
        return len({row[key] for row in identities})

    return {
        "instances": len(problems),
        "unique_manufacturing_inputs": uniq("input"),
        "unique_problem_inputs": uniq("input"),
        "unique_meaningful_geometry_features": uniq("geometry"),
        "unique_manufacturing_briefs": uniq("brief"),
        "unique_material_configurations": uniq("material"),
        "unique_active_search_spaces": uniq("domain"),
        "unique_canonical_domains": uniq("domain"),
        "unique_eligible_candidate_domains": uniq("domain"),
        "unique_candidate_pools": uniq("domain"),
        "unique_objective_rankings": len(set(rankings)),
        "unique_feasible_regions": len(set(feasible_regions)),
        "unique_optimal_configurations": len(set(optima)),
        "unique_hidden_outcome_realizations": len(set(hidden)),
        "identity_definition": "observable brief + geometry features + material/nozzle + baseline configuration; seed and instance id excluded",
        "ranking_definition": "ordered feasible-first candidate keys by scored duration",
    }
