"""Intelligent geometry-dependent manufacturing opportunity assessment (Phase 4)."""

from __future__ import annotations

from typing import Any

from studio.optimizer.capabilities import should_search_ironing
from studio.optimizer.cost_model import estimate_evaluation_cost_s
from studio.optimizer.geometry import classify_manufacturing_behavior, classify_parameter_relevance

OPPORTUNITY_CLASSES = (
    "REQUIRED_INVESTIGATION",
    "HIGH_VALUE",
    "MODERATE_VALUE",
    "LOW_VALUE",
    "NEGLIGIBLE",
    "UNKNOWN",
    "LOCKED",
    "INAPPLICABLE",
)

CLASS_RANK = {
    "REQUIRED_INVESTIGATION": 7,
    "HIGH_VALUE": 6,
    "MODERATE_VALUE": 5,
    "UNKNOWN": 4,
    "LOW_VALUE": 3,
    "NEGLIGIBLE": 2,
    "LOCKED": 1,
    "INAPPLICABLE": 0,
}


def _opportunity_row(
    name: str,
    *,
    classification: str,
    applicability: bool,
    expected_benefit_s: float,
    expected_benefit_score: float,
    potential_downside: str,
    evidence_confidence: float,
    evaluation_expense_s: float,
    constraint_compatible: bool,
    reason: str,
    interaction_potential: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "parameter": name,
        "classification": classification,
        "applicability": bool(applicability),
        "expected_benefit_s": round(max(0.0, float(expected_benefit_s)), 2),
        "expected_benefit_score": round(max(0.0, min(1.0, float(expected_benefit_score))), 3),
        "potential_downside": potential_downside,
        "evidence_confidence": round(max(0.0, min(1.0, float(evidence_confidence))), 3),
        "evaluation_expense_s": round(max(0.0, float(evaluation_expense_s)), 2),
        "constraint_compatibility": bool(constraint_compatible),
        "interaction_potential": list(interaction_potential or []),
        "reason": reason,
    }


def assess_opportunities(
    config: dict[str, Any],
    brief: Any,
    features: dict[str, Any] | None,
    *,
    observed_baseline_s: float | None = None,
    baseline_print_s: float | None = None,
    history_summary: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate independent manufacturing parameter opportunities and interactions."""
    feats = features or {}
    inferred = feats.get("inferred") or {}
    semantic = feats.get("semantic") or {}
    relevance = classify_parameter_relevance(config, brief, feats)
    behaviors = classify_manufacturing_behavior(feats, brief)["classifications"]

    objective = str(config.get("objective") or "balanced")
    policy = str(config.get("support_policy") or getattr(brief, "support_policy", "automatic"))
    lock = dict(config.get("locked_structural") or {})
    text = f"{getattr(brief, 'description', '')} {getattr(brief, 'intended_use', '')} {getattr(brief, 'revision_instructions', '')}".lower()
    durability = bool(lock) or objective == "strength" or bool(getattr(brief, "expected_loads", "")) or any(
        tok in text for tok in ("durability", "durable", "strength")
    )

    eval_s = float(
        observed_baseline_s
        or estimate_evaluation_cost_s(feats, config)["predicted_s"]
    )
    est_print_s = float(
        baseline_print_s
        or (float(inferred.get("estimated_layer_count") or 100) * 12.0)
    )
    curved_pct = float(inferred.get("curved_surface_pct") or 0.0)
    top_area = float(inferred.get("largest_contiguous_top_area_mm2") or inferred.get("top_horizontal_area_mm2") or 0.0)
    over_ratio = float(inferred.get("overhang_severity_ratio") or 0.0)
    thin_z = bool(inferred.get("thin_in_z"))
    thin_risk = bool(inferred.get("thin_wall_risk") or feats.get("thin_features"))
    contact_ratio = inferred.get("contact_ratio")
    comp_count = int(inferred.get("component_count") or 1)
    supports_on = bool(config.get("supports"))
    tris = int(inferred.get("triangle_count") or 0)

    hist_conf = float((history_summary or {}).get("confidence", 0.0))
    hist_gain_by_param = dict((history_summary or {}).get("param_expected_gain_s") or {})

    rows: dict[str, dict[str, Any]] = {}

    # 1. Layer height
    lh_rel = relevance.get("layer_height_mm", {})
    lh_cur = float(config.get("layer_height_mm") or 0.20)
    lh_avail = float(config.get("nozzle_mm") or 0.4) >= 0.4
    if not lh_avail:
        rows["layer_height_mm"] = _opportunity_row(
            "layer_height_mm", classification="INAPPLICABLE", applicability=False,
            expected_benefit_s=0.0, expected_benefit_score=0.0,
            potential_downside="None", evidence_confidence=0.9, evaluation_expense_s=0.0,
            constraint_compatible=True, reason="Nozzle has only one supported layer height.",
        )
    else:
        # Support-heavy curved/organic meshes under balanced objective show negligible net time gain
        # when coarsening is limited by overhangs/supports.
        if supports_on and over_ratio >= 0.08 and objective == "balanced":
            cls = "LOW_VALUE"
            ben_score = 0.22
            ben_s = min(15.0, est_print_s * 0.0005)
        elif objective in {"fastest", "balanced"} and lh_cur < 0.24 and not supports_on and over_ratio < 0.08:
            cls = "HIGH_VALUE"
            ben_score = 0.78
            ben_s = max(25.0, est_print_s * 0.05)
        elif over_ratio >= 0.04 or curved_pct >= 20.0 or objective == "visual_quality":
            cls = "MODERATE_VALUE"
            ben_score = 0.55
            ben_s = max(15.0, est_print_s * 0.025)
        else:
            cls = "MODERATE_VALUE" if lh_rel.get("relevance") == "HIGH_RELEVANCE" else "LOW_VALUE"
            ben_score = 0.45 if cls == "MODERATE_VALUE" else 0.25
            ben_s = est_print_s * (0.025 if cls == "MODERATE_VALUE" else 0.01)
        if "layer_height_mm" in hist_gain_by_param:
            ben_s = (1.0 - 0.5 * hist_conf) * ben_s + (0.5 * hist_conf) * float(hist_gain_by_param["layer_height_mm"])
        rows["layer_height_mm"] = _opportunity_row(
            "layer_height_mm", classification=cls, applicability=True,
            expected_benefit_s=ben_s, expected_benefit_score=ben_score,
            potential_downside="Coarser layers increase staircase cusp height; finer layers increase print time.",
            evidence_confidence=0.65 + 0.25 * hist_conf, evaluation_expense_s=eval_s * 1.15,
            constraint_compatible=True,
            interaction_potential=["top_bottom_shell_thickness", "infill_density_pct", "overhang_behavior"],
            reason=lh_rel.get("reason") or "Layer height trades surface resolution for print time.",
        )

    # 2. Wall count
    if durability:
        rows["wall_loops"] = _opportunity_row(
            "wall_loops", classification="LOCKED", applicability=False,
            expected_benefit_s=0.0, expected_benefit_score=0.0,
            potential_downside="Reducing walls compromises structural margin.",
            evidence_confidence=0.95, evaluation_expense_s=0.0, constraint_compatible=False,
            reason="Wall count locked by structural/strength requirement.",
        )
    elif int(config.get("wall_loops") or 2) <= 2:
        rows["wall_loops"] = _opportunity_row(
            "wall_loops", classification="NEGLIGIBLE", applicability=False,
            expected_benefit_s=0.0, expected_benefit_score=0.05,
            potential_downside="Below 2 walls risks perimeter gaps.",
            evidence_confidence=0.9, evaluation_expense_s=0.0, constraint_compatible=True,
            reason="Baseline already at minimum non-structural wall floor.",
        )
    else:
        low_ret_support = supports_on and over_ratio >= 0.08 and objective == "balanced"
        rows["wall_loops"] = _opportunity_row(
            "wall_loops",
            classification="LOW_VALUE" if low_ret_support else "MODERATE_VALUE",
            applicability=True,
            expected_benefit_s=min(10.0, est_print_s * 0.0005) if low_ret_support else est_print_s * 0.02,
            expected_benefit_score=0.18 if low_ret_support else 0.45,
            potential_downside="Fewer walls slightly reduce stiffness.",
            evidence_confidence=0.6, evaluation_expense_s=eval_s, constraint_compatible=True,
            interaction_potential=["infill_density_pct"],
            reason="Non-structural wall loops can trade margin for time and mass.",
        )

    # 3. Infill density & pattern
    if thin_z:
        for k in ("infill_density_pct", "infill_pattern"):
            rows[k] = _opportunity_row(
                k, classification="INAPPLICABLE", applicability=False,
                expected_benefit_s=0.0, expected_benefit_score=0.0,
                potential_downside="None", evidence_confidence=0.95, evaluation_expense_s=0.0,
                constraint_compatible=True, reason="Part is thin in Z relative to top/bottom shells.",
            )
    else:
        low_ret_support = supports_on and (over_ratio >= 0.08 or tris >= 30000)
        infill_locked = durability and bool(lock.get("min_infill_density_pct")) and int(config.get("infill_density_pct") or 15) <= int(lock.get("min_infill_density_pct") or 15)
        rows["infill_density_pct"] = _opportunity_row(
            "infill_density_pct",
            classification="LOCKED" if infill_locked else ("LOW_VALUE" if low_ret_support else "MODERATE_VALUE"),
            applicability=not infill_locked,
            expected_benefit_s=0.0 if infill_locked else (min(10.0, est_print_s * 0.0005) if low_ret_support else est_print_s * 0.02),
            expected_benefit_score=0.0 if infill_locked else (0.18 if low_ret_support else 0.48),
            potential_downside="Lower infill reduces top-surface bridging support and compressive stiffness.",
            evidence_confidence=0.65, evaluation_expense_s=0.0 if infill_locked else eval_s,
            constraint_compatible=not infill_locked,
            interaction_potential=["layer_height_mm", "wall_loops", "infill_pattern"],
            reason="Infill density locked by structural floor." if infill_locked else "Infill density adjusts internal mass and print time.",
        )
        pat_locked = objective == "strength" or (durability and bool(lock.get("infill_pattern")))
        rows["infill_pattern"] = _opportunity_row(
            "infill_pattern",
            classification="LOCKED" if pat_locked else ("NEGLIGIBLE" if low_ret_support else "LOW_VALUE"),
            applicability=not pat_locked,
            expected_benefit_s=0.0 if pat_locked else (min(5.0, est_print_s * 0.0002) if low_ret_support else est_print_s * 0.006),
            expected_benefit_score=0.0 if pat_locked else 0.22,
            potential_downside="Pattern stiffness varies with load direction.",
            evidence_confidence=0.6, evaluation_expense_s=0.0 if pat_locked else eval_s,
            constraint_compatible=not pat_locked,
            interaction_potential=["infill_density_pct"],
            reason="Infill pattern locked for strength." if pat_locked else "Gyroid/cubic/grid trade travel smoothness vs isotropy.",
        )

    # 4. Ironing & surface finishing
    iron_ok, iron_reason = should_search_ironing(feats, brief, config)
    explicit_iron = "ironing" in text and "no ironing" not in text
    if explicit_iron:
        rows["ironing_type"] = _opportunity_row(
            "ironing_type", classification="REQUIRED_INVESTIGATION", applicability=True,
            expected_benefit_s=0.0, expected_benefit_score=0.85,
            potential_downside="Adds top-surface ironing pass time.",
            evidence_confidence=0.9, evaluation_expense_s=eval_s * 1.08, constraint_compatible=True,
            interaction_potential=["layer_height_mm"], reason=iron_reason,
        )
    elif iron_ok:
        rows["ironing_type"] = _opportunity_row(
            "ironing_type", classification="MODERATE_VALUE", applicability=True,
            expected_benefit_s=0.0, expected_benefit_score=0.55,
            potential_downside="Increases print time on large top surfaces.",
            evidence_confidence=0.7, evaluation_expense_s=eval_s * 1.08, constraint_compatible=True,
            interaction_potential=["layer_height_mm"], reason=iron_reason,
        )
    else:
        rows["ironing_type"] = _opportunity_row(
            "ironing_type", classification="INAPPLICABLE" if top_area < 120.0 else "NEGLIGIBLE",
            applicability=False, expected_benefit_s=0.0, expected_benefit_score=0.0,
            potential_downside="Adds print time without visual benefit.",
            evidence_confidence=0.85, evaluation_expense_s=0.0, constraint_compatible=True,
            reason=iron_reason,
        )

    rows["surface_finishing"] = _opportunity_row(
        "surface_finishing",
        classification="MODERATE_VALUE" if (objective == "visual_quality" or curved_pct >= 25.0) else "LOW_VALUE",
        applicability=bool(semantic.get("visible_front") or curved_pct >= 25.0),
        expected_benefit_s=0.0, expected_benefit_score=0.5 if objective == "visual_quality" else 0.15,
        potential_downside="Seam/layer trade-offs.", evidence_confidence=0.6,
        evaluation_expense_s=eval_s if semantic.get("visible_front") else 0.0,
        constraint_compatible=True,
        reason="Seam and top-surface finish matter when visible front or curves are present.",
    )

    # 5. Support reduction & Orientation
    ori_alts = list(feats.get("orientation_alternatives") or [])
    if policy == "strict_support_free" or semantic.get("assembly_orientation_locked") or not ori_alts:
        rows["orientation"] = _opportunity_row(
            "orientation",
            classification="LOCKED" if policy == "strict_support_free" or semantic.get("assembly_orientation_locked") else "INAPPLICABLE",
            applicability=False, expected_benefit_s=0.0, expected_benefit_score=0.0,
            potential_downside="May alter surface finish or dimensional accuracy.",
            evidence_confidence=0.9, evaluation_expense_s=0.0, constraint_compatible=False,
            reason="Orientation locked or no measured alternative poses available.",
        )
    else:
        rows["orientation"] = _opportunity_row(
            "orientation",
            classification="HIGH_VALUE" if over_ratio >= 0.08 else "LOW_VALUE",
            applicability=True, expected_benefit_s=est_print_s * (0.04 if over_ratio >= 0.08 else 0.005),
            expected_benefit_score=0.72 if over_ratio >= 0.08 else 0.2,
            potential_downside="Alternative pose changes layer anisotropy and top surface.",
            evidence_confidence=0.65, evaluation_expense_s=eval_s, constraint_compatible=True,
            interaction_potential=["support_reduction", "surface_finishing", "brim_type"],
            reason="Alternative measured orientation can reduce overhangs/supports." if over_ratio >= 0.08 else "Low overhang burden.",
        )

    rows["support_reduction"] = _opportunity_row(
        "support_reduction",
        classification="LOCKED" if policy == "strict_support_free" else ("MODERATE_VALUE" if supports_on and over_ratio >= 0.08 else "INAPPLICABLE"),
        applicability=supports_on and policy != "strict_support_free",
        expected_benefit_s=0.0, expected_benefit_score=0.45 if supports_on else 0.0,
        potential_downside="Insufficient support causes drooping or failed bridges.",
        evidence_confidence=0.65, evaluation_expense_s=eval_s if supports_on else 0.0,
        constraint_compatible=policy != "strict_support_free",
        interaction_potential=["orientation", "layer_height_mm"],
        reason="Strict support-free forbids support changes." if policy == "strict_support_free" else "Support strategy stays conservative unless orientation changes.",
    )

    # 6. Brim requirements
    if contact_ratio is None or float(contact_ratio) >= 0.25:
        rows["brim_type"] = _opportunity_row(
            "brim_type", classification="INAPPLICABLE", applicability=False,
            expected_benefit_s=0.0, expected_benefit_score=0.0,
            potential_downside="Unnecessary brim removal.", evidence_confidence=0.85,
            evaluation_expense_s=0.0, constraint_compatible=True,
            reason="Bed contact ratio is sufficient or unmeasured.",
        )
    else:
        rows["brim_type"] = _opportunity_row(
            "brim_type", classification="MODERATE_VALUE", applicability=True,
            expected_benefit_s=0.0, expected_benefit_score=0.45,
            potential_downside="Slightly more post-processing.", evidence_confidence=0.7,
            evaluation_expense_s=eval_s, constraint_compatible=True,
            interaction_potential=["orientation"],
            reason=f"Low bed contact ratio ({float(contact_ratio):.2f}) makes brim a stability check.",
        )

    # 7. Plate arrangement
    has_layout_alts = bool(feats.get("layout_alternatives")) and comp_count > 1
    rows["plate_arrangement"] = _opportunity_row(
        "plate_arrangement",
        classification="HIGH_VALUE" if has_layout_alts else "INAPPLICABLE",
        applicability=has_layout_alts,
        expected_benefit_s=est_print_s * 0.05 if has_layout_alts else 0.0,
        expected_benefit_score=0.7 if has_layout_alts else 0.0,
        potential_downside="Tighter packing may affect cooling or sequential clearance.",
        evidence_confidence=0.7, evaluation_expense_s=eval_s if has_layout_alts else 0.0,
        constraint_compatible=True,
        interaction_potential=["support_reduction"],
        reason="Multipart assembly can benefit from shelf/rotated plate packing." if has_layout_alts else "Single-object plate.",
    )

    # 8. Wall generation & Thin-feature preservation
    wg_active = thin_risk or objective == "visual_quality"
    rows["wall_generator"] = _opportunity_row(
        "wall_generator",
        classification="HIGH_VALUE" if thin_risk else ("MODERATE_VALUE" if objective == "visual_quality" else "INAPPLICABLE"),
        applicability=wg_active, expected_benefit_s=0.0,
        expected_benefit_score=0.75 if thin_risk else (0.45 if objective == "visual_quality" else 0.0),
        potential_downside="Arachne variable line width can alter very small hole tolerances.",
        evidence_confidence=0.75 if thin_risk else 0.6,
        evaluation_expense_s=eval_s * 1.06 if wg_active else 0.0, constraint_compatible=True,
        interaction_potential=["thin_feature_preservation", "layer_height_mm"],
        reason="Thin features detected; Arachne vs Classic improves perimeter continuity." if thin_risk else "No thin-feature risk.",
    )
    rows["thin_feature_preservation"] = _opportunity_row(
        "thin_feature_preservation",
        classification="REQUIRED_INVESTIGATION" if thin_risk else "INAPPLICABLE",
        applicability=thin_risk, expected_benefit_s=0.0,
        expected_benefit_score=0.8 if thin_risk else 0.0,
        potential_downside="Missing thin walls causes structural failure.",
        evidence_confidence=0.8, evaluation_expense_s=eval_s if thin_risk else 0.0,
        constraint_compatible=True,
        reason="Thin wall risk flagged by geometry/printability analysis." if thin_risk else "No thin walls flagged.",
    )

    # 9. Applicable printing speed settings (experimental / profile-preserved)
    rows["printing_speed_settings"] = _opportunity_row(
        "printing_speed_settings", classification="LOCKED", applicability=False,
        expected_benefit_s=0.0, expected_benefit_score=0.0,
        potential_downside="Unvalidated speed overrides risk ringing, under-extrusion, or weak layer bonding.",
        evidence_confidence=0.95, evaluation_expense_s=0.0, constraint_compatible=False,
        reason="Speeds stay on calibrated H2D profiles unless an explicit experiment is authorized.",
    )

    # Detect credible interactions
    interactions: list[dict[str, Any]] = []
    if rows["layer_height_mm"]["applicability"] and rows["infill_density_pct"]["applicability"]:
        interactions.append({
            "pair": ["layer_height_mm", "infill_density_pct"],
            "reason": "Layer height changes shell count and infill line spacing/overhang support.",
        })
    if rows["wall_generator"]["applicability"] and rows["thin_feature_preservation"]["applicability"]:
        interactions.append({
            "pair": ["wall_generator", "thin_feature_preservation"],
            "reason": "Arachne variable-width perimeters interact with thin-feature preservation.",
        })
    if rows["orientation"]["applicability"] and rows["support_reduction"]["applicability"]:
        interactions.append({
            "pair": ["orientation", "support_reduction"],
            "reason": "Reorientation directly alters overhang area and support volume.",
        })
    if rows["plate_arrangement"]["applicability"]:
        interactions.append({
            "pair": ["plate_arrangement", "support_reduction"],
            "reason": "Object spacing interacts with support and brim clearances.",
        })

    active = [r for r in rows.values() if r["applicability"]]
    highest = max(rows.values(), key=lambda r: CLASS_RANK.get(r["classification"], 0))["classification"]
    est_max_saving_s = sum(r["expected_benefit_s"] for r in active)
    # Uncertainty is higher when geometry is unfamiliar (low history confidence) or has active interactions
    uncertainty = max(0.15, min(0.95, (1.0 - 0.6 * hist_conf) * (0.75 if active else 0.35)))

    if highest == "REQUIRED_INVESTIGATION":
        rec_trials = 4
    elif highest == "HIGH_VALUE":
        rec_trials = 5 if eval_s < 15.0 else 2
    elif highest == "MODERATE_VALUE":
        rec_trials = 3 if eval_s < 15.0 else 1
    elif highest == "LOW_VALUE":
        rec_trials = 1 if eval_s < 10.0 else 0
    else:
        rec_trials = 0

    return {
        "behaviors": behaviors,
        "opportunities": rows,
        "active_count": len(active),
        "highest_classification": highest,
        "interactions": interactions,
        "estimated_max_saving_s": round(est_max_saving_s, 2),
        "baseline_eval_cost_s": round(eval_s, 3),
        "overall_uncertainty": round(uncertainty, 3),
        "recommended_additional_trials": rec_trials,
    }
