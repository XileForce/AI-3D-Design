"""TRACK6C_BASELINE controlled adapter.

The Track 6C production strategy is the fixed, qualified baseline
manufacturing policy: it performs no search. In controlled comparison this is
honestly represented by evaluating exactly the baseline candidate and
selecting it. The production entry point identity
(``studio.optimizer.engine.prepare_with_engine``) is documented in the
algorithm registry report; it operates at project level and is not a pool
search algorithm, so no pool shortcut is fabricated here.
"""
from __future__ import annotations

from typing import Any

from benchmarks.track8c3.evaluation_service import EvaluationService


def run_controlled(service: EvaluationService, problem: Any, trial_budget: int, collector) -> dict[str, Any]:
    candidates = service.available_candidates()
    baseline = next(row for row in candidates if row["baseline"])
    service.evaluate(baseline["candidate_id"])
    return {"selected_candidate_id": baseline["candidate_id"], "stopping_reason": "fixed_baseline_policy"}
