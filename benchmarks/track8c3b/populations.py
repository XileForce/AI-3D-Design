"""Historical-compatible and enriched manufacturing populations.

Meaningful problem identity is preregistered: observable brief, geometry,
material, quantity, and baseline configuration. A changed seed or identifier
alone is not diversity.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from random import Random
from typing import Any, Iterable

from benchmarks.track7e1.problems import FAMILIES
from benchmarks.track7e2.problems import Problem
from studio.optimizer.compiler import compile_configuration
from studio.optimizer.space import build_parameter_space

POPULATION_SPECS = {
    "development": {"start": 10000, "count_per_family": 100, "instances": 3000},
    "validation": {"start": 20000, "count_per_family": 100, "instances": 3000},
    "confirmation": {"start": 30000, "count_per_family": 200, "instances": 6000},
    "stress": {"start": 40000, "count_per_family": 40, "instances": 1200},
}

IDENTITY_FIELDS = (
    "material",
    "nozzle_mm",
    "support_policy",
    "surface_appearance",
    "expected_production_quantity",
    "expected_loads",
    "manufacturing_objective",
    "description",
)


def seeds_for(split: str) -> list[int]:
    spec = POPULATION_SPECS[split]
    start = int(spec["start"])
    return list(range(start, start + int(spec["count_per_family"])))


def _sha(payload: Any) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def meaningful_identity(problem: Any) -> dict[str, str]:
    brief = problem.brief
    features = problem.features or {}
    inferred = features.get("inferred") or {}
    brief_payload = {name: getattr(brief, name, None) for name in IDENTITY_FIELDS}
    geometry_payload = {
        "inferred": inferred,
        "thin_features": features.get("thin_features"),
        "ironing_required": features.get("ironing_required"),
        "orientation_alternatives": features.get("orientation_alternatives"),
        "layout_alternatives": features.get("layout_alternatives"),
        "blockers": features.get("blockers"),
    }
    material_payload = {
        "material": getattr(brief, "material", None),
        "nozzle_mm": getattr(brief, "nozzle_mm", None),
        "base_material": (problem.base or {}).get("material"),
    }
    baseline_payload = problem.key(problem.baseline)
    domain_keys = [problem.key(cfg) for cfg in problem.domain()]
    return {
        "input": _sha({"brief": brief_payload, "geometry": geometry_payload, "material": material_payload, "baseline": baseline_payload}),
        "geometry": _sha(geometry_payload),
        "brief": _sha(brief_payload),
        "material": _sha(material_payload),
        "domain": _sha(domain_keys),
        "baseline": _sha(baseline_payload),
    }


class HistoricalProblem(Problem):
    """Original Track 7E.2 semantics with an explicit population tag."""

    def __init__(self, family: str, seed: int):
        super().__init__(family, seed)
        self.population_kind = "historical_compatible"
        self.instance_id = f"historical:{family}:{seed}"


class EnrichedProblem(Problem):
    """Family semantics preserved; observable manufacturing inputs diversified."""

    def __init__(self, family: str, seed: int, *, split: str = "development"):
        super().__init__(family, seed)
        self.population_kind = "enriched"
        self.split = split
        self.instance_id = f"enriched:{split}:{family}:{seed}"
        rng = Random((seed + 17) * 1009 + FAMILIES.index(family) * 917 + len(split) * 13)
        extents = [
            round(rng.uniform(18.0, 190.0), 3),
            round(rng.uniform(12.0, 140.0), 3),
            round(rng.uniform(6.0, 95.0), 3),
        ]
        triangles = int(rng.randrange(80, 18000))
        contact = round(rng.uniform(0.08, 0.92), 4)
        top_area = round(rng.uniform(4.0, 420.0), 3)
        volume = round(extents[0] * extents[1] * extents[2] * rng.uniform(0.18, 0.72), 3)
        surface = round(2.0 * (extents[0] * extents[1] + extents[1] * extents[2] + extents[0] * extents[2]) * rng.uniform(0.9, 1.6), 3)
        overhang = round(rng.uniform(0.0, 0.42), 4)
        thin = rng.random() < 0.28 or family in {"quality", "structural"}
        bridge = round(rng.uniform(0.0, 28.0), 3)
        inferred = {
            "triangle_count": triangles,
            "extents_mm": extents,
            "contact_ratio": contact,
            "top_horizontal_area_mm2": 140.0 if family == "ironing" else top_area,
            "height_mm": extents[2],
            "volume_mm3": volume,
            "surface_area_mm2": surface,
            "surface_area_to_volume": round(surface / max(volume, 1.0), 5),
            "overhang_severity_ratio": overhang,
            "max_bridge_mm": bridge,
            "min_wall_mm": 1.0 if thin else round(rng.uniform(1.6, 3.2), 3),
            "bed_contact_mm2": round(extents[0] * extents[1] * contact, 3),
            "curved_surface_pct": round(rng.uniform(0.0, 80.0), 3),
            "largest_contiguous_top_area_mm2": 140.0 if family == "ironing" else top_area,
            "footprint_mm2": round(extents[0] * extents[1], 3),
        }
        if family != "uncertain_geometry":
            self.features = dict(self.features)
            self.features["inferred"] = inferred
            self.features["thin_features"] = thin
        materials = ("pla", "petg", "asa")
        if family != "material_incompatible":
            material = materials[rng.randrange(0, len(materials))]
            self.brief = replace(self.brief, material=material)
            self.base = dict(self.base)
            self.base["material"] = material
        quantity = rng.choice((1, 1, 1, 5, 10, 25, 100))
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
        self._geom_scale = 0.85 + min(1.4, extents[2] / 80.0) + min(0.4, triangles / 20000.0)
        self._overhang = overhang
        self._thin = thin

    def score(self, config):
        seconds, grams, cost, feasible, verified = super().score(config)
        seconds = float(seconds) * float(self._geom_scale)
        cost = float(cost) * (0.9 + 0.3 * float(self._geom_scale))
        grams = float(grams) * (0.9 + 0.2 * float(self._geom_scale))
        if self._thin and int(config.get("wall_loops") or 0) < 3:
            feasible = False
        if self._overhang > 0.28 and str(config.get("support_strategy") or "none") == "none" and self.family not in {"support_policy"}:
            # Soft geometric risk: still feasible unless the family already constrains supports.
            seconds += 18.0 * self._overhang
        return seconds, grams, cost, feasible, verified


def make_problem(family: str, seed: int, *, kind: str = "enriched", split: str = "development"):
    if kind == "historical_compatible":
        return HistoricalProblem(family, seed)
    return EnrichedProblem(family, seed, split=split)


def iter_instances(split: str, *, kind: str = "enriched", families: Iterable[str] | None = None):
    for family in (families or FAMILIES):
        for seed in seeds_for(split):
            yield make_problem(family, seed, kind=kind, split=split)


def diversity_report(problems: list[Any]) -> dict[str, Any]:
    identities = [meaningful_identity(problem) for problem in problems]
    hidden = []
    for problem in problems:
        hidden.append(_sha([(problem.key(cfg), problem.score(cfg)) for cfg in problem.domain()]))
    def uniq(key: str) -> int:
        return len({row[key] for row in identities})
    return {
        "instances": len(problems),
        "unique_problem_inputs": uniq("input"),
        "unique_meaningful_geometry_features": uniq("geometry"),
        "unique_manufacturing_briefs": uniq("brief"),
        "unique_material_configurations": uniq("material"),
        "unique_eligible_candidate_domains": uniq("domain"),
        "unique_candidate_pools": uniq("domain"),
        "unique_hidden_outcome_realizations": len(set(hidden)),
        "identity_definition": "observable brief + geometry features + material/nozzle + baseline configuration; seed and instance id excluded",
    }
