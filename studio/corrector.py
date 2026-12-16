"""Bounded closed-loop critique and correction with best-candidate preservation."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any, Callable

CORRECTION_BUDGETS: dict[str, int] = {
    "quick": 0,
    "standard": 1,
    "exceptional": 3,
}

ALLOWED_CORRECTION_ACTIONS = frozenset(
    {
        "none",
        "try_alternate_seed",
        "try_alternate_backend",
        "run_max_resolution",
        "less_destructive_repair",
        "adjust_orientation",
        "cad_cursor_handoff",
    }
)

_SEVERITY_RANK = {"none": 0, "minor": 1, "major": 2, "critical": 3}


def derive_candidate_seeds(base_seed: int, count: int, *, salt: str = "track5") -> list[int]:
    """Deterministically derive candidate seeds instead of hardcoding fixed seeds."""
    seeds: list[int] = []
    for idx in range(max(1, count)):
        if idx == 0:
            seeds.append(int(base_seed))
            continue
        digest = hashlib.sha256(f"{salt}:{base_seed}:{idx}".encode("utf-8")).hexdigest()
        val = (int(digest[:8], 16) % 900000) + 100
        if val in seeds:
            val += idx + 1
        seeds.append(val)
    return seeds


def correction_budget(quality_mode: str) -> int:
    return CORRECTION_BUDGETS.get(quality_mode.lower().strip(), 1)


def select_correction_action(
    critic_report: dict[str, Any],
    candidate: dict[str, Any],
    *,
    attempted_actions: list[str] | None = None,
) -> str:
    """Choose a safe allowlisted correction action from a critic report and candidate state."""
    from studio.critic import is_critic_qualified

    if not is_critic_qualified(critic_report):
        return "none"
    rec = str(critic_report.get("recommended_correction") or "none").strip()
    if rec not in ALLOWED_CORRECTION_ACTIONS:
        rec = "none"
    tried = set(attempted_actions or [])

    severity = str(critic_report.get("severity") or "none").lower()
    mandatory = list(critic_report.get("mandatory_requirements_failed") or [])
    if severity in {"none", "minor"} and not critic_report.get("confirmed_findings") and not mandatory:
        return "none"

    if rec != "none" and rec not in tried:
        if rec == "run_max_resolution" and candidate.get("quality") == "final":
            pass
        else:
            return rec

    # Deterministic fallback progression within allowlisted actions.
    model = str(candidate.get("model") or "trellis2").lower()
    if candidate.get("quality") != "final" and "run_max_resolution" not in tried:
        return "run_max_resolution"
    if "try_alternate_backend" not in tried and model in {"trellis2", "pixal3d"}:
        return "try_alternate_backend"
    if "try_alternate_seed" not in tried:
        return "try_alternate_seed"
    return "none"


def is_candidate_improvement(
    original: dict[str, Any],
    original_eval: dict[str, Any],
    revised: dict[str, Any],
    revised_eval: dict[str, Any],
) -> tuple[bool, str]:
    """Decide whether `revised` strictly improves on `original` without regressions."""
    if not revised.get("eligible"):
        return False, f"Revised candidate is ineligible ({revised.get('readiness')})."

    # Never accept a candidate with worse repair fidelity tier.
    fid_rank = {
        "NO_MEANINGFUL_DAMAGE": 0,
        "MINOR_ACCEPTABLE_CHANGES": 1,
        "REVIEW_REQUIRED": 2,
        "FIDELITY_NOT_ASSESSED": 3,
        "UNACCEPTABLE_RECONSTRUCTION": 4,
    }
    orig_fid = fid_rank.get(str(original.get("design_fidelity_status")), 3)
    rev_fid = fid_rank.get(str(revised.get("design_fidelity_status")), 3)
    if rev_fid > orig_fid:
        return False, f"Repair fidelity regressed from {original.get('design_fidelity_status')} to {revised.get('design_fidelity_status')}."

    # Check mandatory feature requirements independently before aggregate severity/counts.
    from studio.critic import is_critic_qualified

    if original_eval.get("available") and revised_eval.get("available") and is_critic_qualified(original_eval) and is_critic_qualified(revised_eval):
        orig_mand_fail = set(original_eval.get("mandatory_requirements_failed") or [])
        rev_mand_fail = set(revised_eval.get("mandatory_requirements_failed") or [])
        new_mand_fail = rev_mand_fail - orig_mand_fail
        if new_mand_fail:
            return False, f"Revised candidate introduced new mandatory requirement failure(s): {sorted(new_mand_fail)}."
        if len(rev_mand_fail) < len(orig_mand_fail):
            return True, f"Resolved mandatory requirement failure(s): {sorted(orig_mand_fail - rev_mand_fail)}."

        orig_sev = _SEVERITY_RANK.get(str(original_eval.get("severity", "none")), 0)
        rev_sev = _SEVERITY_RANK.get(str(revised_eval.get("severity", "none")), 0)
        orig_cnt = len(original_eval.get("confirmed_findings") or [])
        rev_cnt = len(revised_eval.get("confirmed_findings") or [])
        if rev_sev > orig_sev:
            return False, f"Visual defect severity worsened ({original_eval.get('severity')} -> {revised_eval.get('severity')})."
        if rev_sev < orig_sev or rev_cnt < orig_cnt:
            return True, f"Reduced confirmed visual defects ({orig_cnt} -> {rev_cnt}, severity {original_eval.get('severity')} -> {revised_eval.get('severity')})."
        if rev_cnt > orig_cnt:
            return False, f"New visual defects appeared ({orig_cnt} -> {rev_cnt})."

    # Fallback to observed-view reference fidelity if visual severity tied.
    orig_iou = float((original.get("reference_fidelity") or {}).get("observed_view_silhouette_iou", 0.0))
    rev_iou = float((revised.get("reference_fidelity") or {}).get("observed_view_silhouette_iou", 0.0))
    if rev_iou > orig_iou + 0.02:
        return True, f"Improved observed-view silhouette IoU ({orig_iou:.3f} -> {rev_iou:.3f})."
    return False, "No measurable improvement over original candidate; preserving original."


def run_bounded_correction_loop(
    project: Path,
    initial_candidate: dict[str, Any],
    initial_eval: dict[str, Any],
    *,
    quality_mode: str,
    apply_action_fn: Callable[[str, dict[str, Any], int], dict[str, Any] | None],
    evaluate_fn: Callable[[dict[str, Any]], dict[str, Any]],
    cancel_event: Any = None,
) -> dict[str, Any]:
    """Run bounded critique-and-correction passes, always preserving the strongest candidate."""
    budget = correction_budget(quality_mode)
    best_cand = initial_candidate
    best_eval = initial_eval
    history: list[dict[str, Any]] = []
    attempted_actions: list[str] = []

    for iteration in range(1, budget + 1):
        if cancel_event is not None and cancel_event.is_set():
            break
        severity = str(best_eval.get("severity") or "none").lower()
        if severity in {"none", "minor"} and not best_eval.get("confirmed_findings"):
            break

        action = select_correction_action(best_eval, best_cand, attempted_actions=attempted_actions)
        if action in {"none", "cad_cursor_handoff"}:
            break
        attempted_actions.append(action)

        started = time.perf_counter()
        revised_cand = apply_action_fn(action, best_cand, iteration)
        if revised_cand is None or revised_cand.get("unsupported_action"):
            reason = (
                str(revised_cand.get("reason") or f"Action '{action}' is unsupported for this project.")
                if isinstance(revised_cand, dict)
                else "Correction action produced no candidate."
            )
            history.append(
                {
                    "iteration": iteration,
                    "original_candidate_id": best_cand.get("candidate_id"),
                    "revised_candidate_id": None,
                    "action": action,
                    "unsupported": bool(isinstance(revised_cand, dict) and revised_cand.get("unsupported_action")),
                    "deficiency": best_eval.get("confirmed_findings"),
                    "accepted": False,
                    "reason": reason,
                    "elapsed_s": round(time.perf_counter() - started, 2),
                }
            )
            continue

        revised_eval = evaluate_fn(revised_cand) if revised_cand.get("eligible") else {"available": False, "review_status": "unavailable"}
        accepted, reason = is_candidate_improvement(best_cand, best_eval, revised_cand, revised_eval)
        if not accepted:
            revised_cand["rejected_by_correction_guard"] = True
        history.append(
            {
                "iteration": iteration,
                "original_candidate_id": best_cand.get("candidate_id"),
                "revised_candidate_id": revised_cand.get("candidate_id"),
                "action": action,
                "deficiency": best_eval.get("confirmed_findings"),
                "post_eval_status": revised_eval.get("review_status"),
                "post_eval_severity": revised_eval.get("severity"),
                "accepted": accepted,
                "reason": reason,
                "elapsed_s": round(time.perf_counter() - started, 2),
            }
        )
        if accepted:
            best_cand = revised_cand
            best_eval = revised_eval

    rep_dir = project / "reports"
    rep_dir.mkdir(parents=True, exist_ok=True)
    summary = {
        "quality_mode": quality_mode,
        "budget": budget,
        "iterations_run": len(history),
        "initial_candidate_id": initial_candidate.get("candidate_id"),
        "selected_candidate_id": best_cand.get("candidate_id"),
        "geometry_sha256": best_cand.get("stl_sha256") or (best_eval or {}).get("geometry_sha256"),
        "improved": best_cand.get("candidate_id") != initial_candidate.get("candidate_id"),
        "history": history,
    }
    (rep_dir / "correction_history.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return {"best_candidate": best_cand, "best_eval": best_eval, "correction_summary": summary}
