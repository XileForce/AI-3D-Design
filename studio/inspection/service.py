"""Structured visual inspection result. No model is loaded while gaming."""

from __future__ import annotations

from typing import Any

from studio.inspection.hardware import discover_hardware, inspection_allowed
from studio.inspection.layers import usability


def inspect_image(data: bytes) -> dict[str, Any]:
    hardware = discover_hardware()
    quality = usability(data)
    if not quality.get("usable"):
        return _result(quality, hardware, confidence="INSUFFICIENT_EVIDENCE", observation="The frame is not usable.")
    if not inspection_allowed(hardware):
        return _result(
            quality, hardware, confidence="INSUFFICIENT_EVIDENCE",
            observation="Lightweight checks passed. Multimodal inspection is deferred.",
        )
    return _result(quality, hardware, confidence="LOW_CONFIDENCE", observation="No local inspection model was run.")


def _result(quality: dict[str, Any], hardware: dict, *, confidence: str, observation: str) -> dict[str, Any]:
    return {
        "observation": observation,
        "visible_evidence": quality.get("limitations") or [],
        "suspected_defects": [],
        "affected_regions": [],
        "alternative_explanations": [],
        "visibility_limitations": quality.get("limitations") or [],
        "confidence_class": confidence,
        "recommended_followup": [],
        "model_provenance": {"weights": None, "executed": False, "downloaded": False, "transmitted_externally": False},
        "requires_confirmation": True,
        "hardware_band": hardware.get("band"),
        "confirmed_physical_success": False,
    }
