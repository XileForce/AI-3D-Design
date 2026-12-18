"""Operational multi-stage local visual inspection service.

Stages:
  A — Deterministic frame quality (sharpness, brightness, contrast, clipping)
  B — Temporal change analysis (hash, SSIM, pixel diff, edge delta, frozen detection)
  C — Geometry-aware expectations (with explicit uncalibrated registration warning)
  D — Local-only Ollama structured multimodal inference (default: qwen3.5:9b)

No printer control capability exists in this module.
"""

from __future__ import annotations

import uuid
from typing import Any

from studio.inspection.hardware import discover_hardware
from studio.inspection.layers import geometry_expectations, temporal_change, usability
from studio.inspection.ollama import list_local_models, query_ollama_ps, run_ollama_inspection
from studio.inspection.resources import compute_resource_policy


def fuse_evidence(
    *,
    quality: dict[str, Any],
    temporal: dict[str, Any] | None,
    model_output: dict[str, Any] | None,
    previous_inspections: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Conservative temporal evidence fusion.

    Repeated near-identical frames are treated as correlated evidence and never
    multiplied as statistically independent votes.
    """
    if not quality.get("usable"):
        return {"assessment": "INSUFFICIENT_EVIDENCE", "reason": "unusable_frame", "escalate_alert": False}
    if model_output is None:
        return {"assessment": "INSUFFICIENT_EVIDENCE", "reason": "model_not_executed", "escalate_alert": False}
    current = str(model_output.get("assessment") or "INSUFFICIENT_EVIDENCE")
    if current == "INSUFFICIENT_EVIDENCE":
        return {"assessment": "INSUFFICIENT_EVIDENCE", "reason": "model_abstained", "escalate_alert": False}
    if temporal and temporal.get("frozen_frame"):
        return {"assessment": "INSUFFICIENT_EVIDENCE", "reason": "frozen_duplicate_frame", "escalate_alert": False}

    # Count distinct prior non-duplicate anomaly assessments
    distinct_prior_anomalies = 0
    for prev in (previous_inspections or []):
        prev_assess = str(prev.get("assessment") or "")
        if prev_assess in {"POSSIBLE_ANOMALY", "REPEATED_ANOMALY", "STRONG_VISIBLE_FAILURE_EVIDENCE"}:
            if not prev.get("correlated_duplicate"):
                distinct_prior_anomalies += 1

    if current == "STRONG_VISIBLE_FAILURE_EVIDENCE":
        return {"assessment": "STRONG_VISIBLE_FAILURE_EVIDENCE", "reason": "strong_single_frame_plus_context", "escalate_alert": True}
    if current == "POSSIBLE_ANOMALY":
        if distinct_prior_anomalies >= 1 and temporal and temporal.get("kind") != "duplicate_or_static":
            return {"assessment": "REPEATED_ANOMALY", "reason": "independent_temporal_corroboration", "escalate_alert": True}
        return {"assessment": "POSSIBLE_ANOMALY", "reason": "single_frame_advisory", "escalate_alert": False}
    return {"assessment": current, "reason": "model_assessment", "escalate_alert": False}


def inspect_image(
    data: bytes,
    *,
    occurrence_id: str | None = None,
    frame_ids: list[str] | None = None,
    previous_frame: bytes | None = None,
    design_context: dict[str, Any] | None = None,
    previous_inspections: list[dict[str, Any]] | None = None,
    resource_mode: str = "AUTOMATIC",
    run_model: bool = True,
    endpoint: str = "http://127.0.0.1:11434",
    model: str = "qwen3.5:9b",
    timeout_s: float = 90.0,
    retries: int = 1,
    simulated_vram_mb: int | None = None,
) -> dict[str, Any]:
    """Run the layered inspection pipeline and return a schema-validated record."""
    inspection_id = f"ins-{uuid.uuid4().hex[:12]}"
    hardware = discover_hardware()
    policy = compute_resource_policy(resource_mode, hardware=hardware, simulated_vram_mb=simulated_vram_mb)
    quality = usability(data)
    temporal = temporal_change(previous_frame, data) if previous_frame else None
    geom = geometry_expectations(design_context)

    base: dict[str, Any] = {
        "inspection_id": inspection_id,
        "occurrence_id": occurrence_id,
        "frame_ids": list(frame_ids or []),
        "model": None,
        "model_version": None,
        "image_quality": quality.get("quality_label", "UNKNOWN"),
        "visibility": "UNKNOWN",
        "assessment": "INSUFFICIENT_EVIDENCE",
        "findings": [],
        "supporting_observations": [],
        "contradictory_observations": [],
        "limitations": list(quality.get("limitations") or []),
        "recommended_followup": [],
        "calibrated": False,
        "advisory_only": True,
        "requires_confirmation": True,
        "confirmed_physical_success": False,
        "printer_commands_issued": 0,
        "hardware_band": policy.band,
        "resource_policy": policy.to_dict(),
        "stages": {
            "stage_a_quality": quality,
            "stage_b_temporal": temporal,
            "stage_c_geometry": geom,
        },
        "model_provenance": {
            "weights": None,
            "executed": False,
            "downloaded": False,
            "transmitted_externally": False,
        },
    }

    if not quality.get("usable"):
        base["observation"] = "The frame is not usable for visual inspection."
        base["confidence_class"] = "INSUFFICIENT_EVIDENCE"
        return base

    if not run_model:
        base["observation"] = "Deterministic quality checks completed. Multimodal inference was skipped by caller."
        base["confidence_class"] = "INSUFFICIENT_EVIDENCE"
        return base

    if not policy.allow_multimodal:
        base["observation"] = f"Lightweight checks passed. Multimodal inspection deferred ({policy.reason})."
        base["confidence_class"] = "INSUFFICIENT_EVIDENCE"
        base["deferred"] = True
        return base

    ollama_info = list_local_models(endpoint)
    if not ollama_info.get("available"):
        base["observation"] = f"Ollama unavailable ({ollama_info.get('error')}). Original frame preserved."
        base["limitations"].append(f"ollama_unavailable:{ollama_info.get('error')}")
        base["confidence_class"] = "INSUFFICIENT_EVIDENCE"
        return base

    available_names = [m["name"] for m in ollama_info.get("models") or []]
    chosen_model = model if model in available_names else (available_names[0] if available_names else model)
    digest = next((m.get("digest_prefix") for m in ollama_info.get("models") or [] if m.get("name") == chosen_model), None)

    context = {
        "image_quality": quality.get("quality_label"),
        "temporal_change": temporal.get("kind") if temporal else None,
        "geometry": geom,
    }
    frames = [data]
    result = run_ollama_inspection(
        frames,
        context=context,
        endpoint=endpoint,
        model=chosen_model,
        timeout_s=timeout_s,
        retries=retries,
    )
    if not result.get("ok"):
        base["observation"] = f"Local inspection failed ({result.get('error')}). Original frame preserved."
        base["limitations"].append(f"model_error:{result.get('error')}")
        base["confidence_class"] = "INSUFFICIENT_EVIDENCE"
        return base

    parsed = result["parsed"]
    ps = query_ollama_ps(endpoint)
    fusion = fuse_evidence(
        quality=quality,
        temporal=temporal,
        model_output=parsed,
        previous_inspections=previous_inspections,
    )
    base.update({
        "model": result["model"],
        "model_version": digest,
        "image_quality": parsed.get("image_quality", quality.get("quality_label", "UNKNOWN")),
        "visibility": parsed.get("visibility", "UNKNOWN"),
        "assessment": fusion["assessment"],
        "raw_model_assessment": parsed.get("assessment"),
        "fusion": fusion,
        "findings": list(parsed.get("findings") or []),
        "supporting_observations": list(parsed.get("supporting_observations") or []),
        "contradictory_observations": list(parsed.get("contradictory_observations") or []),
        "limitations": sorted(set(base["limitations"] + list(parsed.get("limitations") or []))),
        "recommended_followup": list(parsed.get("recommended_followup") or []),
        "elapsed_s": result["elapsed_s"],
        "eval_count": result.get("eval_count"),
        "prompt_eval_count": result.get("prompt_eval_count"),
        "ollama_ps": ps.get("models") if ps.get("available") else [],
        "correlated_duplicate": bool(temporal and temporal.get("frozen_frame")),
        "observation": f"Local advisory inspection complete ({fusion['assessment']}).",
        "confidence_class": "INSUFFICIENT_EVIDENCE" if fusion["assessment"] == "INSUFFICIENT_EVIDENCE" else "LOW_CONFIDENCE",
        "model_provenance": {
            "weights": result["model"],
            "digest_prefix": digest,
            "executed": True,
            "downloaded": False,
            "transmitted_externally": False,
        },
    })
    return base
