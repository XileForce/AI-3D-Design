"""Manufacturing engine selection.

Track 6C remains the production default until a local workstation run
verifies the adaptive engine against the installed Bambu Studio and H2D
profiles. Selecting Adaptive Pareto Manufacturing Search does not claim
that the workstation gate has passed.
"""

from __future__ import annotations

import os

# Keep this equal to studio.assessment.VERSION. It is duplicated so the
# optimizer can be imported without loading the CAD kernel.
TRACK6C_VERSION = "6c.6"

TRACK7_APMS_VERSION = "7.apms.1"
TRACK7A_APMS_VERSION = "7a.apms.1"
APMS_VERSION = "7c.apms.1"
PRODUCTION_ENGINE = "track6c"
PROMOTION_STATUS = "WORKSTATION_VERIFICATION_REQUIRED"
ENGINES = ("track6c", "apms")


def accepted_algorithms() -> set[str]:
    return {TRACK6C_VERSION, TRACK7_APMS_VERSION, TRACK7A_APMS_VERSION, APMS_VERSION}


def normalize_engine(value: str | None) -> str:
    key = str(value or "").strip().lower().replace("-", "_")
    if key in {"apms", "adaptive", "adaptive_pareto"}:
        return "apms"
    if key in {"", "track6c", "6c", "legacy", "baseline"}:
        return "track6c"
    raise ValueError("Manufacturing engine must be track6c or apms.")


def resolve_engine(explicit: str | None = None, brief_engine: str | None = None) -> str:
    if explicit:
        return normalize_engine(explicit)
    env = os.environ.get("AI3D_MANUFACTURING_ENGINE")
    if env:
        return normalize_engine(env)
    if brief_engine:
        return normalize_engine(brief_engine)
    return PRODUCTION_ENGINE
