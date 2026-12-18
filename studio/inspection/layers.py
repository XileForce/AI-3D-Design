"""Image usability and coarse temporal checks. These do not confirm a defect."""

from __future__ import annotations

import hashlib
from typing import Any

from studio.experience.photos import hamming, prepare_image


def usability(data: bytes) -> dict[str, Any]:
    try:
        prepared = prepare_image(data)
    except Exception as exc:
        return {"usable": False, "reason": exc.__class__.__name__, "defects_implied": False}
    limits = prepared["quality"]["limitations"]
    return {
        "usable": not limits,
        "limitations": limits,
        "sha256": prepared["sha256"],
        "defects_implied": False,
        "confidence_class": "INSUFFICIENT_EVIDENCE" if limits else "MODERATE_CONFIDENCE",
    }


def temporal_change(before: bytes, after: bytes) -> dict[str, Any]:
    left = prepare_image(before)
    right = prepare_image(after)
    distance = hamming(left["average_hash"], right["average_hash"])
    same = hashlib.sha256(before).digest() == hashlib.sha256(after).digest()
    if same or distance == 0:
        kind = "duplicate_or_static"
    elif distance >= 24:
        kind = "large_visible_change"
    else:
        kind = "small_change"
    return {
        "kind": kind,
        "hash_distance": distance,
        "suspected_defects": [],
        "confidence_class": "INSUFFICIENT_EVIDENCE",
        "requires_confirmation": True,
        "defects_implied": False,
    }


def reference_deviation(*, observed_hash: int, reference_hash: int) -> dict[str, Any]:
    distance = hamming(observed_hash, reference_hash)
    return {
        "hash_distance": distance,
        "substantial": distance >= 24,
        "physical_dimensions_inferred": False,
        "confidence_class": "LOW_CONFIDENCE" if distance >= 24 else "INSUFFICIENT_EVIDENCE",
        "requires_confirmation": True,
    }
