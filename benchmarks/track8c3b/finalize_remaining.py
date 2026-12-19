"""Aggregate remaining confirmation campaigns into compact reports."""
from __future__ import annotations

import json
from pathlib import Path

from benchmarks.track8c3b.analyze import load_campaign
from benchmarks.track8c3b.campaign import aggregate_campaign, write_json

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "reports"


def compact(campaign_id: str) -> dict:
    instances = load_campaign(campaign_id)
    if not instances:
        return {"campaign_id": campaign_id, "instances": 0}
    report = aggregate_campaign(instances)
    return {
        "campaign_id": campaign_id,
        "instances": report["instances"],
        "invalid_feasible_selections": report["invalid_feasible_selections"],
        "engines": {
            engine: {
                "mean_regret": stats["regret"]["mean"],
                "opportunity_retention": stats["opportunity_retention"]["mean"],
                "mean_evaluations": stats["evaluations"]["mean"],
                "mean_expense_s": stats["expense_s"]["mean"],
                "mean_net_benefit_s": stats["net_benefit_s"]["mean"],
            }
            for engine, stats in report["engines"].items()
        },
    }


def main() -> int:
    budgets = {str(b): compact(f"confirmation-enriched-b{b}") for b in (1, 2, 3, 4, 5, 6, 8, 10, 12, 18, 32)}
    expenses = {str(e): compact(f"confirmation-expense-{e}") for e in (5, 15, 30, 60, 120, 300)}
    quantities = {str(q): compact(f"confirmation-qty-{q}") for q in (1, 5, 10, 25, 100)}
    historical = compact("confirmation-historical-b8")
    write_json(REPORTS / "track8c3b_fixed_budgets.json", budgets)
    write_json(REPORTS / "track8c3b_matched_expense.json", {"expense_budgets": expenses, "primary_expense_s": 30})
    write_json(REPORTS / "track8c3b_quantity.json", {"quantities": quantities, "model": "synthetic_quantity_conditioned_search"})
    write_json(REPORTS / "track8c3b_historical_compatible.json", historical)
    print(json.dumps({
        "budgets": {k: v["instances"] for k, v in budgets.items()},
        "expenses": {k: v["instances"] for k, v in expenses.items()},
        "quantities": {k: v["instances"] for k, v in quantities.items()},
        "historical": historical["instances"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
