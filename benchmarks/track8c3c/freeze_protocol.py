"""Freeze Track 8C.3C confirmation protocol after validation."""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

from benchmarks.track8c3c.campaign import PRIMARY_ENGINES, source_fingerprint, write_json

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "reports"


def _git_head() -> str:
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()


def select_best_fixed(validation: dict[str, Any]) -> str:
    fixed = [
        "PAIRWISE",
        "HIERARCHICAL_PAIRWISE",
        "COST_AWARE_HIERARCHICAL_PAIRWISE",
        "GEOMETRY_WEIGHTED_MAXIMIN",
        "MAXIMIN",
        "AMS_EXPERIMENTAL",
        "SEQUENTIAL_REFINEMENT",
        "EXTRA_TREES_STYLE_SMBO",
        "RANDOM_FEASIBLE",
        "APMS_AUTOMATIC",
        "APMS_STANDARD",
        "HYBRID_CURRENT",
        "TRACK6C_BASELINE",
    ]
    ranked = []
    for engine in fixed:
        mean = ((validation.get("engines") or {}).get(engine) or {}).get("regret", {}).get("mean")
        if mean is None:
            continue
        ranked.append((float(mean), engine))
    ranked.sort()
    if not ranked:
        raise RuntimeError("validation report has no fixed-strategy regret")
    return ranked[0][1]


def freeze(validation_path: Path) -> dict[str, Any]:
    validation = json.loads(validation_path.read_text(encoding="utf-8"))
    best_fixed = select_best_fixed(validation)
    mosaic_mean = ((validation.get("engines") or {}).get("MOSAIC_EXPERIMENTAL") or {}).get("regret", {}).get("mean")
    payload = {
        "track": "8C.3C",
        "frozen_before_confirmation": True,
        "freeze_recorded_before_confirmation": True,
        "best_fixed_strategy": best_fixed,
        "primary_portfolio": "MOSAIC_EXPERIMENTAL",
        "primary_comparator": best_fixed,
        "historical_reference": "HYBRID_CURRENT",
        "engines": list(PRIMARY_ENGINES),
        "confirmation_kind": "interaction",
        "confirmation_split": "confirmation",
        "confirmation_seeds": {"start": 130000, "count_per_family": 200, "instances": 6000},
        "inspected_8c3b_confirmation_seeds_excluded": {"start": 30000, "count_per_family": 200},
        "primary_budget": 8,
        "primary_endpoints": [
            "mean_normalized_regret",
            "net_elapsed_manufacturing_benefit",
            "eligible_selection_rate",
            "opportunity_retention",
            "actual_preparation_expense",
            "hard_manufacturing_constraint_violations",
        ],
        "statistical_methodology": {
            "paired_mean_difference": True,
            "family_aware_bootstrap_draws": 2000,
            "paired_randomization_draws": 2000,
            "holm_across_registered_primary_comparisons": True,
            "ci": 0.95,
        },
        "primary_comparisons": [
            ["MOSAIC_EXPERIMENTAL", best_fixed],
            ["MOSAIC_EXPERIMENTAL", "HYBRID_CURRENT"],
            ["MOSAIC_EXPERIMENTAL", "PAIRWISE"],
            ["MOSAIC_EXPERIMENTAL", "GEOMETRY_WEIGHTED_MAXIMIN"],
            ["MOSAIC_EXPERIMENTAL", "AMS_EXPERIMENTAL"],
            ["MOSAIC_ADAPTIVE", "AMS_ADAPTIVE"],
            ["HIERARCHICAL_PAIRWISE", "PAIRWISE"],
        ],
        "targets": {
            "invalid_manufacturing_selections": 0,
            "unexplained_missing_cases": 0,
            "mandatory_benchmark_corruptions_detected": 1.0,
            "fresh_confirmation_inputs": 6000,
            "original_workload_families": 30,
            "portfolio_regret_improvement_versus_best_fixed": 0.05,
            "adaptive_preparation_expense_reduction": 0.15,
            "additional_hard_constraint_violations": 0,
        },
        "validation_mosaic_mean_regret": mosaic_mean,
        "validation_best_fixed_mean_regret": ((validation.get("engines") or {}).get(best_fixed) or {}).get("regret", {}).get("mean"),
        "source_fingerprint": source_fingerprint(),
        "production_engine": "track6c",
        "historical_influence": False,
        "promotion_authorized": False,
    }
    payload["protocol_fingerprint"] = hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode("utf-8")).hexdigest()
    write_json(REPORTS / "track8c3c_frozen_protocol.json", payload)
    write_json(REPORTS / "track8c3c" / "protocol" / "frozen_protocol.json", payload)
    return payload


def main() -> int:
    payload = freeze(REPORTS / "track8c3c_validation.json")
    print(json.dumps({"best_fixed": payload["best_fixed_strategy"], "protocol_fingerprint": payload["protocol_fingerprint"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
