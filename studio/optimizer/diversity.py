"""Outcome-blind mixed-variable dissimilarity and incremental acquisition."""

from dataclasses import dataclass
from math import isfinite

import numpy as np


@dataclass(frozen=True)
class Parameter:
    name: str
    kind: str
    values: tuple
    unit: str = ""
    active_when: tuple | None = None
    locked: bool = False
    derived: bool = False


def relevance(parameters, features, brief):
    evidence = features.get("inferred") or {}
    height = float((evidence.get("extents_mm") or (0, 0, 0))[2])
    curved = float(evidence.get("curved_surface_pct") or 0)
    contact = evidence.get("contact_ratio")
    loaded = bool(getattr(brief, "expected_loads", None))
    return {
        p.name: {
            "layer_height_mm": 1 + min(height / 100, 1) + min(curved / 100, 1),
            "wall_loops": 1.6 if loaded else 1,
            "wall_generator": 1.8 if features.get("thin_features") else 1,
            "infill_density_pct": .5 if evidence.get("thin_in_z") else 1.4 if loaded else 1,
            "infill_pattern": .5 if evidence.get("thin_in_z") else 1,
            "ironing_type": 1.7 if (evidence.get("largest_contiguous_top_area_mm2") or 0) >= 200 else 1,
            "brim_type": 1.7 if contact is not None and contact < .25 else 1,
            "rotation_deg": 1.5 if (evidence.get("overhang_severity_ratio") or 0) > .08 else 1,
        }.get(p.name, 1)
        for p in parameters
    }


class MixedDistance:
    def __init__(self, assignments, parameters, *, weights=None, numeric=True, categorical=True, conditional=True):
        self.size = len(assignments)
        self.columns = []
        for parameter in parameters:
            weight = (weights or {}).get(parameter.name, 1)
            if not isfinite(weight) or weight < 0:
                raise ValueError(f"Invalid weight for {parameter.name}")
            if parameter.derived or parameter.locked or len(parameter.values) < 2 or weight == 0:
                continue
            values = [row.get(parameter.name) for row in assignments]
            present = np.asarray([v is not None for v in values])
            active = np.ones(self.size, dtype=bool)
            if conditional and parameter.active_when:
                parent, allowed = parameter.active_when
                active = np.asarray([row.get(parent) in allowed for row in assignments])
            ordered = numeric and parameter.kind in {"number", "rank"}
            if not ordered and parameter.kind not in {"number", "rank"} and not categorical:
                continue
            codes = {value: index for index, value in enumerate(parameter.values)}
            if ordered and parameter.kind == "number":
                low, high = min(parameter.values), max(parameter.values)
                if high == low:
                    continue
                column = np.asarray([(v - low) / (high - low) if v is not None else 0 for v in values])
            else:
                column = np.asarray([codes[v] if v is not None else -1 for v in values])
                if ordered:
                    column = column / (len(codes) - 1)
            self.columns.append((column, present, active, ordered, weight))

    def to(self, index):
        total = np.zeros(self.size)
        mass = np.zeros(self.size)
        for values, present, active, ordered, weight in self.columns:
            difference = np.abs(values - values[index]) if ordered else values != values[index]
            active_any = active | active[index]
            both = active & active[index] & present & present[index]
            mismatch = (active != active[index]) | ((active & active[index]) & (present != present[index]))
            mass += weight * (both | mismatch)
            total += weight * active_any * np.where(mismatch, 1, np.where(both, difference, 0))
        return np.divide(total, mass, out=np.zeros_like(total), where=mass > 0)


class Acquisition:
    def __init__(self, distance, projections=()):
        self.distance = distance
        self.nearest = np.full(distance.size, np.inf)
        self.available = np.ones(distance.size, dtype=bool)
        self.projections = projections
        self.seen = [set() for _ in projections]

    def observe(self, index):
        np.minimum(self.nearest, self.distance.to(index), out=self.nearest)
        self.available[index] = False
        for col, seen in zip(self.projections, self.seen):
            seen.add(col[index])

    def choose(self, allowed, *, estimated_cost=None, center=None, projection=False):
        available = self.available & allowed
        if not available.any():
            return None
        score = self.nearest.copy()
        if projection and self.projections:
            novelty = np.zeros(len(score))
            for col, seen in zip(self.projections, self.seen):
                novelty += np.asarray([entry not in seen for entry in col])
            score = .65 * score + .35 * novelty / len(self.projections)
        if center is not None:
            score = 1 - self.distance.to(center) + .15 * self.nearest
        if estimated_cost is not None:
            score = score / np.sqrt(np.maximum(estimated_cost, .05))
        return int(np.argmax(np.where(available, score, -np.inf)))
