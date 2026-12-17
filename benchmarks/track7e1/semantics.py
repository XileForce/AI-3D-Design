"""Independent behavioral witnesses for the finite workloads."""

from benchmarks.track7e1.problems import FAMILIES, Problem
from studio.optimizer.compiler import compile_configuration


def witness(problem):
    layer, pattern, density = problem.targets
    l, p, d = {"layer_height_mm": layer}, {"infill_pattern": pattern}, {"infill_density_pct": density}

    def case(*changes, **extra):
        overrides = {key: value for change in changes for key, value in change.items()}
        return problem.score(compile_configuration(problem.base, {**overrides, **extra}))

    def close(a, b):
        return abs(a - b) < 1e-7

    base, a, b, c = case(), case(l), case(p), case(d)
    pair, triple = case(l, p), case(l, p, d)
    interaction = a[0] + b[0] - base[0] - pair[0]
    family = problem.family
    if family == "separable":
        return a[0] < base[0] and b[0] < base[0] and c[0] < base[0] and close(triple[0], a[0] + b[0] + c[0] - 2 * base[0])
    if family == "mixed":
        return len({case(infill_pattern=x)[0] for x in ("gyroid", "cubic", "grid")}) == 3 and close(base[0], c[0])
    if family == "conditional":
        return close(c[0], base[0]) and case(p, d)[0] < b[0]
    if family == "weak_pair":
        return 0 < interaction < base[0] * .05 and a[0] < base[0] and b[0] < base[0]
    if family == "strong_pair":
        return interaction > base[0] * .1 and a[0] < base[0] and b[0] < base[0]
    if family == "three_way":
        return triple[0] < base[0] < min(a[0], b[0], c[0], pair[0], case(l, d)[0], case(p, d)[0])
    if family == "dominated_pair":
        return pair[0] < base[0] < min(a[0], b[0])
    if family == "narrow":
        return base[3] and a[3] and not any(x[3] for x in (b, c, case(wall_loops=3)))
    if family == "disconnected":
        return base[3] and case(l, d)[3] and not a[3] and not c[3]
    if family == "baseline_optimal":
        return all(problem.score(cfg)[0] > base[0] for cfg in problem.domain() if problem.key(cfg) != problem.key(problem.baseline))
    if family == "misleading":
        return pair[0] < base[0] < a[0] and (pattern == "cubic" or pair[0] < case(infill_pattern="cubic")[0] < base[0])
    if family == "expensive_low_value":
        return triple[2] > 20 and 0 < base[0] - triple[0] < 2
    if family == "cheap_high_value":
        return triple[2] < .1 and base[0] - triple[0] > 200
    if family == "variable_cost":
        return base[2] > pair[2] and pair[2] > b[2]
    if family == "quality":
        rejected = case(layer_height_mm=.24)
        rescued = case(layer_height_mm=.24, wall_generator="arachne")
        return rejected[0] < rescued[0] and not rejected[3] and rescued[3]
    if family == "quality_floor":
        return base[3] and not case(layer_height_mm=.16)[3] and case(layer_height_mm=.24)[3]
    if family == "ironing":
        dropped = case(ironing_type="no ironing")
        return base[3] and dropped[0] < base[0] and not dropped[3]
    if family == "structural":
        return base[3] and not case(wall_loops=3)[3] and not case(rotation_deg=[90, 0, 0])[3]
    if family == "support_policy":
        requested = {"support_strategy": "normal_auto", "supports": True}
        strict = compile_configuration(problem.base, requested)
        automatic = compile_configuration({**problem.base, "support_policy": "automatic"}, requested)
        return base[3] and strict["supports"] is False and automatic["supports"] is True and not problem.score(automatic)[3]
    if family == "material_incompatible":
        return problem.brief.material == "petg" and base[3] and not case(infill_pattern="grid")[3]
    if family == "uncertain_geometry":
        return not problem.features["inferred"] and pair[2] > base[2] > 8
    if family == "missing_evidence":
        return base[4] and pair[3] and not pair[4]
    if family == "warm_start":
        return pair[0] < min(a[0], b[0], base[0])
    if family == "misleading_history":
        return a[0] < base[0] < pair[0]
    if family == "batch":
        return base[0] - triple[0] < triple[2] * 2 and (base[0] - triple[0]) * problem.brief.expected_production_quantity > triple[2]
    if family == "cancel":
        return None  # Requires runtime trace validation, not an objective witness.
    if family == "cache_incompatible":
        return None  # This workload has no injected incompatible cache.
    if family == "none_feasible":
        return not any(problem.score(cfg)[3] for cfg in problem.domain())
    if family == "pareto":
        return b[0] < base[0] and b[1] > base[1] and b[3] and base[3]
    if family == "large_conditional":
        return sum(1 for _ in problem.domain()) > 100 and case(rotation_deg=[90, 0, 0], layout_mode="shelf")[0] < min(case(rotation_deg=[90, 0, 0])[0], case(layout_mode="shelf")[0])
    raise ValueError(f"Unknown family {family!r}")


def semantic_acceptance(seeds, state=None):
    families = {}
    for family in FAMILIES:
        outcomes = []
        for seed in seeds:
            if family == "cancel" and state is not None:
                runs = state["instances"][f"{family}:{seed}"]["runs"]
                outcomes.append(bool(runs) and all(row["evaluations"] == 1 for row in runs))
            else:
                outcomes.append(witness(Problem(family, seed)))
        failures = [seed for seed, outcome in zip(seeds, outcomes) if outcome is False]
        status = "FAIL" if failures else "UNVERIFIED" if None in outcomes else "PASS"
        families[family] = {"status": status, "failing_seeds": failures}
    return {"seeds_tested_per_family": len(seeds), "families": families,
            "verified_distinct_family_count": sum(row["status"] == "PASS" for row in families.values())}
