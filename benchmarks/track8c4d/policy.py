"""Executable three-candidate policy and optional fourth exploratory arm."""
from __future__ import annotations

from typing import Any, Callable


def three_candidate_policy(
    baseline_pattern: str,
    allowed_alternatives: tuple[str, ...] | list[str] = ("cubic", "grid"),
    *,
    locked_pattern: str | None = None,
) -> dict[str, Any]:
    baseline = str(baseline_pattern or "").strip().lower()
    if locked_pattern:
        locked = str(locked_pattern).strip().lower()
        if baseline and locked != baseline:
            return {"candidates": [locked], "skipped": True, "reason": "lock_conflict"}
        return {"candidates": [locked or baseline], "skipped": True, "reason": "locked_pattern"}
    ordered = [baseline] if baseline else []
    for pattern in allowed_alternatives:
        key = str(pattern or "").strip().lower()
        if key and key not in ordered:
            ordered.append(key)
        if len(ordered) >= 3:
            break
    if len(ordered) < 2:
        return {"candidates": ordered, "skipped": True, "reason": "no_eligible_alternative"}
    return {"candidates": ordered[:3], "skipped": False, "reason": None}


def fourth_option_allowed(brief: dict[str, Any] | None) -> bool:
    brief = brief or {}
    return bool(brief.get("allow_reduced_walls") and brief.get("allow_coarser_layers") and not brief.get("structural") and not brief.get("fit_critical") and not brief.get("locked"))


def _permission_veto(row: dict[str, Any], brief: dict[str, Any] | None) -> str | None:
    brief = brief or {}
    walls = row.get("wall_loops")
    layer = row.get("layer_height_mm")
    if walls is not None and int(walls) < 3 and not brief.get("allow_reduced_walls"):
        return "reduced_walls_not_permitted"
    if layer is not None and float(layer) > 0.20 + 1e-9 and not brief.get("allow_coarser_layers"):
        return "coarser_layers_not_permitted"
    return None


def execute_three_candidate(
    observations: dict[str, dict[str, Any]],
    *,
    baseline_pattern: str = "gyroid",
    evaluate: Callable[[str], dict[str, Any]] | None = None,
    brief: dict[str, Any] | None = None,
) -> dict[str, Any]:
    policy = three_candidate_policy(baseline_pattern)
    log = []
    for pattern in policy["candidates"]:
        observed = dict(evaluate(pattern) if evaluate else observations.get(pattern) or {"status": "MISSING", "duration_s": None})
        veto = _permission_veto(observed, brief)
        if veto and observed.get("status") == "SUCCEEDED":
            observed["vetoed"] = True
            observed["veto_reason"] = veto
        if observed.get("status") == "MISSING":
            observed["missing_arm"] = True
        log.append({"pattern": pattern, **observed})
    feasible = [row for row in log if row.get("status") == "SUCCEEDED" and row.get("duration_s") is not None and not row.get("vetoed")]
    if not feasible:
        return {"selection_status": "ABSTAINED", "selected": None, "evaluations": log, "fastest_observed": None}
    native = min(feasible, key=lambda row: float(row["duration_s"]))
    fastest = min((row for row in log if row.get("duration_s") is not None), key=lambda row: float(row["duration_s"]), default=None)
    return {
        "selection_status": "FEASIBLE_CONFIGURATION_SELECTED",
        "selected": native,
        "fastest_observed": fastest,
        "evaluations": log,
        "native_selected_pattern": native.get("pattern"),
    }
