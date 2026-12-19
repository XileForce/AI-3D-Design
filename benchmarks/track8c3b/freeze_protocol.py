"""Write the Track 8C.3B confirmation protocol from validation decisions only."""
from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "reports"


def tree_sha(rel: str) -> str:
    root = ROOT / rel
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.suffix in {".py", ".json"}:
            digest.update(path.relative_to(ROOT).as_posix().encode("utf-8"))
            digest.update(path.read_bytes())
    return digest.hexdigest()


def main() -> int:
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    validation = json.loads((REPORTS / "track8c3b_validation.json").read_text(encoding="utf-8"))
    ranking = sorted(
        (
            (engine, stats["regret"]["mean"], stats["opportunity_retention"]["mean"])
            for engine, stats in validation["engines"].items()
        ),
        key=lambda row: (row[1], -row[2], row[0]),
    )
    protocol = {
        "schema": "ai3d.track8c3b.experimental_protocol.v1",
        "frozen_before_confirmation": True,
        "frozen_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source_revision_at_freeze_write": revision,
        "production_engine": "track6c",
        "historical_influence": False,
        "primary_budget": 8,
        "fixed_budgets": [1, 2, 3, 4, 5, 6, 8, 10, 12, 18, 32],
        "expense_budgets_s": [5, 15, 30, 60, 120, 300],
        "quantities": [1, 5, 10, 25, 100],
        "populations": {
            "development": {"instances": 3000, "kind": "enriched"},
            "validation": {"instances": 3000, "kind": "enriched"},
            "confirmation": {"instances": 6000, "kind": "enriched", "required_unique_inputs": 6000},
            "stress": {"instances": 1200, "kind": "enriched"},
            "historical_compatible_confirmation": {"instances": 6000, "kind": "historical_compatible"},
        },
        "selection_rule": "Lowest validation mean normalized regret at budget 8; ties broken by higher opportunity retention, then engine id.",
        "best_fixed_comparator": ranking[0][0],
        "primary_experimental_challenger": "AMS_EXPERIMENTAL",
        "validation_ranking": [
            {"engine_id": engine, "mean_regret": regret, "opportunity_retention": retention}
            for engine, regret, retention in ranking
        ],
        "primary_comparisons": [
            "AMS_EXPERIMENTAL vs HYBRID_CURRENT at budget 8",
            "AMS_EXPERIMENTAL vs best fixed comparator at budget 8",
            "HIERARCHICAL_PAIRWISE vs HYBRID_CURRENT at budget 8",
        ],
        "bootstrap_draws": 2000,
        "holm_adjustment": True,
        "targets": {
            "invalid_feasible_selections": 0,
            "generation_regret_reduction_vs_production": 0.25,
            "normalized_regret_reduction_vs_hybrid_budget8": 0.30,
            "opportunity_retention_improvement_vs_hybrid_pp": 20,
            "relative_regret_overhead_vs_maximin": 0.05,
            "confirmation_inputs": 6000,
        },
        "fingerprints": {
            "studio/optimizer": tree_sha("studio/optimizer"),
            "benchmarks/track8c3": tree_sha("benchmarks/track8c3"),
            "benchmarks/track8c3b": tree_sha("benchmarks/track8c3b"),
        },
        "exclusion_criteria": [
            "none_feasible instances are reported separately from feasible-oracle regret",
            "missing selections remain in denominators",
        ],
    }
    REPORTS.mkdir(parents=True, exist_ok=True)
    (ROOT / "benchmarks" / "track8c3b" / "experimental_protocol.json").write_text(json.dumps(protocol, indent=2) + "\n", encoding="utf-8")
    (REPORTS / "track8c3b_frozen_protocol.json").write_text(json.dumps(protocol, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"best_fixed_comparator": protocol["best_fixed_comparator"], "challenger": protocol["primary_experimental_challenger"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
