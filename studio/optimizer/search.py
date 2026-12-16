"""Adaptive Pareto Manufacturing Search, algorithm 7a.apms.1.

The search is a project-specific adaptation of diverse sampling, coordinate
neighborhoods, and bounded interaction trials. It is not NOMAD, ParEGO, SMAC,
or NSGA-II. A stopping reason is not a proof of global optimality.
"""

from __future__ import annotations

import time
from typing import Any, Callable

from studio.optimizer.cache import load_report, store_report
from studio.optimizer.compiler import compile_configuration
from studio.optimizer.constraints import post_slice_constraints, pre_slice_constraints, summarize_constraints
from studio.optimizer.contract import fingerprint
from studio.optimizer.flags import APMS_VERSION
from studio.optimizer.journal import cancel_requested, load_journal, save_journal
from studio.optimizer.objectives import objectives_from_sources, present_alternatives, required_keys, select_policy

Evaluate = Callable[[dict[str, Any]], dict[str, Any]]
NUMERIC = {"layer_height_mm", "wall_loops", "infill_density_pct", "top_shell_layers", "bottom_shell_layers"}
PAIRS = (
    ("layer_height_mm", "infill_density_pct"),
    ("layer_height_mm", "wall_generator"),
    ("layer_height_mm", "ironing_type"),
    ("wall_loops", "infill_density_pct"),
    ("layer_height_mm", "infill_pattern"),
    ("infill_pattern", "infill_density_pct"),
    ("ironing_type", "layer_height_mm"),
)


def _distance(left: dict[str, Any], right: dict[str, Any], domains: dict[str, list]) -> float:
    total = 0.0
    used = 0
    for name, domain in domains.items():
        if len(domain) <= 1:
            continue
        a, b = left.get(name), right.get(name)
        if a is None or b is None:
            continue
        used += 1
        if name in NUMERIC:
            span = float(max(domain)) - float(min(domain)) or 1.0
            total += abs(float(a) - float(b)) / span
        else:
            total += 0.0 if a == b else 1.0
    return total / used if used else 0.0


def _value(config: dict[str, Any], name: str):
    if name in {"ironing_type", "wall_generator", "enable_wrapping_detection", "interlocking_beam"}:
        return ((config.get("advanced_settings") or {}).get("overrides") or {}).get(name)
    return config.get(name)


def _assignment_from(baseline: dict[str, Any], updates: dict[str, Any], *, family: str, name: str) -> dict[str, Any]:
    compiled = compile_configuration(baseline, {**updates, "family": family, "name": name})
    compiled["baseline_shell_thickness_mm"] = dict(baseline.get("baseline_shell_thickness_mm") or baseline.get("shell_thickness_mm") or {})
    return compiled


def _pool(baseline: dict[str, Any], proposals: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, list]]:
    domains: dict[str, list] = {}
    pool = []
    seen = {baseline.get("configuration_fingerprint")}
    for row in proposals:
        if row.get("family") == "baseline":
            continue
        fp = row.get("configuration_fingerprint")
        if fp in seen:
            continue
        seen.add(fp)
        pool.append(row)
        for key in _changed_keys(baseline, row):
            value = _value(row, key)
            domains.setdefault(key, [])
            if value not in domains[key]:
                domains[key].append(value)
            base_value = _value(baseline, key)
            if base_value not in domains[key]:
                domains[key].append(base_value)
    return pool, domains


def _maximin(pool: list[dict[str, Any]], chosen: list[dict[str, Any]], domains: dict[str, list], count: int) -> list[dict[str, Any]]:
    picked = []
    remaining = list(pool)
    while remaining and len(picked) < count:
        best = None
        best_dist = -1.0
        for cand in remaining:
            dist = min(_distance(cand, other, domains) for other in chosen + picked)
            if dist > best_dist + 1e-9:
                best = cand
                best_dist = dist
        if best is None or best_dist < 1e-6:
            break
        picked.append(best)
        remaining.remove(best)
    return picked


def _changed_keys(baseline: dict[str, Any], config: dict[str, Any]) -> list[str]:
    keys = []
    for name in ("layer_height_mm", "wall_loops", "infill_density_pct", "infill_pattern", "brim_type", "support_strategy"):
        if config.get(name) != baseline.get(name):
            keys.append(name)
    for name in ("ironing_type", "wall_generator"):
        if _value(config, name) != _value(baseline, name):
            keys.append(name)
    return keys


def _interactions(baseline: dict[str, Any], evaluated: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """Try a pair even when one of the single changes was dominated."""
    singles = []
    for row in evaluated:
        config = row.get("full_config")
        if not config or row.get("family") in {"baseline", "interaction"}:
            continue
        keys = _changed_keys(baseline, config)
        if len(keys) == 1 and row.get("verified"):
            time_s = ((row.get("objectives") or {}).get("time_s") or {}).get("value")
            singles.append((keys[0], config, time_s if time_s is not None else 1e18))
    out = []
    seen = set()
    for left_name, right_name in PAIRS:
        lefts = [item for item in singles if item[0] == left_name]
        rights = [item for item in singles if item[0] == right_name]
        if not lefts or not rights:
            continue
        lefts.sort(key=lambda item: item[2])
        rights.sort(key=lambda item: item[2], reverse=True)
        left = lefts[0][1]
        right = rights[0][1]
        updates = {}
        for name in (left_name, right_name):
            source = left if name == left_name else right
            if name in {"ironing_type", "wall_generator"}:
                updates[name] = _value(source, name)
            else:
                updates[name] = source.get(name)
        compiled = _assignment_from(baseline, updates, family="interaction", name=f"{left_name}+{right_name}")
        fp = compiled["configuration_fingerprint"]
        if fp in seen:
            continue
        seen.add(fp)
        out.append(compiled)
        if len(out) >= limit:
            break
    return out


def _neighbors(baseline: dict[str, Any], incumbent: dict[str, Any], pool: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    wanted = []
    incumbent_keys = set(_changed_keys(baseline, incumbent))

    def adjacency(cand: dict[str, Any]) -> float:
        keys = _changed_keys(baseline, cand)
        if len(keys) != 1 or keys[0] not in NUMERIC:
            return 1.0
        return abs(float(_value(cand, keys[0])) - float(_value(incumbent, keys[0]) or 0.0))

    for cand in sorted(pool, key=adjacency):
        keys = _changed_keys(baseline, cand)
        if len(keys) != 1:
            continue
        if keys[0] in incumbent_keys:
            continue
        updates = {}
        name = keys[0]
        if name in {"ironing_type", "wall_generator"}:
            updates[name] = _value(cand, name)
        else:
            updates[name] = cand.get(name)
        for kept in incumbent_keys:
            if kept in {"ironing_type", "wall_generator"}:
                updates[kept] = _value(incumbent, kept)
            else:
                updates[kept] = incumbent.get(kept)
        compiled = _assignment_from(baseline, updates, family="neighborhood", name="neighborhood")
        wanted.append(compiled)
        if len(wanted) >= limit:
            break
    return wanted


def _evidence_report(raw: dict[str, Any]) -> dict[str, Any]:
    inspection = raw.get("toolpath_inspection")
    if not isinstance(inspection, dict) or "support_extrusion_segments" not in inspection:
        inspection = None
    return {
        "verified": bool(raw.get("verified")),
        "stats": dict(raw.get("stats") or {}),
        "toolpath_inspection": inspection,
        "applied_settings": raw.get("applied_settings") if isinstance(raw.get("applied_settings"), dict) else None,
        "toolpath_partial": bool(raw.get("toolpath_partial")),
        "ignored_settings": list(raw.get("ignored_settings") or []),
    }


def run_apms(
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
    ablate: dict[str, bool] | None = None,
) -> dict[str, Any]:
    features = features or {}
    ablate = dict(ablate or {})
    started = time.perf_counter()
    journal = load_journal(project, context_fingerprint) if project is not None and context_fingerprint else {
        "evaluations": {}, "rejected": [], "proposals": [], "budget": {}, "stopping_reason": None, "registry": {}, "pending": [],
    }
    registry: dict[str, dict[str, Any]] = dict(journal.get("registry") or {})
    baseline = next((row for row in proposals if row.get("family") == "baseline"), proposals[0])
    if not baseline.get("configuration_fingerprint"):
        baseline = compile_configuration(baseline, {"family": "baseline", "name": "baseline"})
    baseline["baseline_shell_thickness_mm"] = dict(baseline.get("shell_thickness_mm") or {})
    pool, domains = _pool(baseline, proposals)
    allocation = dict(budget.get("allocation") or {"baseline": 1, "diverse": max(0, int(budget["max_trials"]) - 1), "neighborhood": 0, "interaction": 0})
    if ablate.get("disable_diverse"):
        allocation["diverse"] = 0
    if ablate.get("disable_neighborhood"):
        allocation["neighborhood"] = 0
    if ablate.get("disable_interaction"):
        allocation["interaction"] = 0
    phases = ["baseline", "diverse", "neighborhood", "interaction"]
    covered = []
    seen_keys: set[str] = set()
    for cand in pool:
        keys = _changed_keys(baseline, cand)
        if len(keys) == 1 and keys[0] not in seen_keys:
            covered.append(cand)
            seen_keys.add(keys[0])
    rest = _maximin([cand for cand in pool if cand not in covered], [baseline, *covered], domains, max(0, len(pool)))
    diverse_pool = covered + rest

    def register(config: dict[str, Any]) -> str:
        fp = str(config.get("configuration_fingerprint") or fingerprint(config))
        config["configuration_fingerprint"] = fp
        registry[fp] = config
        return fp

    resuming = bool(
        journal.get("search_state")
        and journal.get("stopping_reason") in {None, "cancelled", "discretionary_time_exhausted", "remaining_budget_too_small"}
    )
    if resuming:
        state = dict(journal["search_state"])
        phase_counts = {name: int((state.get("phase_counts") or {}).get(name, 0)) for name in phases}
        family_misses = {str(k): int(v) for k, v in (state.get("family_misses") or {}).items()}
        made_interaction = bool(state.get("made_interaction", False))
        made_neighborhood = bool(state.get("made_neighborhood", False))
        new_trials = int(state.get("new_trials", 0))
        reused = int(state.get("reused", 0))
        screened = int(state.get("screened", 0))
        rows = []
        for item in journal.get("rows_state") or []:
            row = dict(item)
            fp_item = row.get("fingerprint")
            if fp_item and fp_item in registry:
                row["full_config"] = registry[fp_item]
            if fp_item and project is not None and row.get("counts_as_trial"):
                cached_rep = load_report(project, str(fp_item))
                if cached_rep is not None:
                    row["report"] = cached_rep
            rows.append(row)
        queue = []
        for entry in journal.get("pending") or []:
            if isinstance(entry, dict):
                e_fp = entry.get("fingerprint")
                e_phase = str(entry.get("phase") or "diverse")
                if e_fp and e_fp in registry:
                    queue.append((e_phase, registry[e_fp]))
            elif isinstance(entry, str) and entry in registry:
                queue.append(("diverse", registry[entry]))
    else:
        queue = [("baseline", baseline)]
        if not ablate.get("disable_diverse"):
            queue.extend(("diverse", row) for row in diverse_pool[: allocation["diverse"] + allocation["neighborhood"] + allocation["interaction"]])
        rows = []
        new_trials = 0
        reused = 0
        screened = 0
        family_misses = {}
        phase_counts = {name: 0 for name in phases}
        made_interaction = False
        made_neighborhood = False

    stopping = "candidates_exhausted"

    def elapsed() -> float:
        return time.perf_counter() - started

    def _persist_journal() -> None:
        if project is None or not context_fingerprint:
            return
        for _, q_row in queue:
            register(q_row)
        journal["registry"] = dict(registry)
        journal["pending"] = [{"phase": q_phase, "fingerprint": register(q_row)} for q_phase, q_row in queue]
        journal["rows_state"] = [{k: v for k, v in r.items() if k not in {"full_config", "report"}} for r in rows]
        journal["search_state"] = {
            "phase_counts": dict(phase_counts),
            "family_misses": dict(family_misses),
            "made_interaction": made_interaction,
            "made_neighborhood": made_neighborhood,
            "new_trials": new_trials,
            "reused": reused,
            "screened": screened,
        }
        journal["algorithm"] = APMS_VERSION
        save_journal(project, journal)

    while queue:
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
        phase, config = queue.pop(0)
        family = str(config.get("family") or phase)
        if family_misses.get(family, 0) >= 2 and phase == "neighborhood":
            _persist_journal()
            continue
        fp = register(config)
        if fp in {row.get("fingerprint") for row in rows}:
            _persist_journal()
            continue
        if phase_counts[phase] >= allocation.get(phase, 0) and phase != "baseline":
            _persist_journal()
            continue
        pre = summarize_constraints(pre_slice_constraints(config, brief, geometry=features, printer=printer))
        screened += 1
        if not pre["passed"] and not ablate.get("disable_prescreen"):
            journal.setdefault("rejected", []).append({"fingerprint": fp, "reason": pre["status"]})
            rows.append({"fingerprint": fp, "family": family, "name": config.get("name"), "verified": False, "fidelity": "screen", "constraints": pre, "objectives": {}, "config": _public_config(config), "full_config": config, "counts_as_trial": False})
            phase_counts[phase] += 1
            _persist_journal()
            continue
        cached = (journal.get("evaluations") or {}).get(fp)
        cached_raw = cache_load(fp) if cache_load is not None else None
        if cached and cached.get("fidelity") == "verified":
            reused += 1
            restored = dict(cached)
            restored["full_config"] = registry.get(fp, config)
            if project is not None:
                cached_rep = load_report(project, fp)
                if cached_rep is not None:
                    restored["report"] = cached_rep
            rows.append(restored)
            phase_counts[phase] += 1
            _persist_journal()
            continue
        if cached_raw is not None:
            raw = cached_raw
            reused += 1
            counted = False
        else:
            try:
                raw = evaluate(config) or {}
            except Exception as exc:
                raw = {"verified": False, "error": str(exc)}
            counted = True
            new_trials += 1
            if cache_store is not None:
                cache_store(fp, {key: value for key, value in raw.items() if key != "report"})
        if project is not None and isinstance(raw.get("report"), dict):
            store_report(project, fp, raw["report"])
        report = _evidence_report(raw)
        post = summarize_constraints(pre["results"] + post_slice_constraints(config, brief, report))
        record = {
            "fingerprint": fp,
            "family": family,
            "phase": phase,
            "name": config.get("name"),
            "verified": bool(raw.get("verified")) and post["passed"],
            "fidelity": "verified" if raw.get("verified") and post["passed"] else "provisional",
            "constraints": post,
            "objectives": objectives_from_sources(
                layer_height_mm=config.get("layer_height_mm"), mesh=mesh, stats=report["stats"],
                inspection=report["toolpath_inspection"] or {}, load_direction=load_direction,
                prediction_error_ratio=prediction_error_ratio,
            ),
            "calibration_fingerprint": config.get("calibration_fingerprint"),
            "config": _public_config(config),
            "full_config": config,
            "error": raw.get("error"),
            "eval_seconds": raw.get("eval_seconds"),
            "counts_as_trial": counted,
            "report": raw.get("report"),
        }
        if not post["passed"]:
            record["verified"] = False
        rows.append(record)
        journal.setdefault("evaluations", {})[fp] = {key: value for key, value in record.items() if key not in {"full_config", "report"}}
        phase_counts[phase] += 1
        if phase != "baseline" and not record["verified"]:
            family_misses[family] = family_misses.get(family, 0) + 1
        elif record["verified"] and phase != "baseline":
            family_misses[family] = 0
        if not made_neighborhood and not ablate.get("disable_neighborhood") and phase_counts["diverse"] >= allocation.get("diverse", 0) and allocation["neighborhood"]:
            incumbent = _best_verified(rows) or baseline
            neighbors = _neighbors(baseline, incumbent, pool, allocation["neighborhood"])
            for nrow in neighbors:
                register(nrow)
            queue = [("neighborhood", row) for row in neighbors] + queue
            made_neighborhood = True
        if not made_interaction and not ablate.get("disable_interaction") and allocation["interaction"] and phase_counts["diverse"] >= allocation.get("diverse", 0):
            interactions = _interactions(baseline, rows, allocation["interaction"])
            for irow in interactions:
                register(irow)
            queue.extend(("interaction", row) for row in interactions)
            made_interaction = True
        _persist_journal()

    if new_trials >= int(budget["max_trials"]):
        stopping = "trial_budget_exhausted"
    elif not queue and stopping == "candidates_exhausted":
        stopping = "search_complete"
    decision = select_policy(rows, objective, baseline.get("configuration_fingerprint"))
    decision["rows"] = rows
    selected = decision.get("selected")
    if selected and selected.get("fingerprint") not in registry and selected.get("full_config"):
        registry[selected["fingerprint"]] = selected["full_config"]
    journal["budget"] = {
        "new_trials": new_trials,
        "screened": screened,
        "reused": reused,
        "elapsed_s": round(elapsed(), 4),
        "max_trials": budget["max_trials"],
        "discretionary_seconds": budget["discretionary_seconds"],
        "phase_counts": phase_counts,
        "allocation": allocation,
    }
    journal["stopping_reason"] = stopping
    journal["algorithm"] = APMS_VERSION
    _persist_journal()
    return {
        "engine": "apms",
        "algorithm": APMS_VERSION,
        "status": "cancelled" if stopping == "cancelled" and selected is None else ("selected" if selected else "constraints_unmet"),
        "stopping_reason": stopping,
        "optimality": "not_claimed",
        "objective": objective,
        "selected": selected,
        "frontier": decision.get("frontier") or [],
        "alternatives": rows,
        "presentation": present_alternatives(decision),
        "reason": decision.get("reason"),
        "budget": journal["budget"],
        "baseline_fingerprint": baseline.get("configuration_fingerprint"),
        "registry": registry,
    }


def _public_config(config: dict[str, Any]) -> dict[str, Any]:
    return {key: config.get(key) for key in (
        "name", "family", "layer_height_mm", "wall_loops", "top_shell_layers", "bottom_shell_layers",
        "infill_density_pct", "infill_pattern", "material", "nozzle_mm", "support_strategy", "supports",
        "configuration_fingerprint", "shell_thickness_mm",
    )}


def _best_verified(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    verified = [row for row in rows if row.get("verified") and row.get("full_config")]
    if not verified:
        return None
    def time_of(row: dict[str, Any]) -> float:
        value = ((row.get("objectives") or {}).get("time_s") or {}).get("value")
        return float(value) if value is not None else 1e18
    return min(verified, key=time_of)["full_config"]
