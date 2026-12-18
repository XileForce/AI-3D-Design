"""Versioned constants for Track 8A physical manufacturing experience.

Advisory records only. Nothing in this package starts a print or edits calibration.
"""

from __future__ import annotations

SCHEMA_VERSION = 3
FORMAT_NAME = "ai3d.experience"
PROCESSING_VERSION = "8a.1"

EVIDENCE_STATES = (
    "UNKNOWN",
    "REPORTED",
    "OBSERVED",
    "MEASURED",
    "INFERRED",
    "VERIFIED",
)

SETTING_PROVENANCE = (
    "REQUESTED_SETTING",
    "PLANNED_SETTING",
    "EMBEDDED_SETTING",
    "TOOLPATH_CONFIRMED_SETTING",
    "USER_REPORTED_OVERRIDE",
)

MATCH_LEVELS = ("EXACT_MATCH", "STRONG_MATCH", "AMBIGUOUS_MATCH", "UNRESOLVED")

SEVERITIES = (
    "UNKNOWN",
    "COSMETIC_MINOR",
    "COSMETIC_SIGNIFICANT",
    "FUNCTIONALLY_DEGRADED",
    "FUNCTIONALLY_FAILED",
    "PRINT_FAILED",
)

CONFIDENCE = (
    "STRONGLY_SUPPORTED",
    "SUPPORTED",
    "PLAUSIBLE",
    "WEAKLY_SUPPORTED",
    "INSUFFICIENT_EVIDENCE",
    "CONTRADICTED",
)

COMPARISON_RESULTS = (
    "IMPROVED",
    "UNCHANGED",
    "WORSENED",
    "MIXED",
    "INCONCLUSIVE",
    "NOT_COMPARABLE",
)

INTERVENTIONS = (
    "GEOMETRY_CHANGE",
    "ORIENTATION_CHANGE",
    "SUPPORT_CHANGE",
    "PROCESS_CHANGE",
    "MATERIAL_CHANGE",
    "MATERIAL_CONDITIONING",
    "BED_PREPARATION",
    "HARDWARE_MAINTENANCE",
    "MEASUREMENT_REQUEST",
    "NO_CHANGE",
)

FIT_CLASSES = (
    "TOO_TIGHT",
    "SLIGHTLY_TIGHT",
    "DESIRED_FIT",
    "SLIGHTLY_LOOSE",
    "TOO_LOOSE",
    "CANNOT_ASSEMBLE",
    "UNKNOWN",
)

FIT_BEHAVIORS = (
    "slip_fit",
    "friction_fit",
    "press_fit",
    "snap_fit",
    "alignment_interface",
    "removable_connection",
    "permanent_bonded",
    "unspecified",
)

QUICK_RATINGS = ("excellent", "good", "acceptable", "poor", "failed")

RATING_SATISFACTION = {
    "excellent": 5,
    "good": 4,
    "acceptable": 3,
    "poor": 2,
    "failed": 1,
}

EVIDENCE_HIERARCHY = (
    "MANUFACTURER_SPECIFICATION",
    "PUBLISHED_RESEARCH",
    "GEOMETRY_ANALYSIS",
    "SLICER_VERIFICATION",
    "USER_REPORTED_OUTCOME",
    "PHOTOGRAPHIC_OBSERVATION",
    "MEASURED_PHYSICAL_OUTCOME",
    "CONTROLLED_EXPERIMENT",
)

CONFIDENCE_PLAIN = {
    "STRONGLY_SUPPORTED": "Strong support",
    "SUPPORTED": "Supported",
    "PLAUSIBLE": "Possible",
    "WEAKLY_SUPPORTED": "Weak support",
    "INSUFFICIENT_EVIDENCE": "Not enough evidence",
    "CONTRADICTED": "Conflicts with other evidence",
}

SEVERITY_RANK = {name: index for index, name in enumerate(SEVERITIES)}

EXPORT_TABLES = (
    "printer_snapshots",
    "material_snapshots",
    "environment_snapshots",
    "manufacturing_snapshots",
    "physical_prints",
    "print_attempts",
    "physical_outcomes",
    "user_assessments",
    "defect_observations",
    "photographic_evidence",
    "annotations",
    "dimensional_measurements",
    "diagnostic_hypotheses",
    "corrective_actions",
    "follow_up_comparisons",
    "evidence_records",
    "learning_recommendations",
)


class ExperienceError(ValueError):
    """Invalid experience input. The store is left unchanged when raised inside a transaction."""


class ExperienceStorageError(RuntimeError):
    """The local experience database could not be read or written safely."""
