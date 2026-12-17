"""Adaptive Hybrid Manufacturing (AHM) orchestration router (Phase 3)."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Callable

from studio.optimizer.compiler import compile_configuration
from studio.optimizer.constraints import post_slice_constraints, pre_slice_constraints, summarize_constraints
from studio.optimizer.contract import effort_budget, fingerprint
from studio.optimizer.cost_model import estimate_evaluation_cost_s
from studio.optimizer.economics import (
    effective_production_quantity,
    evaluate_batch_economics,
)
from studio.optimizer.flags import AHM_VERSION
from studio.optimizer.history import (
    append_history_record,
    load_history_records,
    retrieve_historical_guidance,
    sanitize_history_record,
)
from studio.optimizer.objectives import objectives_from_sources, present_alternatives, select_policy
from studio.optimizer.opportunity import assess_opportunities
from studio.optimizer.quality_contract import derive_quality_contract
from studio.optimizer.search import run_apms
from studio.optimizer.value import estimate_value_of_computation

STRATEGIES = (
    "BASELINE_ONLY",
    "HISTORICAL_WARM_START",
    "TARGETED_SEARCH",
    "ADAPTIVE_SEARCH",
    "EXTENDED_SEARCH",
    "MANUFACTURING_REVIEW",
)


def _select_strategy(
    *,
    effort: str,
    urgency: str,
    quantity: int,
    observed_baseline_s: float,
    opp: dict[str, Any],
    hist: dict[str, Any],
    brief: Any,
    ablate: dict[str, bool],
    value: dict[str, Any],
) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    """Choose a strategy from expected net benefit, not from the mere availability of a setting."""
    highest = opp["highest_classification"]
    hist_conf = float(hist.get("confidence") or 0.0)
    warm_starts = list(hist.get("warm_start_candidates") or [])
    net = float(value["expected_net_benefit_s"])
    extra = int(value["extra_trials"])
    considered: list[dict[str, Any]] = []
    benefit = {
        "expected_total_save_s": value["expected_total_save_s"],
        "expected_search_cost_s": value["expected_search_cost_s"],
        "expected_net_benefit_s": value["expected_net_benefit_s"],
        "extra_trials": extra,
        "probability": value["probability"],
        "conditional_savings_s": value["conditional_savings_s"],
    }
    if ablate.get("disable_hybrid_routing"):
        chosen = "ADAPTIVE_SEARCH"
        considered.append({"strategy": "ADAPTIVE_SEARCH", "status": "selected", "reason": "Hybrid routing disabled by ablation."})
        return chosen, considered, benefit

    obj = str(getattr(brief, "manufacturing_objective", "automatic") or "automatic").lower()
    explicit_quality = obj in {"visual_quality", "precision"} or getattr(brief, "surface_appearance", "") == "high_detail"
    required = highest == "REQUIRED_INVESTIGATION" or explicit_quality

    if urgency == "immediate" and effort in {"automatic", "quick"} and not required:
        if warm_starts and hist_conf >= 0.65 and not ablate.get("disable_historical_warm_start"):
            chosen = "HISTORICAL_WARM_START"
            reason = "Immediate preparation preference keeps a high-confidence historical candidate and skips a broad search."
        else:
            chosen = "BASELINE_ONLY"
            reason = "Immediate preparation preference keeps the verified baseline."
    elif warm_starts and hist_conf >= 0.55 and net > 0 and not ablate.get("disable_historical_warm_start"):
        chosen = "HISTORICAL_WARM_START"
        reason = f"Compatible previous results (confidence {hist_conf:.2f}) supplied a warm start with positive expected benefit."
    elif effort == "exceptional" or (urgency == "background" and net > 0 and extra >= 3):
        chosen = "EXTENDED_SEARCH"
        reason = f"Requested effort {effort} with expected net benefit {net:.1f}s justifies a broader search."
    elif not required and net <= 0.0 and effort in {"automatic", "quick", "standard"}:
        chosen = "BASELINE_ONLY"
        reason = (
            f"The verified baseline meets the request. Expected printing savings "
            f"({value['expected_total_save_s']:.1f}s) do not recover about {value['expected_search_cost_s']:.1f}s of extra slicing."
        )
    elif not ablate.get("disable_targeted_search") and extra <= 3 and not value["expensive_mesh"]:
        chosen = "TARGETED_SEARCH"
        reason = f"One bounded check is justified: expected net benefit is {net:.1f}s over {extra} extra evaluation(s)."
    elif value["expensive_mesh"] and not required and net <= cost_margin(observed_baseline_s):
        chosen = "BASELINE_ONLY"
        reason = f"This mesh already took {observed_baseline_s:.1f}s to slice, and further trials are unlikely to pay for themselves."
    else:
        chosen = "ADAPTIVE_SEARCH"
        reason = f"Several inexpensive alternatives remain. Expected net benefit is {net:.1f}s."

    considered.append({"strategy": chosen, "status": "selected", "reason": reason})
    for st in STRATEGIES:
        if st != chosen and st != "MANUFACTURING_REVIEW":
            considered.append({"strategy": st, "status": "rejected", "reason": "Lower expected value than the selected strategy."})
    benefit["reason"] = reason
    return chosen, considered, benefit


def cost_margin(observed_baseline_s: float) -> float:
    return 0.0 if observed_baseline_s >= 20.0 else -1.0


def run_adaptive_hybrid(
    proposals: list[dict[str, Any]],
    evaluate: Callable[[dict[str, Any]], dict[str, Any]],
    *,
    objective: str,
    effort: str = "automatic",
    brief: Any,
    features: dict[str, Any] | None = None,
    mesh: Any = None,
    project: Path | None = None,
    context_fingerprint: str = "",
    cancel_event: Any = None,
    load_direction: str | None = None,
    prediction_error_ratio: float | None = None,
    max_trials: int | None = None,
    max_seconds: float | None = None,
    history_records: list[dict[str, Any]] | None = None,
    history_path: Path | None = None,
    enable_history: bool = True,
    persist_history: bool = True,
    history_provenance: str = "user_production",
    history_read_provenances: set[str] | None = None,
    exclude_fixture_ids: set[str] | None = None,
    exclude_geometry_shas: set[str] | None = None,
    fixture_id: str | None = None,
    ablate: dict[str, bool] | None = None,
) -> dict[str, Any]:
    """Execute the Adaptive Hybrid Manufacturing (AHM) decision sequence."""
    started = time.perf_counter()
    ablate = dict(ablate or {})
    feats = features or {}
    inferred = feats.get("inferred") or {}

    baseline = next((row for row in proposals if row.get("family") == "baseline"), proposals[0])
    if not baseline.get("configuration_fingerprint"):
        baseline = compile_configuration(baseline, {"family": "baseline", "name": "baseline"})
    baseline["baseline_shell_thickness_mm"] = dict(baseline.get("shell_thickness_mm") or {})
    base_fp = str(baseline["configuration_fingerprint"])

    # Step 0: Resolve immutable Manufacturing Quality Contract (Phase 4)
    quality_contract = derive_quality_contract(brief, baseline, feats)
    active_contract = None if ablate.get("disable_quality_contract") else quality_contract

    # Step 1: Resolve hard manufacturing requirements before any slicing
    pre_base = summarize_constraints(pre_slice_constraints(baseline, brief, geometry=feats))
    if not pre_base["passed"]:
        return {
            "engine": "hybrid",
            "algorithm": AHM_VERSION,
            "status": "constraints_unmet",
            "stopping_reason": "MANUFACTURING_REVIEW_REQUIRED",
            "selected": None,
            "frontier": [],
            "alternatives": [],
            "presentation": {"summary": "Baseline violates hard manufacturing requirements.", "recommended_only": True, "cards": []},
            "reason": "; ".join(r["detail"] for r in pre_base["results"] if r["status"] != "pass"),
            "budget": {"new_trials": 0, "reused": 0, "screened": 1, "elapsed_s": round(time.perf_counter() - started, 4)},
            "baseline_fingerprint": base_fp,
            "registry": {base_fp: baseline},
            "routing": {
                "selected_strategy": "MANUFACTURING_REVIEW",
                "geometry_classification": [],
                "historical_coverage": {"compatible_record_count": 0, "confidence": 0.0},
                "actual_outcome": "review_required",
                "produced_measurable_value": False,
            },
            "optimization_summary": {"stopping_reason": "MANUFACTURING_REVIEW_REQUIRED", "actual_evaluations": 0},
        }

    # Step 2 & 3: Retrieve compatible historical evidence
    t_hist0 = time.perf_counter()
    if enable_history and not ablate.get("disable_history"):
        recs = history_records if history_records is not None else load_history_records(history_path=history_path, provenance=history_provenance)
        read_provenances = set(history_read_provenances) if history_read_provenances else {history_provenance}
        hist_guidance = retrieve_historical_guidance(
            feats,
            brief,
            baseline,
            recs,
            allowed_provenances=read_provenances,
            exclude_fixture_ids=exclude_fixture_ids,
            exclude_geometry_shas=exclude_geometry_shas,
            quality_contract=active_contract,
        )
    else:
        recs = []
        hist_guidance = {
            "compatible_record_count": 0,
            "independent_geometry_count": 0,
            "relevant_geometry_count": 0,
            "confidence": 0.0,
            "max_similarity": 0.0,
            "warm_start_candidates": [],
            "param_expected_gain_s": {},
            "estimated_eval_s": None,
            "misleading_risk": False,
            "neighbors": [],
        }
    hist_s = round(time.perf_counter() - t_hist0, 4)

    # Step 4 & 5: Verify baseline ONCE
    t_base0 = time.perf_counter()
    try:
        base_raw = evaluate(baseline) or {}
    except Exception as exc:
        base_raw = {"verified": False, "error": str(exc)}
    base_eval_s = round(float(base_raw.get("eval_seconds") or (time.perf_counter() - t_base0)), 4)
    base_raw.setdefault("eval_seconds", base_eval_s)

    base_report = {
        "verified": bool(base_raw.get("verified")),
        "stats": dict(base_raw.get("stats") or {}),
        "toolpath_inspection": base_raw.get("toolpath_inspection"),
        "applied_settings": base_raw.get("applied_settings") if isinstance(base_raw.get("applied_settings"), dict) else None,
        "toolpath_partial": bool(base_raw.get("toolpath_partial")),
        "ignored_settings": list(base_raw.get("ignored_settings") or []),
    }
    base_post = summarize_constraints(pre_base["results"] + post_slice_constraints(baseline, brief, base_report))
    base_verified = bool(base_raw.get("verified")) and base_post["passed"]
    base_obj = objectives_from_sources(
        layer_height_mm=baseline.get("layer_height_mm"),
        mesh=mesh,
        stats=base_report["stats"],
        inspection=base_report["toolpath_inspection"] or {},
        load_direction=load_direction,
        prediction_error_ratio=prediction_error_ratio,
    )
    base_print_s = (base_obj.get("time_s") or {}).get("value")
    base_mass_g = (base_obj.get("material_g") or {}).get("value")

    if not base_verified:
        return {
            "engine": "hybrid",
            "algorithm": AHM_VERSION,
            "status": "constraints_unmet",
            "stopping_reason": "VERIFICATION_BLOCKED",
            "selected": None,
            "frontier": [],
            "alternatives": [],
            "presentation": {"summary": "Baseline verification failed; manufacturing review required.", "recommended_only": True, "cards": []},
            "reason": base_raw.get("error") or "; ".join(r["detail"] for r in base_post["results"] if r["status"] != "pass"),
            "budget": {"new_trials": 1, "reused": 0, "screened": 1, "elapsed_s": round(time.perf_counter() - started, 4)},
            "baseline_fingerprint": base_fp,
            "registry": {base_fp: baseline},
            "routing": {
                "selected_strategy": "MANUFACTURING_REVIEW",
                "geometry_classification": [],
                "historical_coverage": {"compatible_record_count": hist_guidance["compatible_record_count"], "confidence": hist_guidance["confidence"]},
                "actual_outcome": "baseline_verification_failed",
                "produced_measurable_value": False,
            },
            "optimization_summary": {"stopping_reason": "VERIFICATION_BLOCKED", "actual_evaluations": 1},
        }

    # Step 6 & 7: Opportunity assessment & batch economics
    t_opp0 = time.perf_counter()
    qty_info = effective_production_quantity(brief)
    urgency = str(getattr(brief, "preparation_urgency", "balanced") or "balanced")
    opp = assess_opportunities(
        baseline,
        brief,
        feats,
        observed_baseline_s=base_eval_s,
        baseline_print_s=float(base_print_s) if base_print_s is not None else None,
        history_summary=hist_guidance,
    )
    opp_s = round(time.perf_counter() - t_opp0, 4)

    # Step 8: Select routing strategy
    value = estimate_value_of_computation(
        features=feats,
        config=baseline,
        baseline_print_s=float(base_print_s) if base_print_s is not None else None,
        observed_baseline_s=base_eval_s,
        quantity=int(qty_info["effective_quantity"]),
        proposal_count=len(proposals),
        history_summary=hist_guidance,
        required_investigation=opp["highest_classification"] == "REQUIRED_INVESTIGATION",
    )
    strategy, considered, benefit_est = _select_strategy(
        effort=effort,
        urgency=urgency,
        quantity=qty_info["effective_quantity"],
        observed_baseline_s=base_eval_s,
        opp=opp,
        hist=hist_guidance,
        brief=brief,
        ablate=ablate,
        value=value,
    )

    # Step 9: Execute selected strategy (reusing verified baseline without re-slicing!)
    if strategy == "BASELINE_ONLY":
        base_row = {
            "fingerprint": base_fp,
            "family": "baseline",
            "phase": "baseline",
            "name": baseline.get("name") or "baseline",
            "verified": True,
            "fidelity": "verified",
            "constraints": base_post,
            "objectives": base_obj,
            "calibration_fingerprint": baseline.get("calibration_fingerprint"),
            "config": {k: baseline.get(k) for k in ("name", "family", "layer_height_mm", "wall_loops", "infill_density_pct", "infill_pattern", "brim_type", "supports", "support_policy", "objective")},
            "full_config": baseline,
            "eval_seconds": base_eval_s,
            "counts_as_trial": True,
            "report": base_raw.get("report"),
        }
        decision = select_policy([base_row], objective, base_fp, quality_contract=active_contract)
        decision["rows"] = [base_row]
        result = {
            "engine": "hybrid",
            "algorithm": AHM_VERSION,
            "status": "selected",
            "stopping_reason": "BASELINE_SUFFICIENT",
            "optimality": "not_claimed",
            "objective": objective,
            "selected": decision.get("selected"),
            "frontier": decision.get("frontier") or [base_row],
            "alternatives": [base_row],
            "presentation": present_alternatives(decision),
            "reason": considered[0]["reason"],
            "quality_tradeoffs": decision.get("quality_tradeoffs") or [],
            "savings_accounting": decision.get("savings_accounting") or {},
            "budget": {
                "new_trials": 1,
                "screened": 1,
                "reused": 0,
                "eliminated_level0": 0,
                "eliminated_level1_2": 0,
                "elapsed_s": round(time.perf_counter() - started, 4),
                "max_trials": 1,
                "discretionary_seconds": base_eval_s,
            },
            "baseline_fingerprint": base_fp,
            "registry": {base_fp: baseline},
            "optimization_summary": {
                "candidates_screened": 1,
                "actual_evaluations": 1,
                "cached_reuses": 0,
                "classifications": opp["behaviors"],
                "stopping_reason": "BASELINE_SUFFICIENT",
                "human_explanation": considered[0]["reason"],
            },
        }
    else:
        # Build budget & merged proposals (warm starts prioritized first!)
        if strategy == "HISTORICAL_WARM_START":
            cap = min(max_trials or 3, max(2, 1 + len(hist_guidance["warm_start_candidates"])))
            eff_arg = "automatic"
        elif strategy == "TARGETED_SEARCH":
            cap = min(max_trials or max(2, 1 + int(benefit_est.get("extra_trials") or 1)), max(2, 1 + int(benefit_est.get("extra_trials") or 1)))
            eff_arg = "automatic"
        elif strategy == "EXTENDED_SEARCH":
            cap = max_trials or 12
            eff_arg = "exceptional" if effort == "exceptional" else "standard"
        else:
            cap = max_trials or max(4, 1 + int(benefit_est.get("extra_trials") or 1))
            eff_arg = effort if effort in {"quick", "standard", "exceptional", "automatic"} else "automatic"
        if strategy == "ADAPTIVE_SEARCH" and int(benefit_est.get("extra_trials") or 0) >= 4 and base_eval_s <= 8.0:
            # Cover the short discrete list when each extra slice is cheap.
            # Early stagnation previously stopped before the later interaction candidates.
            cap = max(cap, min(len(proposals) + len(hist_guidance.get("warm_start_candidates") or []), 1 + int(benefit_est.get("extra_trials") or 0)))
            ablate = {**ablate, "disable_adaptive_stopping": True}

        if urgency == "immediate":
            cap = max(2, int(round(cap * 0.6)))
        elif urgency == "background" and max_trials is None:
            cap = min(18, int(round(cap * 1.5)))

        if max_trials is not None:
            cap = min(cap, max(1, int(max_trials)))
        budget = effort_budget(eff_arg, max_trials=max(0, cap - 1), max_seconds=max_seconds)
        merged: list[dict[str, Any]] = [baseline]
        seen_fps = {base_fp}
        for ws in hist_guidance.get("warm_start_candidates") or []:
            fp_ws = ws["configuration_fingerprint"]
            if fp_ws not in seen_fps:
                seen_fps.add(fp_ws)
                merged.append(ws)
        for p in proposals:
            fp_p = p.get("configuration_fingerprint") or fingerprint(p)
            if fp_p not in seen_fps:
                seen_fps.add(fp_p)
                merged.append(p)

        apms_res = run_apms(
            merged,
            evaluate,
            objective=objective,
            budget=budget,
            brief=brief,
            features=feats,
            mesh=mesh,
            project=project,
            context_fingerprint=context_fingerprint,
            cancel_event=cancel_event,
            load_direction=load_direction,
            prediction_error_ratio=prediction_error_ratio,
            ablate=ablate,
            cost_aware=True,
            history_records=recs,
            pre_evaluated_baseline=base_raw,
            quality_contract=active_contract,
        )
        # Total new trials = 1 (baseline) + apms_res new_trials (since baseline was pre-evaluated)
        apms_budget = dict(apms_res.get("budget") or {})
        apms_budget["new_trials"] = 1 + int(apms_budget.get("new_trials") or 0)
        apms_budget["max_trials"] = 1 + int(apms_budget.get("max_trials") or 0)
        apms_budget["reused"] = max(0, int(apms_budget.get("reused") or 0) - 1)
        apms_budget["elapsed_s"] = round(time.perf_counter() - started, 4)

        result = {
            **apms_res,
            "engine": "hybrid",
            "algorithm": AHM_VERSION,
            "budget": apms_budget,
        }

    # Step 10: Batch economics & Routing evidence
    sel = result.get("selected") or {}
    sel_print_s = ((sel.get("objectives") or {}).get("time_s") or {}).get("value")
    sel_mass_g = ((sel.get("objectives") or {}).get("material_g") or {}).get("value")
    total_wall_s = round(time.perf_counter() - started, 4)
    add_prep_s = max(0.0, total_wall_s - base_eval_s)
    economics = evaluate_batch_economics(
        additional_prep_s=add_prep_s,
        baseline_print_s=base_print_s,
        selected_print_s=sel_print_s,
        baseline_mass_g=base_mass_g,
        selected_mass_g=sel_mass_g,
        quantity=qty_info["effective_quantity"],
        extents_mm=inferred.get("extents_mm"),
        fill_plate=qty_info["fill_plate"],
        filament_cost_per_kg=getattr(brief, "filament_cost_per_kg", None),
    )

    saved_s = (float(base_print_s) - float(sel_print_s)) if (base_print_s is not None and sel_print_s is not None) else 0.0
    produced_value = saved_s >= 5.0 or (sel.get("fingerprint") != base_fp and objective in {"visual_quality", "precision"})

    # Phase 7.3: Explicit historical influence trace
    warm_fps = {str(ws.get("configuration_fingerprint")) for ws in (hist_guidance.get("warm_start_candidates") or [])}
    eval_fps = {str(r.get("fingerprint")) for r in (result.get("alternatives") or [])}
    sel_fp_now = str(sel.get("fingerprint") or "")
    hist_cand_evaluated = bool(warm_fps & eval_fps)
    hist_cand_selected = bool(sel_fp_now and sel_fp_now in warm_fps)
    savings_acc = result.get("savings_accounting") or {}
    hist_influence_trace = {
        "HISTORY_AVAILABLE": bool(recs),
        "HISTORY_RETRIEVED": bool(enable_history and not ablate.get("disable_history") and len(recs) > 0),
        "HISTORY_COMPATIBLE": int(hist_guidance.get("compatible_record_count") or 0) > 0,
        "HISTORY_CHANGED_PRIORITY": bool(hist_guidance.get("param_expected_gain_s")),
        "HISTORY_GENERATED_CANDIDATE": len(warm_fps) > 0,
        "HISTORY_CHANGED_ROUTE": strategy == "HISTORICAL_WARM_START",
        "HISTORY_CANDIDATE_EVALUATED": hist_cand_evaluated,
        "HISTORY_CANDIDATE_SELECTED": hist_cand_selected,
        "HISTORY_BENEFIT_DEMONSTRATED": bool(
            hist_cand_selected
            and saved_s >= 5.0
            and savings_acc.get("savings_category") in {"REQUIREMENTS_PRESERVED_SAVINGS", "QUALITY_PROXY_PRESERVED_SAVINGS", "PHYSICALLY_VALIDATED_SAVINGS"}
        ),
    }

    routing_evidence = {
        "selected_strategy": strategy,
        "alternatives_considered": considered,
        "geometry_classification": opp["behaviors"],
        "highest_opportunity": opp["highest_classification"],
        "opportunity_uncertainty": opp["overall_uncertainty"],
        "historical_coverage": {
            "compatible_record_count": hist_guidance["compatible_record_count"],
            "independent_geometry_count": hist_guidance["independent_geometry_count"],
            "relevant_geometry_count": hist_guidance["relevant_geometry_count"],
            "confidence": hist_guidance["confidence"],
            "max_similarity": hist_guidance["max_similarity"],
            "warm_starts_proposed": len(hist_guidance["warm_start_candidates"]),
            "misleading_risk": hist_guidance["misleading_risk"],
            "filter_trace": hist_guidance.get("filter_trace") or {},
            "influence_trace": hist_influence_trace,
        },
        "expected_improvement_s": benefit_est["expected_total_save_s"],
        "expected_evaluation_cost_s": benefit_est["expected_search_cost_s"],
        "expected_net_benefit_s": benefit_est["expected_net_benefit_s"],
        "actual_baseline_eval_s": base_eval_s,
        "actual_total_wall_s": total_wall_s,
        "actual_print_time_saved_s": round(saved_s, 2),
        "produced_measurable_value": produced_value,
        "timings_s": {
            "history_retrieval": hist_s,
            "opportunity_assessment": opp_s,
            "baseline_evaluation": base_eval_s,
            "total": total_wall_s,
        },
    }
    result["quality_contract"] = quality_contract
    result["quality_contract_fingerprint"] = quality_contract["contract_fingerprint"]
    result["routing"] = routing_evidence
    result["opportunity_assessment"] = opp
    result["economics"] = economics
    result.setdefault("optimization_summary", {})
    # Phase 16: Quality-aware human explanation
    q_tradeoffs = result.get("quality_tradeoffs") or []
    iron_info = (quality_contract.get("quality_preferences") or {}).get("ironing_intent") or {}
    iron_state = str((iron_info.get("state") if isinstance(iron_info, dict) else iron_info) or "AUTOMATIC")
    explanation = considered[0]["reason"]
    if q_tradeoffs:
        explanation = (
            f"The selected configuration preserves the manufacturing quality contract "
            f"(ironing: {iron_state}). "
            f"A faster alternative was evaluated ({len(q_tradeoffs)} option(s)) but would introduce a quality trade-off."
        )
    elif hist_influence_trace["HISTORY_CANDIDATE_SELECTED"]:
        explanation = (
            "Previous compatible designs helped prioritize the evaluated manufacturing settings. "
            "The selected configuration was independently verified for this model."
        )
    result["optimization_summary"]["human_explanation"] = explanation
    result["optimization_summary"]["routing"] = routing_evidence
    result["optimization_summary"]["economics"] = economics
    result["optimization_summary"]["quality_contract_fingerprint"] = quality_contract["contract_fingerprint"]
    result["optimization_summary"]["quality_tradeoffs"] = q_tradeoffs
    result["optimization_summary"]["savings_accounting"] = savings_acc
    result["optimization_summary"]["actual_evaluations"] = result["budget"]["new_trials"]

    # Step 11: Persist structured historical experience (every evaluated configuration, including failures)
    if persist_history and enable_history:
        sel_fp = sel.get("fingerprint")
        g_sha = baseline.get("geometry_sha256")
        for row in result.get("alternatives") or []:
            cfg = row.get("full_config") or row.get("config") or {}
            row_t = ((row.get("objectives") or {}).get("time_s") or {}).get("value")
            row_m = ((row.get("objectives") or {}).get("material_g") or {}).get("value")
            imp_s = (float(base_print_s) - float(row_t)) if (base_print_s is not None and row_t is not None) else None
            rec = sanitize_history_record(
                fixture_id=fixture_id,
                geometry_sha256=g_sha,
                geometry_features=feats,
                purpose_kind=str(getattr(brief, "purpose_kind", "auto") or "auto"),
                material=str(cfg.get("material") or getattr(brief, "material", "pla")),
                filament_variant=cfg.get("filament_variant"),
                nozzle_mm=float(cfg.get("nozzle_mm") or getattr(brief, "nozzle_mm", 0.4)),
                printer_profile=str(cfg.get("printer_profile") or "Bambu Lab H2D"),
                objective=objective,
                support_policy=str(cfg.get("support_policy") or getattr(brief, "support_policy", "automatic")),
                config_fingerprint=row.get("fingerprint"),
                effective_config=cfg,
                baseline_config=baseline,
                prediction_seconds=row_t,
                filament_grams=row_m,
                optimization_runtime_s=row.get("eval_seconds"),
                verified=bool(row.get("verified")),
                rejection_reason=row.get("error"),
                selected=(row.get("fingerprint") == sel_fp),
                improvement_vs_baseline_s=round(imp_s, 2) if imp_s is not None else None,
                algorithm_version=AHM_VERSION,
                provenance=history_provenance,
                quality_contract_fingerprint=quality_contract["contract_fingerprint"],
                ironing_intent=iron_state,
            )
            append_history_record(rec, history_path=history_path)

    return result
