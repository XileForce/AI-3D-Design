"""Finite manufacturing problems; no slicer or physical measurements."""

from itertools import product
from random import Random

from studio.intent import DesignBrief
from studio.optimizer.compiler import compile_configuration
from studio.optimizer.space import build_parameter_space

FAMILIES = (
    "separable", "mixed", "conditional", "weak_pair", "strong_pair", "three_way",
    "dominated_pair", "narrow", "disconnected", "baseline_optimal", "misleading",
    "expensive_low_value", "cheap_high_value", "variable_cost", "quality",
    "quality_floor", "ironing", "structural", "support_policy", "material_incompatible",
    "uncertain_geometry", "missing_evidence", "warm_start", "misleading_history",
    "batch", "cancel", "cache_incompatible", "none_feasible", "pareto", "large_conditional",
)
DEVELOPMENT_SEEDS = range(0, 8)
VALIDATION_SEEDS = range(1000, 1008)
FINAL_SEEDS = range(2000, 2100)
BUDGETS = (1, 3, 5, 8, 12, 18, 32)


class Problem:
    def __init__(self, family, seed):
        self.family, self.seed = family, seed
        rng = Random(seed * len(FAMILIES) + FAMILIES.index(family))
        self.offset = rng.uniform(600, 1200)
        self.scale = rng.uniform(.85, 1.25)
        self.targets = rng.choice((.16, .24)), rng.choice(("cubic", "grid")), rng.choice((15, 25))
        if family in {"warm_start", "misleading_history"}:
            self.targets = .24, "cubic", self.targets[2]
        self.tier = "large" if family == "large_conditional" else "medium" if family in {
            "conditional", "quality", "quality_floor", "ironing", "structural", "support_policy", "material_incompatible"
        } else "small"
        material = "petg" if family == "material_incompatible" else "pla"
        policy = "strict_support_free" if family == "support_policy" else "automatic"
        iron = family == "ironing"
        self.brief = DesignBrief(
            description="display plaque with ironing" if iron else "manufacturing test fixture",
            material=material, support_policy=policy, manufacturing_objective="fastest",
            expected_loads="declared structural load" if family == "structural" else "",
            expected_production_quantity=rng.choice((20, 50, 100)) if family == "batch" else 1,
        )
        self.base = {
            "material": material, "nozzle_mm": .4, "layer_height_mm": .20, "wall_loops": 4,
            "infill_density_pct": 20, "infill_pattern": "gyroid", "top_shell_layers": 5,
            "bottom_shell_layers": 4, "support_strategy": "none" if policy == "strict_support_free" else "normal_auto",
            "supports": policy != "strict_support_free", "support_policy": policy, "brim_type": "auto_brim",
            "seam_position": "aligned", "objective": "fastest",
            "locked_structural": {"min_wall_loops": 4} if family == "structural" else {},
            "material_recommendation": {},
            "advanced_settings": {"overrides": {"ironing_type": "topmost" if iron else "no ironing", "wall_generator": "classic"}},
            "process_settings": [],
        }
        self.features = {
            "blockers": [], "thin_features": self.tier != "small",
            "ironing_required": iron,
            "inferred": {} if family == "uncertain_geometry" else {
                "triangle_count": rng.randrange(60, 5000), "extents_mm": [80, 40, rng.uniform(12, 40)],
                "contact_ratio": .15 if self.tier == "large" else .6,
                "top_horizontal_area_mm2": 140 if iron else 15,
            },
        }
        if family == "structural" or self.tier == "large":
            self.features["orientation_alternatives"] = [{"pose": {"rotation_deg": [90, 0, 0]}, "blockers": []}]
        if self.tier == "large":
            self.features["layout_alternatives"] = [{"plate_count": 1}, {"plate_count": 1}]
        self.space = build_parameter_space(self.base, self.brief, self.features)
        self.baseline = compile_configuration(self.base)

    @staticmethod
    def key(c):
        advanced = c["advanced_settings"]["overrides"]
        return (c["layer_height_mm"], c["infill_pattern"], c["infill_density_pct"], c["wall_loops"],
                advanced.get("wall_generator", "classic"), advanced.get("ironing_type", "no ironing"),
                c["brim_type"], c["support_strategy"], tuple(c.get("rotation_deg") or ()), c.get("layout_mode") or "native")

    def domain(self):
        dimensions = {}
        for var in self.space["variables"]:
            name, values = var["name"], var["domain"]
            if name == "orientation":
                name, values = "rotation_deg", (None, [90, 0, 0])
            elif name == "layout":
                name = "layout_mode"
            dimensions[name] = values
        baseline = dict(zip(
            ("layer_height_mm", "infill_pattern", "infill_density_pct", "wall_loops", "wall_generator",
             "ironing_type", "brim_type", "support_strategy", "rotation_deg", "layout_mode"),
            self.key(self.baseline),
        ))
        for name, values in dimensions.items():
            if name != "rotation_deg":
                dimensions[name] = tuple(dict.fromkeys((baseline[name], *values)))
        for values in product(*dimensions.values()):
            yield compile_configuration(self.base, dict(zip(dimensions, values)))

    def score(self, c):
        layer, pattern, density, walls, generator, ironing, brim, support, rotation, layout = self.key(c)
        a, b, d = (layer, pattern, density)
        la, pa, de = (a == self.targets[0], b == self.targets[1], d == self.targets[2])
        changes = sum(x != y for x, y in zip(self.key(c), self.key(self.baseline)))
        g = self.family
        gain = 55 * la + 32 * pa + 20 * de
        grams = 6 + walls + density / 10 + (pattern == "gyroid")
        cost = .7
        feasible = walls >= 2
        verified = True
        if g == "mixed":
            gain = {"gyroid": 4, "cubic": 33, "grid": 63}[pattern] * (1 if self.targets[1] == "grid" else -1) + 35 * la
        elif g == "conditional":
            gain = 42 * la + (90 * de if pattern == self.targets[1] else 0)
        elif g in {"weak_pair", "strong_pair", "dominated_pair"}:
            single = -25 if g == "dominated_pair" else 12
            gain = single * (la + pa) + {"weak_pair": 14, "strong_pair": 180, "dominated_pair": 250}[g] * (la and pa)
        elif g == "three_way":
            gain = 240 if la and pa and de else -12 * (la + pa + de)
        elif g == "narrow":
            feasible = density == 20 and walls == 4 and (la or layer == .20) and pattern == "gyroid"
        elif g == "disconnected":
            feasible = (layer == .20 and density == 20) or (la and de)
        elif g == "baseline_optimal":
            gain = -18 * changes
        elif g == "misleading":
            gain = 190 if la and pa else (68 if pattern == "cubic" and not pa else -12 * changes)
        elif g == "expensive_low_value":
            gain, cost = gain / 100, 42
        elif g == "cheap_high_value":
            gain, cost = 3 * gain, .08
        elif g == "variable_cost":
            cost = .2 + 19 * (pattern == "gyroid") + 2 * changes
        elif g == "quality":
            gain = 320 * (layer > .20) + 70 * (generator == "classic")
            feasible = layer <= .20 or generator == "arachne"
        elif g == "quality_floor":
            t = c["top_shell_layers"] * layer
            gain += 110 * (layer > .20)
            feasible = t >= 1.0 - 1e-8 and walls >= 3
        elif g == "ironing":
            gain += 155 * (ironing == "no ironing")
            feasible = ironing != "no ironing"
        elif g == "structural":
            gain += 150 * (4 - walls) + 140 * bool(rotation)
            feasible = walls >= 4 and not rotation
        elif g == "support_policy":
            feasible = support == "none" and not rotation
        elif g == "material_incompatible":
            gain += 150 * (pattern == "grid")
            feasible = pattern != "grid"
        elif g == "uncertain_geometry":
            cost = 9 + changes
        elif g == "missing_evidence":
            verified = not (la or pa)
        elif g in {"warm_start", "misleading_history"}:
            gain = 140 * (la and pa) + 22 * de
            if g == "misleading_history":
                gain = 140 * (la and pattern != self.targets[1]) - 70 * pa + 22 * de
        elif g == "batch":
            gain, cost = gain / 7, 14
        elif g == "cache_incompatible":
            gain = 120 * (la and de) + 15 * pa
        elif g == "none_feasible":
            feasible = False
        elif g == "pareto":
            gain, grams = 120 * pa + 40 * la, grams + 12 * pa
        elif g == "large_conditional":
            gain += 90 * (generator == "arachne" and de) + 75 * (bool(rotation) and layout == "shelf") - 10 * (brim == "brim")
        return self.offset - self.scale * gain, grams, cost, feasible, verified
