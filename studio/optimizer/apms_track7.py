"""Frozen Track 7 APMS (`7.apms.1`) for benchmark comparison.

This module is the search behavior shipped in commit fd25ce6. Production calls
`studio.optimizer.search.run_apms` (`7a.apms.1`). Do not import this module
from the preparation path.
"""

from __future__ import annotations

import time
from typing import Any, Callable

from studio.optimizer.constraints import post_slice_constraints, pre_slice_constraints, summarize_constraints
from studio.optimizer.journal import cancel_requested, load_journal, save_journal
from studio.optimizer.objectives import objectives_from_sources, present_alternatives, required_keys, select_policy

Evaluate = Callable[[dict[str, Any]], dict[str, Any]]


def _merge_configs(baseline: dict[str, Any], left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any] | None:
    """Combine two single-parameter improvements. This is a screening step, not a proof of an interaction."""
    from studio.optimizer.compiler import configuration_fingerprint

    merged = dict(baseline)
    changed = False
    for key in ("layer_height_mm", "wall_loops", "infill_density_pct", "infill_pattern", "seam_position", "brim_type", "support_strategy"):
        base = baseline.get(key)
        if left.get(key) != base:
            merged[key] = left.get(key)
            changed = True
        elif right.get(key) != base:
            merged[key] = right.get(key)
            changed = True
    if not changed:
        return None
    merged["family"] = "interaction"
    merged["name"] = "interaction"
    merged["configuration_fingerprint"] = configuration_fingerprint(merged)
    return merged


def _schedule(proposals: list[dict[str, Any]]) -> list[dict[str, Any]]:
    baseline = [row for row in proposals if row.get("family") == "baseline"]
    families: list[str] = []
    for row in proposals:
        family = str(row.get("family") or "other")
        if family not in {"baseline", "interaction"} and family not in families:
            families.append(family)
    diverse = []
    for family in families:
        diverse.append(next(row for row in proposals if row.get("family") == family))
    interaction = [row for row in proposals if row.get("family") == "interaction"]
    return baseline + diverse + interaction


def run_track7_apms(
    proposals: list[dict[str, Any]],
    evaluate: Evaluate,
    *,
    objective: str,
    budget: dict[str, Any],
    brief: Any,
    features: dict[str, Any] | None = None,
    printer: dict[str, Any] | None = None,
    mesh: Any = None,
    project: Any = None,
    context_fingerprint: str = "",
    cancel_event: Any = None,
    estimate_seconds: float | None = None,
    load_direction: str | None = None,
    prediction_error_ratio: float | None = None,
    cache_load: Callable[[str], dict[str, Any] | None] | None = None,
    cache_store: Callable[[str, dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    features = features or {}
    started = time.perf_counter()
    journal = load_journal(project, context_fingerprint) if project is not None and context_fingerprint else {
        "evaluations": {}, "rejected": [], "proposals": [], "budget": {}, "stopping_reason": None, "rng_state": None,
    }
    order = _schedule(proposals)
    queue = list(order)
    baseline_config = next((row for row in order if row.get("family") == "baseline"), order[0] if order else None)
    improvers: list[dict[str, Any]] = []
    journal["proposals"] = [row.get("configuration_fingerprint") for row in order]
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    new_trials = 0
    screened = 0
    reused = 0
    frontier_sets: list[tuple[str, ...]] = []
    stagnant = 0
    unhelpful: set[str] = set()
    stopping = "candidates_exhausted"
    baseline_fp = next((row.get("configuration_fingerprint") for row in order if row.get("family") == "baseline"), None)

    def elapsed() -> float:
        return time.perf_counter() - started

    def frontier_key() -> tuple[str, ...]:
        from studio.optimizer.objectives import nondominated

        verified = [row for row in rows if row.get("verified") and row.get("constraints", {}).get("passed")]
        front = nondominated(verified, required_keys(objective))
        return tuple(sorted(str(row.get("fingerprint")) for row in front))

    while queue:
        config = queue.pop(0)
        family = str(config.get("family") or "other")
        if family in unhelpful and family != "interaction":
            journal["rejected"].append({"fingerprint": config.get("configuration_fingerprint"), "reason": f"No further {family} candidate was queued after it missed the frontier."})
            continue
        fp = str(config.get("configuration_fingerprint"))
        if fp in seen:
            continue
        seen.add(fp)
        if cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)():
            stopping = "cancelled"
            break
        if project is not None and cancel_requested(project):
            stopping = "cancelled"
            break
        if new_trials >= int(budget["max_trials"]):
            stopping = "trial_budget_exhausted"
            break
        if new_trials > 0 and elapsed() >= float(budget["discretionary_seconds"]):
            stopping = "discretionary_time_exhausted"
            break
        if new_trials > 0 and estimate_seconds and (float(budget["discretionary_seconds"]) - elapsed()) < float(estimate_seconds):
            stopping = "remaining_budget_too_small"
            break

        pre = summarize_constraints(pre_slice_constraints(config, brief, geometry=features, printer=printer))
        screened += 1
        if not pre["passed"]:
            journal["rejected"].append({"fingerprint": fp, "reason": pre["status"], "constraints": pre["results"]})
            rows.append({
                "fingerprint": fp,
                "family": family,
                "name": config.get("name"),
                "verified": False,
                "fidelity": "screen",
                "constraints": pre,
                "objectives": {},
                "config": config,
                "counts_as_trial": False,
            })
            continue

        cached = journal["evaluations"].get(fp)
        cached_raw = cache_load(fp) if cache_load is not None else None
        if cached and cached.get("fidelity") == "verified":
            reused += 1
            rows.append(cached)
            continue
        if cached_raw is not None:
            raw = cached_raw
            reused += 1
        else:
            try:
                raw = evaluate(config) or {}
            except Exception as exc:
                raw = {"verified": False, "error": str(exc), "fidelity": "failed"}
            if cache_store is not None:
                cache_store(fp, {key: value for key, value in raw.items() if key != "report"})
            new_trials += 1
        stats = dict(raw.get("stats") or {})
        inspection = dict(raw.get("toolpath_inspection") or {})
        report = {
            "verified": bool(raw.get("verified")),
            "stats": stats,
            "toolpath_inspection": inspection,
            "applied_settings": raw.get("applied_settings") if isinstance(raw.get("applied_settings"), dict) else None,
            "ignored_settings": list(raw.get("ignored_settings") or []),
            "settings_checked": bool(raw.get("settings_checked")),
            "toolpath_partial": bool(raw.get("toolpath_partial")),
        }
        post = summarize_constraints(pre["results"] + post_slice_constraints(config, brief, report))
        record = {
            "fingerprint": fp,
            "family": family,
            "name": config.get("name"),
            "verified": bool(raw.get("verified")) and post["passed"],
            "fidelity": "verified" if raw.get("verified") and post["passed"] else str(raw.get("fidelity") or "provisional"),
            "constraints": post,
            "objectives": objectives_from_sources(
                layer_height_mm=config.get("layer_height_mm"),
                mesh=mesh,
                stats=stats,
                inspection=inspection,
                load_direction=load_direction,
                prediction_error_ratio=prediction_error_ratio,
            ),
            "calibration_fingerprint": config.get("calibration_fingerprint"),
            "config": {key: config.get(key) for key in ("name", "family", "layer_height_mm", "wall_loops", "infill_density_pct", "infill_pattern", "material", "nozzle_mm")},
            "error": raw.get("error"),
            "eval_seconds": raw.get("eval_seconds"),
            "counts_as_trial": cached_raw is None,
            "report": raw.get("report"),
        }
        # A slicer success that still fails a hard constraint is not verified for selection.
        if not post["passed"]:
            record["verified"] = False
            record["fidelity"] = "provisional" if raw.get("verified") else record["fidelity"]
        before = frontier_key()
        rows.append(record)
        stored = {key: value for key, value in record.items() if key not in {"config", "report"}}
        stored["config"] = record["config"]
        journal["evaluations"][fp] = stored
        after = frontier_key()
        frontier_sets.append(after)
        if before == after and family != "baseline":
            stagnant += 1
            unhelpful.add(family)
        else:
            stagnant = 0
            if family != "baseline" and record.get("verified") and baseline_config is not None:
                improvers.append(config)
                if len(improvers) >= 2 and sum(1 for item in queue if item.get("family") == "interaction") < 3:
                    merged = _merge_configs(baseline_config, improvers[-2], improvers[-1])
                    if merged is not None and merged["configuration_fingerprint"] not in seen:
                        queue.insert(0, merged)
        if stagnant >= 3 and not any(item.get("family") == "interaction" for item in queue):
            stopping = "stagnation"
            break

    decision = select_policy(rows, objective, baseline_fp)
    decision["rows"] = rows
    presentation = present_alternatives(decision)
    journal["budget"] = {
        "new_trials": new_trials,
        "screened": screened,
        "reused": reused,
        "elapsed_s": round(elapsed(), 4),
        "max_trials": budget["max_trials"],
        "discretionary_seconds": budget["discretionary_seconds"],
    }
    journal["stopping_reason"] = stopping
    journal["frontier"] = [row.get("fingerprint") for row in decision.get("frontier") or []]
    journal["pending"] = []
    journal["rng_state"] = None
    if project is not None and context_fingerprint:
        save_journal(project, journal)
    selected = decision["selected"]
    return {
        "engine": "apms",
        "algorithm": "apms-1",
        "status": "cancelled" if stopping == "cancelled" and selected is None else ("selected" if selected else "constraints_unmet"),
        "stopping_reason": stopping,
        "optimality": "not_claimed",
        "objective": objective,
        "selected": selected,
        "frontier": decision.get("frontier") or [],
        "alternatives": rows,
        "presentation": presentation,
        "reason": decision.get("reason"),
        "budget": journal["budget"],
        "baseline_fingerprint": baseline_fp,
    }
