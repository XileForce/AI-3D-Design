"""Adaptive Pareto Manufacturing Search, algorithm 7c.apms.1.

Cost-aware, multi-fidelity manufacturing search combining geometry-conditioned
parameter relevance, baseline-calibrated runtime estimation, Level 0-2 screening,
and adaptive stopping. Not NOMAD, ParEGO, SMAC, or NSGA-II.
"""

from __future__ import annotations

import time
from typing import Any, Callable

import numpy as np

from studio.optimizer.cache import load_report, store_report
from studio.optimizer.compiler import compile_configuration
from studio.optimizer.constraints import post_slice_constraints, pre_slice_constraints, summarize_constraints
from studio.optimizer.contract import fingerprint
from studio.optimizer.cost_model import recommend_automatic_effort, screen_candidate_multifidelity
from studio.optimizer.flags import APMS_VERSION
from studio.optimizer.geometry import classify_manufacturing_behavior, classify_parameter_relevance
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
    if not count or not remaining:
        return picked
    nearest = [min(_distance(cand, other, domains) for other in chosen) for cand in remaining]
    while remaining and len(picked) < count:
        best = 0
        best_dist = -1.0
        for index, dist in enumerate(nearest):
            if dist > best_dist + 1e-9:
                best = index
                best_dist = dist
        if best_dist < 1e-6:
            break
        selected = remaining.pop(best)
        nearest.pop(best)
        picked.append(selected)
        if len(picked) < count:
            nearest = [min(previous, _distance(candidate, selected, domains)) for candidate, previous in zip(remaining, nearest)]
    return picked


def _fixed_pool_maximin(pool, chosen, domains, count):
    if not pool or not count:
        return []
    configs = pool + chosen
    columns = []
    size = len(pool)
    for name, domain in domains.items():
        if len(domain) <= 1:
            continue
        values = [row.get(name) for row in configs]
        valid = np.asarray([value is not None for value in values])
        if name in NUMERIC:
            data = np.asarray([0. if value is None else float(value) for value in values])
            span = float(max(domain)) - float(min(domain)) or 1.
        else:
            data = np.asarray([domain.index(value) if value is not None else -1 for value in values])
            span = None
        columns.append((data, valid, span))

    def distance(index):
        total = np.zeros(size)
        applicable = np.zeros(size, dtype=int)
        for data, valid, span in columns:
            if not valid[index]:
                continue
            mask = valid[:size]
            applicable += mask
            difference = np.abs(data[:size] - data[index]) / span if span is not None else data[:size] != data[index]
            total += np.where(mask, difference, 0)
        return np.divide(total, applicable, out=total, where=applicable > 0)

    nearest = np.full(size, np.inf)
    for index in range(size, len(configs)):
        np.minimum(nearest, distance(index), out=nearest)
    picked = []
    for _ in range(min(size, count)):
        best, best_distance = None, -1.
        for index, score in enumerate(nearest):
            if score > best_distance + 1e-9:
                best, best_distance = index, score
        if best is None or best_distance < 1e-6:
            break
        picked.append(pool[best])
        np.minimum(nearest, distance(best), out=nearest)
        nearest[best] = -1.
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


def _interactions(
    baseline: dict[str, Any],
    evaluated: list[dict[str, Any]],
    limit: int,
    *,
    pool: list[dict[str, Any]] | None = None,
    reserve: bool = True,
) -> list[dict[str, Any]]:
    """Try a pair even when one of the single changes was dominated or not yet evaluated."""
    singles = []
    for row in evaluated:
        config = row.get("full_config")
        if not config or row.get("family") in {"baseline", "interaction"}:
            continue
        keys = _changed_keys(baseline, config)
        if len(keys) == 1 and row.get("verified"):
            time_s = ((row.get("objectives") or {}).get("time_s") or {}).get("value")
            singles.append((keys[0], config, time_s if time_s is not None else 1e18))
    pool_singles: list[tuple[str, dict[str, Any], float]] = []
    for cand in pool or []:
        keys = _changed_keys(baseline, cand)
        if len(keys) == 1:
            pool_singles.append((keys[0], cand, 1e17))
    out = []
    seen = set()

    def _emit(left_name: str, right_name: str, left: dict[str, Any], right: dict[str, Any]) -> None:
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
            return
        seen.add(fp)
        out.append(compiled)

    # Keep one slot for a combination that is not the best single on both axes.
    # Individually dominated settings can still be the useful pair.
    reserved = 1 if reserve and limit >= 2 else 0
    primary_limit = max(0, limit - reserved)
    for left_name, right_name in PAIRS:
        if len(out) >= primary_limit:
            break
        lefts = [item for item in singles if item[0] == left_name]
        rights = [item for item in singles if item[0] == right_name]
        if not lefts and rights:
            lefts = [item for item in pool_singles if item[0] == left_name]
        if not rights and lefts:
            rights = [item for item in pool_singles if item[0] == right_name]
        if not lefts or not rights:
            continue
        lefts.sort(key=lambda item: item[2])
        rights.sort(key=lambda item: item[2])
        _emit(left_name, right_name, lefts[0][1], rights[0][1])

    if reserved and len(out) < limit:
        layers = [item for item in singles + pool_singles if item[0] == "layer_height_mm"]
        patterns = [item for item in singles + pool_singles if item[0] == "infill_pattern"]
        if layers and len(patterns) >= 2:
            layers.sort(key=lambda item: item[2])
            patterns.sort(key=lambda item: item[2])
            # The second pattern is the one a best-single pairing would skip.
            _emit("layer_height_mm", "infill_pattern", layers[0][1], patterns[1][1])
    return out[:limit]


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
    cache_store: Callable[[str], dict[str, Any]] | None = None,
    ablate: dict[str, bool] | None = None,
    cost_aware: bool | None = None,
    history_records: list[dict[str, Any]] | None = None,
    pre_evaluated_baseline: dict[str, Any] | None = None,
    quality_contract: dict[str, Any] | None = None,
) -> dict[str, Any]:
    features = features or {}
    ablate = dict(ablate or {})
    is_dynamic = bool(budget.get("dynamic"))
    use_cost_aware = is_dynamic if cost_aware is None else bool(cost_aware)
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
    remaining = [cand for cand in pool if cand not in covered]
    if ablate.get("fixed_candidate_universe"):
        ablate.update(disable_interaction=True, disable_neighborhood=True)
        rest = _fixed_pool_maximin(remaining, [baseline, *covered], domains, max(0, int(budget["max_trials"]) - len(covered)))
    else:
        rest = _maximin(remaining, [baseline, *covered], domains, len(pool))
    diverse_pool = pool if ablate.get("disable_diversity_ranking") else covered + rest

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

    stopping = "GENERATED_CANDIDATES_EXHAUSTED"
    observed_baseline_s: float | None = None
    auto_rec: dict[str, Any] | None = None
    effective_max_trials = int(budget["max_trials"])
    effective_discretionary_s = float(budget["discretionary_seconds"])
    eliminated_level0 = 0
    eliminated_level1_2 = 0
    cost_comparisons: list[dict[str, Any]] = []
    non_improving_streak = 0
    best_incumbent_time: float | None = None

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

    def _expand_search() -> None:
        nonlocal made_neighborhood, made_interaction, queue
        diverse_complete = phase_counts["diverse"] >= allocation.get("diverse", 0) or (
            phase_counts["diverse"] > 0 and not any(item[0] == "diverse" for item in queue)
        )
        if not made_neighborhood and not ablate.get("disable_neighborhood") and diverse_complete and allocation["neighborhood"]:
            incumbent = _best_verified(rows) or baseline
            neighbors = _neighbors(baseline, incumbent, pool, allocation["neighborhood"])
            for nrow in neighbors:
                register(nrow)
            queue = [("neighborhood", row) for row in neighbors] + queue
            made_neighborhood = True
        if not made_interaction and not ablate.get("disable_interaction") and allocation["interaction"] and diverse_complete:
            interactions = _interactions(baseline, rows, allocation["interaction"], pool=pool,
                                         reserve=not ablate.get("disable_interaction_reserve"))
            for irow in interactions:
                register(irow)
            queue.extend(("interaction", row) for row in interactions)
            made_interaction = True

    while queue:
        if cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)():
            stopping = "cancelled"
            break
        if project is not None and cancel_requested(project):
            stopping = "cancelled"
            break
        if new_trials >= effective_max_trials and not (queue[0][0] == "baseline" and pre_evaluated_baseline is not None):
            stopping = "EVALUATION_COST_TOO_HIGH" if (is_dynamic and observed_baseline_s and observed_baseline_s >= 30.0 and new_trials <= 2) else "TRIAL_BUDGET_EXHAUSTED"
            break
        if new_trials > 0 and elapsed() >= effective_discretionary_s:
            stopping = "TIME_BUDGET_EXHAUSTED"
            break
        if new_trials > 0 and estimate_seconds and (effective_discretionary_s - elapsed()) < float(estimate_seconds):
            stopping = "TIME_BUDGET_EXHAUSTED"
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
            _expand_search()
            _persist_journal()
            continue

        cached = (journal.get("evaluations") or {}).get(fp)
        cached_raw = cache_load(fp) if cache_load is not None else None
        is_cached = bool((cached and cached.get("fidelity") == "verified") or cached_raw is not None)

        mf = screen_candidate_multifidelity(
            baseline,
            config,
            brief,
            features,
            observed_baseline_s=observed_baseline_s,
            baseline_config=baseline,
            cached=is_cached,
            history_records=history_records,
        )
        pre = mf["constraints"]
        screened += 1
        if not mf["level0_feasible"] and not ablate.get("disable_prescreen"):
            eliminated_level0 += 1
            journal.setdefault("rejected", []).append({"fingerprint": fp, "reason": pre["status"]})
            rows.append({"fingerprint": fp, "family": family, "name": config.get("name"), "verified": False, "fidelity": "screen", "constraints": pre, "objectives": {}, "config": _public_config(config), "full_config": config, "counts_as_trial": False})
            phase_counts[phase] += 1
            _persist_journal()
            continue
        if phase != "baseline" and not mf["level1_2_promising"] and use_cost_aware and not ablate.get("disable_cost_screening"):
            eliminated_level1_2 += 1
            journal.setdefault("rejected", []).append({"fingerprint": fp, "reason": mf["reason"]})
            phase_counts[phase] += 1
            _persist_journal()
            continue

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
        if phase == "baseline" and pre_evaluated_baseline is not None:
            raw = dict(pre_evaluated_baseline)
            reused += 1
            counted = False
            eval_wall_s = float(raw.get("eval_seconds") or 0.0)
        elif cached_raw is not None:
            raw = cached_raw
            reused += 1
            counted = False
            eval_wall_s = 0.0
        else:
            t_eval = time.perf_counter()
            try:
                raw = evaluate(config) or {}
            except Exception as exc:
                raw = {"verified": False, "error": str(exc)}
            eval_wall_s = round(time.perf_counter() - t_eval, 4)
            counted = True
            new_trials += 1
            if cache_store is not None:
                cache_store(fp, {key: value for key, value in raw.items() if key != "report"})
            cost_comparisons.append({
                "name": config.get("name") or phase,
                "phase": phase,
                "predicted_s": mf["predicted_eval_s"],
                "actual_s": eval_wall_s,
            })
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
            "eval_seconds": raw.get("eval_seconds") if raw.get("eval_seconds") is not None else eval_wall_s,
            "predicted_eval_s": mf["predicted_eval_s"],
            "benefit_per_second": mf["benefit_per_second"],
            "counts_as_trial": counted,
            "report": raw.get("report"),
        }
        if not post["passed"]:
            record["verified"] = False
        rows.append(record)
        journal.setdefault("evaluations", {})[fp] = {key: value for key, value in record.items() if key not in {"full_config", "report"}}
        phase_counts[phase] += 1

        # Phase 4.1 & 4.4: Calibrate cost model & dynamic automatic effort after baseline
        cand_time = ((record.get("objectives") or {}).get("time_s") or {}).get("value")
        if phase == "baseline":
            observed_baseline_s = float(record["eval_seconds"] or 0.0)
            if record["verified"] and cand_time is not None:
                best_incumbent_time = float(cand_time)
            if not record["verified"]:
                stopping = "VERIFICATION_BLOCKED"
                _persist_journal()
                break
            if is_dynamic and not ablate.get("disable_adaptive_stopping"):
                auto_rec = recommend_automatic_effort(
                    brief, features, baseline, observed_baseline_s=observed_baseline_s, history_records=history_records
                )
                effective_max_trials = min(int(budget["max_trials"]), int(auto_rec["max_trials"]))
                effective_discretionary_s = min(float(budget["discretionary_seconds"]), float(auto_rec["discretionary_seconds"]))
                if int(auto_rec["max_trials"]) <= 1 or effective_max_trials <= new_trials:
                    stopping = "EVALUATION_COST_TOO_HIGH" if observed_baseline_s >= 30.0 else "BASELINE_SUFFICIENT"
                    _persist_journal()
                    break
            # Rank remaining diverse candidates by cost-normalized benefit_per_second when cost-aware
            if use_cost_aware and not ablate.get("disable_cost_ranking"):
                diverse_rem = [item for item in queue if item[0] == "diverse"]
                other_rem = [item for item in queue if item[0] != "diverse"]
                ranking_features = ({"blockers": features.get("blockers")} if ablate.get("disable_geometry_ranking") else features)
                diverse_rem.sort(
                    key=lambda item: screen_candidate_multifidelity(
                        baseline, item[1], brief, ranking_features, observed_baseline_s=observed_baseline_s, baseline_config=baseline, history_records=history_records
                    )["benefit_per_second"],
                    reverse=True,
                )
                queue = diverse_rem + other_rem
        elif record["verified"] and cand_time is not None:
            if best_incumbent_time is None or float(cand_time) < best_incumbent_time * 0.99:
                best_incumbent_time = float(cand_time)
                non_improving_streak = 0
            else:
                non_improving_streak += 1
        else:
            non_improving_streak += 1

        if phase != "baseline" and not record["verified"]:
            family_misses[family] = family_misses.get(family, 0) + 1
        elif record["verified"] and phase != "baseline":
            family_misses[family] = 0

        marginal_s = float(observed_baseline_s or 0.0)
        cheap_remaining = marginal_s > 0 and marginal_s <= 8.0 and any(item[0] in {"diverse", "interaction", "neighborhood"} for item in queue)
        if is_dynamic and not ablate.get("disable_adaptive_stopping") and non_improving_streak >= 3 and new_trials >= 4 and not cheap_remaining:
            # Opportunity-aware stopping (Phase 7.2): do not stop prematurely if an
            # unexplored parameter family with meaningful benefit_per_second remains in queue.
            tested_keys = {k for r in rows if r.get("full_config") for k in _changed_keys(baseline, r["full_config"])}
            unexplored_promising = False
            for q_phase, q_cfg in queue:
                q_keys = _changed_keys(baseline, q_cfg)
                if any(k not in tested_keys for k in q_keys):
                    q_mf = screen_candidate_multifidelity(
                        baseline, q_cfg, brief, features,
                        observed_baseline_s=observed_baseline_s, baseline_config=baseline, history_records=history_records,
                    )
                    if q_mf["level1_2_promising"] and q_mf["benefit_per_second"] >= 0.005:
                        unexplored_promising = True
                        break
            if not unexplored_promising:
                stopping = "FRONTIER_STAGNATION"
                _persist_journal()
                break

        _expand_search()
        _persist_journal()

    if new_trials >= effective_max_trials and stopping == "GENERATED_CANDIDATES_EXHAUSTED":
        stopping = "EVALUATION_COST_TOO_HIGH" if (is_dynamic and observed_baseline_s and observed_baseline_s >= 30.0 and new_trials <= 2) else "TRIAL_BUDGET_EXHAUSTED"
    elif not queue and stopping == "GENERATED_CANDIDATES_EXHAUSTED" and eliminated_level1_2 > 0 and new_trials == 1:
        stopping = "NO_MEANINGFUL_OPPORTUNITIES"
    decision = select_policy(
        rows,
        objective,
        baseline.get("configuration_fingerprint"),
        quality_contract=None if ablate.get("disable_quality_contract") else quality_contract,
    )
    decision["rows"] = rows
    selected = decision.get("selected")
    if selected and selected.get("fingerprint") not in registry and selected.get("full_config"):
        registry[selected["fingerprint"]] = selected["full_config"]
    behaviors = classify_manufacturing_behavior(features, brief)["classifications"]
    relevance = classify_parameter_relevance(baseline, brief, features)
    journal["budget"] = {
        "new_trials": new_trials,
        "screened": screened,
        "reused": reused,
        "eliminated_level0": eliminated_level0,
        "eliminated_level1_2": eliminated_level1_2,
        "elapsed_s": round(elapsed(), 4),
        "max_trials": effective_max_trials,
        "discretionary_seconds": effective_discretionary_s,
        "phase_counts": phase_counts,
        "allocation": allocation,
    }
    journal["stopping_reason"] = stopping
    journal["algorithm"] = APMS_VERSION
    _persist_journal()

    base_row = next((r for r in rows if r.get("phase") == "baseline"), None)
    base_t = ((base_row or {}).get("objectives") or {}).get("time_s", {}).get("value")
    sel_t = ((selected or {}).get("objectives") or {}).get("time_s", {}).get("value")
    time_saved_pct = round(((float(base_t) - float(sel_t)) / float(base_t)) * 100.0, 2) if (base_t and sel_t and float(base_t) > 0) else 0.0
    human_explanation = (
        auto_rec["reason"]
        if auto_rec
        else f"Screened {screened} configurations, ran {new_trials} slicer evaluations ({reused} cached); stopped with {stopping}."
    )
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
        "quality_tradeoffs": decision.get("quality_tradeoffs") or [],
        "savings_accounting": decision.get("savings_accounting") or {},
        "budget": journal["budget"],
        "baseline_fingerprint": baseline.get("configuration_fingerprint"),
        "registry": registry,
        "optimization_summary": {
            "candidates_screened": screened,
            "actual_evaluations": new_trials,
            "cached_reuses": reused,
            "eliminated_level0": eliminated_level0,
            "eliminated_level1_2": eliminated_level1_2,
            "classifications": behaviors,
            "relevance": relevance,
            "automatic_recommendation": auto_rec,
            "predicted_vs_actual_costs": cost_comparisons,
            "estimated_time_saved_pct": time_saved_pct,
            "stopping_reason": stopping,
            "human_explanation": human_explanation,
        },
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
