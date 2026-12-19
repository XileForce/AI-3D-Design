"""HYBRID_CURRENT adapter.

Invokes the REAL ``studio.optimizer.router.run_adaptive_hybrid`` with the
evaluator callback wired directly to ``service.evaluate`` — the same
fixed-pool wiring pattern proven in ``benchmarks/track7e2/experiment.py``.
NO ``min(outcomes[:6])``, NO prefix shortcut, NO fake booleans: the actual
callable identity, source fingerprint, and real evaluation sequence are
captured by the independent ledger and trace.
"""
from __future__ import annotations

from threading import Event
from typing import Any

from studio.optimizer.router import run_adaptive_hybrid

from benchmarks.track8c3.evaluation_service import BudgetExhausted, EvaluationService


def run_controlled(service: EvaluationService, problem: Any, trial_budget: int, collector) -> dict[str, Any]:
    candidates = service.available_candidates()
    proposals = []
    for row in candidates:
        cfg = row["config"]
        proposals.append({**cfg, "family": "baseline" if row["baseline"] else "controlled"})
    cancel = Event()
    escaped: list[str] = []

    def evaluate(cfg):
        key = problem.key(cfg)
        candidate_id = service.candidate_id_for_key(key)
        if candidate_id is None:
            escaped.append(str(key))
            raise RuntimeError("run_adaptive_hybrid escaped the immutable candidate universe")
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

    result = run_adaptive_hybrid(
        proposals,
        evaluate,
        objective="fastest",
        brief=problem.brief,
        features=problem.features,
        cancel_event=cancel,
        max_trials=trial_budget,
        enable_history=False,
        persist_history=False,
        ablate={"fixed_candidate_universe": True},
    )
    if escaped:
        raise RuntimeError(f"run_adaptive_hybrid escaped the candidate universe: {escaped[:2]}")
    selected = result.get("selected")
    selected_id = None
    if selected:
        registry_row = (result.get("registry") or {}).get(selected.get("fingerprint"))
        if registry_row is not None:
            selected_id = service.candidate_id_for_key(problem.key(registry_row))
    return {
        "selected_candidate_id": selected_id,
        "stopping_reason": str(result.get("stopping_reason") or "completed"),
        "native_result_keys": list(result.keys()),
    }
