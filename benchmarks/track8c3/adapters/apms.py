"""APMS_AUTOMATIC and APMS_STANDARD adapters.

Both invoke the REAL ``studio.optimizer.search.run_apms`` with the evaluator
callback wired directly to ``service.evaluate``.
"""
from __future__ import annotations

from threading import Event
from typing import Any

from studio.optimizer.contract import effort_budget
from studio.optimizer.search import run_apms

from benchmarks.track8c3.evaluation_service import BudgetExhausted, EvaluationService


def _run_apms_controlled(service: EvaluationService, context: Any, trial_budget: int,
                         collector, *, effort: str) -> dict[str, Any]:
    candidates = service.available_candidates()
    proposals = []
    for row in candidates:
        cfg = row["config"]
        proposals.append({**cfg, "family": "baseline" if row["baseline"] else "controlled", "candidate_id": row["candidate_id"]})
    cancel = Event()
    escaped: list[str] = []

    def evaluate(cfg):
        candidate_id = cfg.get("candidate_id") or service.candidate_id_for_config(cfg)
        if candidate_id is None:
            escaped.append(str(cfg.get("configuration_fingerprint") or cfg.get("candidate_id")))
            raise RuntimeError("run_apms escaped the immutable candidate universe")
        try:
            observed = service.evaluate(candidate_id)
        except BudgetExhausted:
            cancel.set()
            return {"verified": False}
        verified = bool(observed["feasible"] and observed["verified"])
        return {
            "verified": verified,
            "eval_seconds": observed["realized_cost_s"],
            "stats": {"prediction_seconds": observed["seconds"], "filament_grams": observed["grams"], "plate_count": 1},
            "applied_settings": {"ok": True, "missing": [], "mismatches": []} if verified else None,
            "toolpath_inspection": {
                "support_extrusion_segments": int(bool(cfg.get("supports"))),
                "ironing_extrusion_segments": int((cfg.get("advanced_settings") or {}).get("overrides", {}).get("ironing_type", "no ironing") != "no ironing"),
            },
        }

    result = run_apms(
        proposals,
        evaluate,
        objective="fastest",
        budget=effort_budget(effort, max_trials=trial_budget),
        brief=context.brief,
        features=dict(context.features),
        cancel_event=cancel,
        ablate={"fixed_candidate_universe": True},
    )
    if escaped:
        raise RuntimeError(f"run_apms escaped the candidate universe: {escaped[:2]}")
    selected = result.get("selected")
    selected_id = None
    if selected:
        candidate_id = selected.get("candidate_id") or service.candidate_id_for_config(selected)
        if candidate_id is None:
            registry_row = (result.get("registry") or {}).get(selected.get("fingerprint"))
            if registry_row is not None:
                candidate_id = registry_row.get("candidate_id") or service.candidate_id_for_config(registry_row)
        if candidate_id is not None:
            history = {row["candidate_id"]: row for row in service.observed_history()}
            observed = history.get(candidate_id)
            if observed and observed["feasible"] and observed["verified"]:
                selected_id = candidate_id
    return {
        "selected_candidate_id": selected_id,
        "stopping_reason": str(result.get("stopping_reason") or "completed"),
        "native_result_keys": list(result.keys()),
    }


def run_controlled_automatic(service: EvaluationService, context: Any, trial_budget: int, collector) -> dict[str, Any]:
    return _run_apms_controlled(service, context, trial_budget, collector, effort="automatic")


def run_controlled_standard(service: EvaluationService, context: Any, trial_budget: int, collector) -> dict[str, Any]:
    return _run_apms_controlled(service, context, trial_budget, collector, effort="standard")
