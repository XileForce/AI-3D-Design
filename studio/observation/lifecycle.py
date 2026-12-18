"""Explicit print-lifecycle states. Progress at 100 percent is not success."""

from __future__ import annotations

from typing import Any

STATES = (
    "DISCONNECTED",
    "IDLE",
    "PREPARING",
    "PRINTING",
    "PAUSED",
    "FINISHING",
    "COMPLETED",
    "FAILED",
    "CANCELLED",
    "UNKNOWN",
)


def reduce_state(previous: str, event: dict[str, Any], *, now: float) -> dict[str, Any]:
    """Fold one telemetry event. Temporary loss of contact does not become a failure."""
    kind = str(event.get("kind") or "telemetry")
    reported = str(event.get("state") or "UNKNOWN").upper()
    if reported not in STATES:
        reported = "UNKNOWN"
    progress = event.get("progress")
    state = previous if previous in STATES else "UNKNOWN"
    reason = "unchanged"
    if kind == "disconnect":
        state = "DISCONNECTED"
        reason = "connection_lost"
    elif kind == "stale":
        reason = "stale_telemetry_ignored"
    elif reported == "FAILED":
        state = "FAILED"
        reason = "printer_reported_failure"
    elif reported == "CANCELLED":
        state = "CANCELLED"
        reason = "printer_reported_cancel"
    elif reported == "PAUSED":
        state = "PAUSED"
        reason = "printer_reported_pause"
    elif reported in {"PREPARING", "PRINTING", "FINISHING", "IDLE", "COMPLETED"}:
        state = reported
        reason = "printer_reported_state"
    if progress == 100 and state not in {"COMPLETED", "FAILED", "CANCELLED"}:
        reason = "progress_100_is_not_completion"
    confirmed = state == "COMPLETED" and event.get("completion_confirmed") is True
    return {
        "state": state,
        "previous": previous,
        "reason": reason,
        "confirmed_physical_success": False,
        "printer_reported_complete": confirmed,
        "observed_at": now,
    }
