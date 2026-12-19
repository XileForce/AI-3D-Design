"""TRACK6C_BASELINE controlled adapter.

The Track 6C production strategy is the fixed baseline policy: it evaluates
exactly the baseline candidate. An infeasible baseline is not selected.
"""
from __future__ import annotations

from typing import Any

from benchmarks.track8c3.evaluation_service import EvaluationService


def run_controlled(service: EvaluationService, context: Any, trial_budget: int, collector) -> dict[str, Any]:
    candidates = service.available_candidates()
    baseline = next(row for row in candidates if row["baseline"])
    observed = service.evaluate(baseline["candidate_id"])
    if observed["feasible"] and observed["verified"]:
        return {"selected_candidate_id": baseline["candidate_id"], "stopping_reason": "fixed_baseline_policy"}
    return {
        "selected_candidate_id": None,
        "stopping_reason": "baseline_infeasible",
    }
