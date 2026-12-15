"""What a published design is allowed to claim.

Geometry validation never means the part is strong, food-safe, or guaranteed
to print. Those states are recorded only when the corresponding evidence exists.
"""

from __future__ import annotations

READINESS_MEANINGS: dict[str, str] = {
    "DRAFT": "The project source exists. Nothing has been published.",
    "GENERATED": "A solid or mesh exists, and validation has not been recorded for it.",
    "VALIDATION_PENDING": "Artifacts are in a staging folder and validation has not finished.",
    "VALIDATION_FAILED": (
        "A required check failed, or a critical check did not run. "
        "The last successfully published files were left untouched."
    ),
    "VALIDATED_WITH_WARNINGS": (
        "Required geometry checks passed and at least one warning remains. "
        "Warnings include estimates such as sampled thickness and overhang area. "
        "This is not a structural rating and does not guarantee a successful print."
    ),
    "GEOMETRY_VALIDATED": (
        "Required geometry checks passed with no warnings. "
        "This does not prove strength, long-term fit, or that the printer will finish the job."
    ),
    "SLICE_VERIFIED": (
        "The installed Bambu Studio sliced this published file and the slicer result was recorded. "
        "This is not a physical test."
    ),
    "PHYSICALLY_TESTED": (
        "A person recorded a measurement or a finished print of this revision. "
        "The record is only what they entered."
    ),
}

PUBLISHABLE = {
    "VALIDATED_WITH_WARNINGS",
    "GEOMETRY_VALIDATED",
    "SLICE_VERIFIED",
    "PHYSICALLY_TESTED",
}

# Opening the slicer is allowed for a current published file in these states.
# A stale publish (source changed since that file) still needs an explicit override.
OPENABLE = set(PUBLISHABLE)


def meaning(state: str) -> str:
    try:
        return READINESS_MEANINGS[state]
    except KeyError as exc:
        raise ValueError(f"Unknown readiness state '{state}'.") from exc


def classify_checks(checks: list[dict]) -> str:
    """Map validation checks to a readiness state.

    A skipped critical check is a failure. A warning still publishes, and the
    state name says the warnings are there.
    """
    if any(check.get("status") == "fail" for check in checks):
        return "VALIDATION_FAILED"
    if any(check.get("status") == "skipped" and check.get("critical") for check in checks):
        return "VALIDATION_FAILED"
    if any(check.get("status") == "warn" for check in checks):
        return "VALIDATED_WITH_WARNINGS"
    return "GEOMETRY_VALIDATED"
