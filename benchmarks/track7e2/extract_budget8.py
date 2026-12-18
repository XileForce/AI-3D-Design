"""Print the shared budget-8 comparison from a Track 7E.2 summary."""

import json
import sys
from pathlib import Path

path = Path(sys.argv[1])
data = json.loads(path.read_text(encoding="utf-8"))
print(data.get("qualification"), data.get("completed_instances"), "/", data.get("expected_instances"))
rows = [
    row for row in data["comparisons"]
    if row["universe"] == "shared" and row["trial_budget"] == 8 and row["expense_budget_s"] is None
    and row["arm"] in {
        "random", "coordinate", "maximin", "mixed", "geometry", "cost", "adaptive",
        "apms_fixed_pool", "hybrid_fixed_pool", "local", "pairwise", "projection",
    }
]
rows.sort(key=lambda row: row.get("mean_regret") if row.get("mean_regret") is not None else 9)
for row in rows:
    print(
        row["arm"],
        "regret", None if row.get("mean_regret") is None else round(row["mean_regret"], 4),
        "retention", None if row.get("mean_opportunity_retention") is None else round(row["mean_opportunity_retention"], 4),
        "selection", None if row.get("eligible_selection_rate") is None else round(row["eligible_selection_rate"], 4),
        "incorrect", row.get("incorrect_acceptances"),
    )
