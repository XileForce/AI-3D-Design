"""Typed structured rejection classification for Track 7E / Track 8C qualification.

A dependency failure (missing slicer, missing preset) must NEVER satisfy an
expected geometry rejection.
"""

from __future__ import annotations

from typing import Any

REJECTION_TYPES = (
    "STRICT_SUPPORT_FREE_VIOLATION",
    "UNSUPPORTED_INTERNAL_GEOMETRY",
    "THIN_WALL_VIOLATION",
    "INVALID_SOCKET_GEOMETRY",
    "MATERIAL_PROFILE_MISMATCH",
    "REQUIRED_VARIANT_UNAVAILABLE",
    "UNSUPPORTED_BACKEND_SETTING",
    "INVALID_LAYOUT",
    "UNVERIFIED_TOOLPATH",
)

DEPENDENCY_TYPES = frozenset({"REQUIRED_VARIANT_UNAVAILABLE", "MATERIAL_PROFILE_MISMATCH"})


def classify_rejection(record: dict[str, Any]) -> dict[str, Any]:
    """Map structured failure fields (and fallback error text) to a typed reason."""
    explicit = str(record.get("rejection_type") or "").upper()
    if explicit in REJECTION_TYPES:
        return {"type": explicit, "is_dependency_failure": explicit in DEPENDENCY_TYPES, "source": "structured"}

    msg = " ".join(str(record.get(k) or "") for k in ("error", "reason", "status", "detail")).lower()
    if "strict_support_free" in msg or "support-free" in msg or "support_free" in msg:
        return {"type": "STRICT_SUPPORT_FREE_VIOLATION", "is_dependency_failure": False, "source": "classified"}
    if "socket" in msg:
        return {"type": "INVALID_SOCKET_GEOMETRY", "is_dependency_failure": False, "source": "classified"}
    if "thin" in msg and "wall" in msg:
        return {"type": "THIN_WALL_VIOLATION", "is_dependency_failure": False, "source": "classified"}
    if "unsupported" in msg and ("overhang" in msg or "lip" in msg or "internal" in msg or "floating" in msg):
        return {"type": "UNSUPPORTED_INTERNAL_GEOMETRY", "is_dependency_failure": False, "source": "classified"}
    if "profile" in msg and ("missing" in msg or "mismatch" in msg or "not found" in msg):
        return {"type": "MATERIAL_PROFILE_MISMATCH", "is_dependency_failure": True, "source": "classified"}
    if "variant" in msg and "unavailable" in msg:
        return {"type": "REQUIRED_VARIANT_UNAVAILABLE", "is_dependency_failure": True, "source": "classified"}
    if "layout" in msg or "unplaceable" in msg:
        return {"type": "INVALID_LAYOUT", "is_dependency_failure": False, "source": "classified"}
    if "toolpath" in msg or "gcode" in msg:
        return {"type": "UNVERIFIED_TOOLPATH", "is_dependency_failure": False, "source": "classified"}
    if "unsupported" in msg and "setting" in msg:
        return {"type": "UNSUPPORTED_BACKEND_SETTING", "is_dependency_failure": False, "source": "classified"}
    return {"type": "UNKNOWN_FAILURE", "is_dependency_failure": False, "source": "unclassified"}


def is_expected_geometry_rejection(record: dict[str, Any], expected_types: set[str]) -> bool:
    info = classify_rejection(record)
    if info["is_dependency_failure"]:
        return False
    return info["type"] in expected_types
