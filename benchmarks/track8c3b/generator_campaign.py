"""Candidate generator comparison and ablation campaign."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.track7e1.problems import FAMILIES
from benchmarks.track8c3b.generators import CAPACITIES, UNIVERSES, generate_universe, generation_regret
from benchmarks.track8c3b.populations import make_problem, seeds_for

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "reports"


def run_generator_comparison(*, split: str = "development", kind: str = "enriched",
                             limit_per_family: int | None = 20) -> dict[str, Any]:
    seeds = seeds_for(split)
    if limit_per_family is not None:
        seeds = seeds[:limit_per_family]
    rows = []
    for family in FAMILIES:
        for seed in seeds:
            problem = make_problem(family, seed, kind=kind, split=split)
            domain = generate_universe(problem, "SHARED_FINITE_DOMAIN", None)
            domain_reg = generation_regret(problem, domain["configs"])
            for universe in UNIVERSES:
                capacities = (None,) if universe == "SHARED_FINITE_DOMAIN" else CAPACITIES
                native = generate_universe(problem, universe, None if universe != "SHARED_FINITE_DOMAIN" else None)
                native_reg = generation_regret(problem, native["configs"])
                rows.append({
                    "family": family,
                    "seed": seed,
                    "universe": universe,
                    "capacity": "native",
                    **{k: native[k] for k in native if k != "configs"},
                    **native_reg,
                    "shared_domain_best": domain_reg["best_generated_seconds"],
                })
                if universe == "SHARED_FINITE_DOMAIN":
                    continue
                for cap in capacities:
                    generated = generate_universe(problem, universe, cap)
                    regret = generation_regret(problem, generated["configs"])
                    rows.append({
                        "family": family,
                        "seed": seed,
                        "universe": universe,
                        "capacity": cap,
                        **{k: generated[k] for k in generated if k != "configs"},
                        **regret,
                    })
    summary: dict[str, Any] = {}
    for universe in UNIVERSES:
        native_rows = [row for row in rows if row["universe"] == universe and row["capacity"] == "native"]
        regrets = [row["generation_regret_s"] for row in native_rows if row.get("generation_regret_s") is not None]
        summary[universe] = {
            "n": len(native_rows),
            "mean_generation_regret_s": None if not regrets else sum(regrets) / len(regrets),
            "mean_generated_count": sum(row["generated_count"] for row in native_rows) / max(1, len(native_rows)),
            "mean_eligibility_rate": sum(row["eligibility_rate"] for row in native_rows) / max(1, len(native_rows)),
            "mean_generation_s": sum(row["generation_s"] for row in native_rows) / max(1, len(native_rows)),
        }
    report = {
        "split": split,
        "kind": kind,
        "limit_per_family": limit_per_family,
        "instances": len(seeds) * len(FAMILIES),
        "rows": rows,
        "native_summary": summary,
        "production_reference": "FROZEN_PRODUCTION",
        "historical_mean_production_generation_regret_s": 96.59,
        "historical_mean_expanded_generation_regret_s": 80.97,
    }
    (REPORTS / "track8c3b_generator_comparison.json").write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
    return report


def run_ablations(*, split: str = "development", limit_per_family: int = 10) -> dict[str, Any]:
    """Ablate hierarchical generator components by capacity and sequential expansion."""
    seeds = seeds_for(split)[:limit_per_family]
    components = {
        "hierarchical_capacity_8": ("HIERARCHICAL_INITIAL", 8),
        "hierarchical_capacity_32": ("HIERARCHICAL_INITIAL", 32),
        "hierarchical_refined_32": ("HIERARCHICAL_REFINED", 32),
        "production": ("FROZEN_PRODUCTION", None),
        "expanded": ("PREVIOUS_EXPANDED", 32),
    }
    results = {name: [] for name in components}
    for family in FAMILIES:
        for seed in seeds:
            problem = make_problem(family, seed, kind="enriched", split=split)
            for name, (universe, cap) in components.items():
                generated = generate_universe(problem, universe, cap)
                regret = generation_regret(problem, generated["configs"])
                results[name].append(regret.get("generation_regret_s"))
    summary = {}
    for name, values in results.items():
        present = [v for v in values if v is not None]
        summary[name] = {
            "n": len(values),
            "mean_generation_regret_s": None if not present else sum(present) / len(present),
        }
    report = {"components": summary, "note": "Ablations compare generator universes under matched family/seed conditions."}
    (REPORTS / "track8c3b_generator_ablations.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> int:
    comparison = run_generator_comparison()
    ablations = run_ablations()
    print(json.dumps({"native_summary": comparison["native_summary"], "ablations": ablations["components"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
