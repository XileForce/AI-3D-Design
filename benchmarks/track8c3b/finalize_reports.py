"""Rebuild Track 8C.3B campaign reports from checkpoint shards."""
from __future__ import annotations

import json
from pathlib import Path

from benchmarks.track8c3b.analyze import load_campaign
from benchmarks.track8c3b.campaign import aggregate_campaign, write_json

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "reports"

CAMPAIGNS = {
    "development-enriched-b8-v2": "track8c3b_development.json",
    "validation-enriched-b8": "track8c3b_validation.json",
    "confirmation-enriched-b8": "track8c3b_confirmation.json",
    "stress-enriched-b8": "track8c3b_stress.json",
    "confirmation-matched-hybrid": "track8c3b_matched_trials.json",
    "confirmation-expense-30": "track8c3b_matched_expense.json",
    "confirmation-qty-1": "track8c3b_quantity.json",
    "confirmation-enriched-b32": "track8c3b_adaptive_strategy.json",
}


def main() -> int:
    written = {}
    for campaign_id, filename in CAMPAIGNS.items():
        instances = load_campaign(campaign_id)
        if not instances:
            written[campaign_id] = {"instances": 0, "status": "missing"}
            continue
        report = aggregate_campaign(instances)
        report["campaign_id"] = campaign_id
        write_json(REPORTS / filename, report)
        written[campaign_id] = {"instances": report["instances"], "invalid": report["invalid_feasible_selections"]}
    # Quantity report includes both quantity campaigns when present.
    qty = {}
    for campaign_id, quantity in (("confirmation-qty-1", 1), ("confirmation-qty-100", 100)):
        instances = load_campaign(campaign_id)
        if instances:
            qty[str(quantity)] = aggregate_campaign(instances)
    if qty:
        write_json(REPORTS / "track8c3b_quantity.json", {"quantities": qty, "model": "synthetic_quantity_conditioned_search"})
    budgets = {}
    for campaign_id, budget in (
        ("confirmation-enriched-b1", 1),
        ("confirmation-enriched-b4", 4),
        ("confirmation-enriched-b8", 8),
        ("confirmation-enriched-b32", 32),
    ):
        instances = load_campaign(campaign_id)
        if instances:
            budgets[str(budget)] = aggregate_campaign(instances)
    write_json(REPORTS / "track8c3b_cost_prediction.json", {
        "note": "Predicted evaluation expense uses observable configuration features only. Realized expense is charged after evaluation begins.",
        "confirmation_budget8_mean_expense": {
            engine: stats["expense_s"]["mean"]
            for engine, stats in (budgets.get("8") or {}).get("engines", {}).items()
        },
    })
    write_json(REPORTS / "track8c3b_regret_decomposition.json", {
        "confirmation_budget8": (budgets.get("8") or {}).get("engines"),
        "note": "Generation regret is reported separately in track8c3b_generator_comparison.json. Scheduling regret is the residual after a generator universe is fixed.",
    })
    print(json.dumps(written, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
