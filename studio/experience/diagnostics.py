"""Rule-based advisory diagnoses. A hypothesis is never a confirmed cause."""

from __future__ import annotations

from typing import Any

from studio.experience.measurements import analyze_joint
from studio.experience.schema import CONFIDENCE_PLAIN
from studio.experience.taxonomy import describe_defect

_REFERENCES = {
    "overhang": ["Oleff et al. 2021, material-extrusion defect review: unsupported deposition and geometric deviation"],
    "surface": ["Track 8A surface rules. Ironing is one candidate, not a default fix."],
    "fit": ["Local diametral clearance. One joint does not set global XY compensation."],
    "moisture": ["Oleff et al. 2021: moisture can cause bubbles and poor surface, among other causes."],
    "warp": ["Oleff et al. 2021: warping is associated with thermal gradients and adhesion."],
}


def _hypothesis(**kwargs: Any) -> dict[str, Any]:
    base = {
        "associated_defects": [],
        "possible_cause": "",
        "supporting_evidence": [],
        "contradicting_evidence": [],
        "missing_evidence": [],
        "applicability": "",
        "confidence_class": "PLAUSIBLE",
        "recommended_investigation": "",
        "candidate_corrective_actions": [],
        "affected_manufacturing_domain": "unknown",
        "source_references": [],
        "confirmed": False,
    }
    base.update(kwargs)
    base["confirmed"] = False
    return base


def _setting(context: dict[str, Any], name: str) -> Any:
    for item in context.get("settings") or []:
        if item.get("name") == name:
            return item.get("value")
    manufacturing = context.get("manufacturing") or {}
    return manufacturing.get(name)


def _support_absent(context: dict[str, Any]) -> bool:
    segments = _setting(context, "support_extrusion_segments")
    if segments == 0:
        return True
    supports = _setting(context, "supports")
    policy = str(_setting(context, "support_policy") or "")
    return supports in {False, "none", "0", 0} or policy == "strict_support_free"


def diagnose(context: dict[str, Any]) -> dict[str, Any]:
    defects = list(context.get("defects") or [])
    codes = {str(item.get("code")) for item in defects if item.get("code")}
    hypotheses: list[dict[str, Any]] = []
    material = context.get("material_family") or context.get("material_variant")
    warnings = [str(item) for item in context.get("geometry_warnings") or []]

    if codes & {"overhang_droop", "unsupported_failure", "bridge_sag"}:
        geometry_support = [item for item in warnings if "overhang" in item or "bridge" in item or "unsupported" in item]
        confidence = "SUPPORTED" if geometry_support and _support_absent(context) else "PLAUSIBLE"
        hypotheses.append(_hypothesis(
            associated_defects=sorted(codes & {"overhang_droop", "unsupported_failure", "bridge_sag"}),
            possible_cause="The feature was printed without enough support for its shape.",
            supporting_evidence=[*geometry_support, *(["No support extrusion was recorded."] if _support_absent(context) else [])],
            missing_evidence=["A photograph of the underside.", "The span of the unsupported feature."],
            applicability="Local to the named feature.",
            confidence_class=confidence,
            recommended_investigation="Review the shape and the print orientation before changing temperature or flow.",
            candidate_corrective_actions=[
                {"category": "GEOMETRY_CHANGE", "summary": "Shorten or steepen the unsupported feature.", "automatic": False},
                {"category": "ORIENTATION_CHANGE", "summary": "Turn the feature so it is better supported by the part.", "automatic": False},
                {"category": "SUPPORT_CHANGE", "summary": "Consider support only after the shape and orientation are reviewed.", "automatic": False},
            ],
            affected_manufacturing_domain="geometry",
            source_references=_REFERENCES["overhang"],
        ))
        hypotheses.append(_hypothesis(
            associated_defects=["overhang_droop"],
            possible_cause=f"{material or 'This material'} may sag on this kind of overhang.",
            supporting_evidence=["The report names a local droop."] if "overhang_droop" in codes else [],
            missing_evidence=["The same feature printed in another material.", "A measured overhang angle."],
            applicability="Material-specific until more prints agree.",
            confidence_class="PLAUSIBLE",
            recommended_investigation="Compare one more print before treating this as a material limit.",
            candidate_corrective_actions=[{"category": "MEASUREMENT_REQUEST", "summary": "Photograph the underside and note the material.", "automatic": False}],
            affected_manufacturing_domain="material",
            source_references=_REFERENCES["overhang"],
        ))
        hypotheses.append(_hypothesis(
            associated_defects=["overhang_droop"],
            possible_cause="Cooling may have been too low for this span.",
            supporting_evidence=[],
            contradicting_evidence=[],
            missing_evidence=["Fan and speed settings actually used.", "Whether a shorter span of the same shape held."],
            applicability="Possible, and not established.",
            confidence_class="WEAKLY_SUPPORTED",
            recommended_investigation="Do not change temperature or flow from this note alone.",
            candidate_corrective_actions=[],
            affected_manufacturing_domain="process",
            source_references=_REFERENCES["overhang"],
        ))

    if codes & {"rough_top", "visible_infill", "ironing_streaks", "ironing_ridges", "uneven_sheen"}:
        ironing = _setting(context, "ironing_type")
        ironing_off = ironing in {None, "", "no ironing", "off", "none", False}
        hypotheses.append(_hypothesis(
            associated_defects=sorted(codes & {"rough_top", "visible_infill", "ironing_streaks", "ironing_ridges", "uneven_sheen"}),
            possible_cause="The top skin may be too thin, or the infill underneath may be too sparse.",
            supporting_evidence=["Ironing was off."] if ironing_off else [],
            missing_evidence=["Top shell count.", "Whether the rough area is over infill or over a wall."],
            applicability="Horizontal top surfaces.",
            confidence_class="PLAUSIBLE",
            recommended_investigation="Check shell thickness and infill support before turning ironing on.",
            candidate_corrective_actions=[
                {"category": "PROCESS_CHANGE", "summary": "Review top shell thickness.", "automatic": False, "preferred": False},
                {"category": "PROCESS_CHANGE", "summary": "Review infill under the rough area.", "automatic": False, "preferred": False},
                {"category": "PROCESS_CHANGE", "summary": "Ironing is one option, not the default fix.", "automatic": False, "preferred": False, "target": "ironing"},
            ],
            affected_manufacturing_domain="process",
            source_references=_REFERENCES["surface"],
        ))

    joint = context.get("joint")
    fit = context.get("fit_class")
    if joint or fit in {"TOO_TIGHT", "SLIGHTLY_TIGHT", "TOO_LOOSE", "SLIGHTLY_LOOSE", "CANNOT_ASSEMBLE"} or codes & {"peg_tight", "peg_loose", "incorrect_clearance", "hole_undersize"}:
        analysis = joint or {}
        evidence = []
        if analysis.get("measurements_complete"):
            evidence.append(
                f"Peg error {analysis.get('peg_signed_error_mm')} mm. Socket error {analysis.get('socket_signed_error_mm')} mm."
            )
            evidence.append(
                f"Observed diametral clearance {analysis.get('observed_diametral_clearance_mm')} mm, "
                f"intended {analysis.get('intended_diametral_clearance_mm')} mm."
            )
        missing = [] if analysis.get("measurements_complete") else ["Nominal and measured peg and socket diameters."]
        contributor = analysis.get("primary_contributor")
        if contributor == "both":
            cause = "Both the peg and the socket differ from their nominal sizes."
            step = "Review the socket clearance, and the peg size, before changing the printer's global compensation."
        elif contributor == "socket":
            cause = "The socket is smaller than its nominal size."
            step = "Review the socket clearance before changing the printer's global compensation."
        elif contributor == "peg":
            cause = "The peg is larger than its nominal size."
            step = "Review the peg size before changing the printer's global compensation."
        else:
            cause = "The joint was reported as a poor fit. The sizes were not both measured."
            step = "Measure the peg and the socket before changing a design dimension."
        hypotheses.append(_hypothesis(
            associated_defects=sorted(codes & {"peg_tight", "peg_loose", "incorrect_clearance", "hole_undersize", "hole_oversize"}),
            possible_cause=cause,
            supporting_evidence=evidence,
            missing_evidence=missing,
            applicability=f"This joint ({analysis.get('intended_behavior') or 'unspecified'}).",
            confidence_class="SUPPORTED" if analysis.get("measurements_complete") else "PLAUSIBLE",
            recommended_investigation=step,
            candidate_corrective_actions=[
                {"category": "GEOMETRY_CHANGE", "summary": "Adjust the local clearance for this joint.", "automatic": False, "global_xy_compensation": False},
                {"category": "MEASUREMENT_REQUEST", "summary": "Repeat the measurement if the instrument uncertainty is unknown.", "automatic": False},
            ],
            affected_manufacturing_domain="geometry",
            source_references=_REFERENCES["fit"],
        ))

    if codes & {"stringing", "moisture_extrusion"}:
        hypotheses.append(_hypothesis(
            associated_defects=["stringing"],
            possible_cause="Travel ooze, retraction, or damp filament could each leave strings.",
            supporting_evidence=[],
            missing_evidence=["Whether the spool was dried.", "Retraction settings actually used."],
            applicability="Do not assign this to moisture from one photo or one sentence.",
            confidence_class="PLAUSIBLE",
            recommended_investigation="Dry a sample only as a deliberate check, and keep the other settings still.",
            candidate_corrective_actions=[
                {"category": "MATERIAL_CONDITIONING", "summary": "A drying check is optional evidence, not an automatic change.", "automatic": False},
            ],
            affected_manufacturing_domain="material_condition",
            source_references=_REFERENCES["moisture"],
        ))

    if "warping" in codes or "corner_lifting" in codes:
        hypotheses.append(_hypothesis(
            associated_defects=sorted(codes & {"warping", "corner_lifting", "part_detachment"}),
            possible_cause="Adhesion, the build plate, ambient conditions, or the material could be involved.",
            supporting_evidence=[],
            missing_evidence=["Build plate type and cleanliness.", "Chamber or room temperature, if you measured it."],
            applicability="The first layers and the footprint.",
            confidence_class="PLAUSIBLE",
            recommended_investigation="Note the plate and the material before changing temperatures.",
            candidate_corrective_actions=[
                {"category": "BED_PREPARATION", "summary": "Clean the plate and confirm the adhesion treatment you used.", "automatic": False},
            ],
            affected_manufacturing_domain="bed",
            source_references=_REFERENCES["warp"],
        ))

    disagreements = _disagreements(defects)
    presentation = present_diagnosis(context, hypotheses, disagreements)
    return {
        "hypotheses": hypotheses,
        "confirmed_causes": [],
        "disagreements": disagreements,
        "advisory": True,
        "automatic_manufacturing_change": False,
        "automatic_calibration_change": False,
        "presentation": presentation,
    }


def _disagreements(defects: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_code: dict[str, set[str]] = {}
    for item in defects:
        code = item.get("code")
        severity = item.get("severity") or "UNKNOWN"
        if code:
            by_code.setdefault(str(code), set()).add(str(severity))
    return [{"code": code, "severities": sorted(values)} for code, values in by_code.items() if len(values) > 1]


def present_diagnosis(context: dict[str, Any], hypotheses: list[dict[str, Any]], disagreements: list[dict[str, Any]]) -> dict[str, Any]:
    rating = context.get("rating")
    primary = None
    if hypotheses:
        primary = hypotheses[0]["possible_cause"]
    lines = []
    if rating:
        lines.append(f"Overall result: {rating.capitalize()}.")
    if primary:
        lines.append(f"Primary observation: {primary}")
    elif rating in {"excellent", "good"}:
        lines.append("No defect was reported.")
    else:
        lines.append("No specific defect was reported.")
    if hypotheses:
        lines.append(hypotheses[0]["recommended_investigation"])
        lines.append(f"Confidence: {CONFIDENCE_PLAIN[hypotheses[0]['confidence_class']]}.")
    if disagreements:
        lines.append("Two notes disagree. Both are kept.")
    lines.append("This is advice from the recorded evidence. Printer settings were not changed.")
    return {
        "summary": " ".join(lines),
        "lines": lines,
        "primary_issue": primary,
        "confidence_plain": CONFIDENCE_PLAIN[hypotheses[0]["confidence_class"]] if hypotheses else "Not enough evidence",
    }


def joint_context_from_measurements(records: list[dict[str, Any]], *, fit_class: str | None = None, intended_behavior: str | None = None) -> dict[str, Any] | None:
    peg_nominal = peg_measured = socket_nominal = socket_measured = None
    uncertainty = None
    for record in records:
        feature = str(record.get("feature_id") or record.get("measurement_type") or "")
        if "peg" in feature or record.get("measurement_type") == "shaft_diameter":
            peg_nominal = record.get("nominal_mm")
            peg_measured = record.get("measured_mm")
            uncertainty = record.get("measurement_uncertainty_mm")
        if "socket" in feature or record.get("measurement_type") == "hole_diameter":
            socket_nominal = record.get("nominal_mm")
            socket_measured = record.get("measured_mm")
    if peg_nominal is None and socket_nominal is None:
        return None
    return analyze_joint(
        nominal_peg_mm=peg_nominal,
        nominal_socket_mm=socket_nominal,
        measured_peg_mm=peg_measured,
        measured_socket_mm=socket_measured,
        fit_class=fit_class,
        intended_behavior=intended_behavior,
        uncertainty_mm=uncertainty,
    )


def label_defects(defects: list[dict[str, Any]]) -> list[dict[str, Any]]:
    labeled = []
    for item in defects:
        meta = describe_defect(str(item.get("code") or "unlisted"))
        labeled.append({**item, "label": meta["label"], "group": meta["group"]})
    return labeled
