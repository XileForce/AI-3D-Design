"""Typed manufacturing optimization records.

These are plain dictionaries with a stable schema so they can be stored in
the optimization journal without a new framework.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

EFFORTS = {
    "automatic": {
        "max_trials": 18,
        "discretionary_seconds": 900.0,
        "allocation": {"baseline": 1, "diverse": 4, "neighborhood": 4, "interaction": 3},
        "dynamic": True,
    },
    "quick": {
        "max_trials": 3,
        "discretionary_seconds": 90.0,
        "allocation": {"baseline": 1, "diverse": 2, "neighborhood": 0, "interaction": 0},
        "dynamic": False,
    },
    "standard": {
        "max_trials": 8,
        "discretionary_seconds": 360.0,
        "allocation": {"baseline": 1, "diverse": 3, "neighborhood": 2, "interaction": 2},
        "dynamic": False,
    },
    "exceptional": {
        "max_trials": 18,
        "discretionary_seconds": 900.0,
        "allocation": {"baseline": 1, "diverse": 5, "neighborhood": 7, "interaction": 5},
        "dynamic": False,
    },
}

EVIDENCE_CLASSES = (
    "physically_measured",
    "slicer_derived",
    "geometry_derived",
    "research_informed_heuristic",
    "surrogate_estimate",
    "unknown",
)


def effort_budget(effort: str | None, *, max_trials: int | None = None, max_seconds: float | None = None) -> dict[str, Any]:
    key = str(effort or "standard").strip().lower()
    if key not in EFFORTS:
        raise ValueError("Manufacturing effort must be automatic, quick, standard, or exceptional.")
    row = {
        "max_trials": EFFORTS[key]["max_trials"],
        "discretionary_seconds": EFFORTS[key]["discretionary_seconds"],
        "allocation": dict(EFFORTS[key]["allocation"]),
        "dynamic": bool(EFFORTS[key].get("dynamic", False)),
    }
    row["effort"] = key
    if max_trials is not None:
        row["max_trials"] = int(max_trials)
    if max_seconds is not None:
        row["discretionary_seconds"] = float(max_seconds)
    row["note"] = (
        "Trial caps and discretionary seconds are provisional product choices. "
        "The baseline evaluation is allowed to exceed the discretionary target. "
        "Safety checks are not skipped to meet it."
    )
    return row


def fingerprint(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def objective_value(name: str, value: float | None, *, evidence_class: str, direction: str = "minimize", unit: str | None = None, uncertainty: str | None = None) -> dict[str, Any]:
    if evidence_class not in EVIDENCE_CLASSES:
        raise ValueError(f"Unknown objective evidence class {evidence_class}.")
    return {
        "name": name,
        "value": None if value is None else float(value),
        "unit": unit,
        "direction": direction,
        "evidence_class": evidence_class if value is not None else "unknown",
        "uncertainty": uncertainty,
        "known": value is not None,
    }


def constraint_result(name: str, status: str, *, phase: str, detail: str, evidence_class: str = "unknown") -> dict[str, Any]:
    if status not in {"pass", "fail", "unknown"}:
        raise ValueError("Constraint status must be pass, fail, or unknown.")
    if phase not in {"pre_slice", "post_slice"}:
        raise ValueError("Constraint phase must be pre_slice or post_slice.")
    return {
        "name": name,
        "status": status,
        "phase": phase,
        "detail": detail,
        "evidence_class": evidence_class,
    }
