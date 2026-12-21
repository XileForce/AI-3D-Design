"""Explicit print-lifecycle state machine.

Separates connectivity health from manufacturing lifecycle so a temporary
disconnect never erases an active print. Progress at 100% does not by itself
establish completion or physical success.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# Full Track 8C lifecycle + backward-compatible aliases (DISCONNECTED, FINISHING)
STATES = (
    "UNKNOWN",
    "OFFLINE",
    "DISCONNECTED",
    "IDLE",
    "PREPARING",
    "HEATING",
    "CALIBRATING",
    "PRINTING",
    "PAUSED",
    "RESUMING",
    "FINISHING",
    "COMPLETION_PENDING",
    "COMPLETED",
    "CANCELLED",
    "FAILED",
    "INTERRUPTED",
    "OUTCOME_UNKNOWN",
)

ACTIVE_PRINT_STATES = frozenset({
    "PREPARING",
    "HEATING",
    "CALIBRATING",
    "PRINTING",
    "PAUSED",
    "RESUMING",
    "FINISHING",
    "COMPLETION_PENDING",
})

TERMINAL_STATES = frozenset({"COMPLETED", "CANCELLED", "FAILED", "INTERRUPTED", "OUTCOME_UNKNOWN"})


def normalize_reported_state(raw: str | None) -> str:
    value = str(raw or "UNKNOWN").strip().upper()
    if value in STATES:
        return value
    aliases = {
        "FINISH": "COMPLETED",
        "FINISHED": "COMPLETED",
        "DONE": "COMPLETED",
        "RUNNING": "PRINTING",
        "PAUSE": "PAUSED",
        "PREPARE": "PREPARING",
        "INIT": "PREPARING",
        "SLICING": "PREPARING",
        "CANCEL": "CANCELLED",
        "ERROR": "FAILED",
        "HEAT": "HEATING",
        "CALIBRATE": "CALIBRATING",
        "RESUME": "RESUMING",
    }
    return aliases.get(value, "UNKNOWN")


def reduce_state(previous: str, event: dict[str, Any], *, now: float) -> dict[str, Any]:
    """Backward-compatible single-event state reducer."""
    kind = str(event.get("kind") or "telemetry")
    reported = normalize_reported_state(event.get("state"))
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
    elif reported in {"PREPARING", "HEATING", "CALIBRATING", "PRINTING", "RESUMING", "FINISHING", "COMPLETION_PENDING", "IDLE", "COMPLETED", "INTERRUPTED", "OUTCOME_UNKNOWN"}:
        state = reported
        reason = "printer_reported_state"
    if progress == 100 and state not in TERMINAL_STATES:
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


@dataclass
class PrintLifecycle:
    """Durable manufacturing lifecycle separated from connectivity health."""

    state: str = "UNKNOWN"
    connectivity: str = "UNKNOWN"  # ONLINE | OFFLINE | STALE | UNKNOWN
    last_progress: float | None = None
    last_event_ts: float = 0.0
    last_task_name: str | None = None
    last_layer: int | None = None
    total_layers: int | None = None
    device_status: str = "UNKNOWN"
    start_time: str | None = None
    print_id: str | None = None
    retired_ids: list[str] = field(default_factory=list)
    last_sequence: int = -1
    last_sequence_by_source: dict[str, int] = field(default_factory=dict)
    printer_reported_complete: bool = False
    confirmed_physical_success: bool = False
    conflicts: list[dict[str, Any]] = field(default_factory=list)
    transitions: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "connectivity": self.connectivity,
            "last_progress": self.last_progress,
            "last_event_ts": self.last_event_ts,
            "last_task_name": self.last_task_name,
            "version": 1,
            "last_layer": self.last_layer,
            "total_layers": self.total_layers,
            "device_status": self.device_status,
            "start_time": self.start_time,
            "print_id": self.print_id,
            "retired_ids": list(self.retired_ids),
            "last_sequence": self.last_sequence,
            "last_sequence_by_source": dict(self.last_sequence_by_source),
            "printer_reported_complete": self.printer_reported_complete,
            "confirmed_physical_success": False,
            "conflicts": self.conflicts[-20:],
            "transitions": self.transitions[-50:],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "PrintLifecycle":
        if not isinstance(data, dict):
            return cls()
        return cls(
            state=str(data.get("state") or "UNKNOWN"),
            connectivity=str(data.get("connectivity") or "UNKNOWN"),
            last_progress=data.get("last_progress"),
            last_event_ts=float(data.get("last_event_ts") or 0.0),
            last_task_name=data.get("last_task_name"),
            last_layer=data.get("last_layer"),
            total_layers=data.get("total_layers"),
            device_status=str(data.get("device_status") or "UNKNOWN"),
            start_time=data.get("start_time"),
            print_id=data.get("print_id"),
            retired_ids=list(data.get("retired_ids") or []),
            last_sequence=int(data.get("last_sequence") if data.get("last_sequence") is not None else -1),
            last_sequence_by_source={str(k): int(v) for k, v in (data.get("last_sequence_by_source") or {}).items()},
            printer_reported_complete=bool(data.get("printer_reported_complete")),
            confirmed_physical_success=False,
            conflicts=list(data.get("conflicts") or []),
            transitions=list(data.get("transitions") or []),
        )

    def _record(self, prev: str, new: str, *, reason: str, now: float, evidence: dict[str, Any] | None = None) -> dict[str, Any]:
        entry = {
            "from": prev,
            "to": new,
            "reason": reason,
            "timestamp": now,
            "connectivity": self.connectivity,
            "evidence": dict(evidence or {}),
        }
        if prev != new or reason not in {"duplicate_event", "unchanged"}:
            self.transitions.append(entry)
            if len(self.transitions) > 200:
                self.transitions = self.transitions[-200:]
        self.state = new
        return entry

    def apply(self, event: dict[str, Any], *, now: float) -> dict[str, Any]:
        kind = str(event.get("kind") or "telemetry")
        event_ts = float(event.get("timestamp") if event.get("timestamp") is not None else now)
        seq = event.get("sequence")
        source_key = f"{event.get('source') or 'default'}:{event.get('connection_id') or ''}"
        progress = event.get("progress")
        if kind == "telemetry" and progress is not None:
            try:
                prog_check = float(progress)
            except (TypeError, ValueError):
                return {"changed": False, "state": self.state, "connectivity": self.connectivity, "reason": "malformed_telemetry", "new_job": False, "rejected": True}
            if prog_check != prog_check or prog_check in {float("inf"), float("-inf")} or prog_check < 0 or prog_check > 100:
                return {"changed": False, "state": self.state, "connectivity": self.connectivity, "reason": "malformed_telemetry", "new_job": False, "rejected": True}
        if seq is not None:
            try:
                seq_val = int(seq)
            except (TypeError, ValueError):
                return {"changed": False, "state": self.state, "connectivity": self.connectivity, "reason": "malformed_telemetry", "new_job": False, "rejected": True}
            last_seq = self.last_sequence_by_source.get(source_key, -1)
            if seq_val <= last_seq:
                return {"changed": False, "state": self.state, "connectivity": self.connectivity, "reason": "duplicate_or_out_of_order_sequence", "new_job": False, "rejected": True}
        if self.last_event_ts and event_ts + 1e-9 < self.last_event_ts:
            return {"changed": False, "state": self.state, "connectivity": self.connectivity, "reason": "out_of_order_timestamp", "new_job": False, "rejected": True}

        prev = self.state
        if kind == "disconnect":
            self.connectivity = "OFFLINE"
            self.last_event_ts = max(self.last_event_ts, event_ts)
            # Preserve active print state across temporary disconnect!
            if prev in ACTIVE_PRINT_STATES:
                return {"changed": False, "state": prev, "connectivity": "OFFLINE", "reason": "disconnect_preserved_active_print", "new_job": False}
            if prev == "UNKNOWN":
                self._record(prev, "OFFLINE", reason="connection_lost", now=now)
                return {"changed": True, "state": "OFFLINE", "connectivity": "OFFLINE", "reason": "connection_lost", "new_job": False}
            return {"changed": False, "state": prev, "connectivity": "OFFLINE", "reason": "connection_lost", "new_job": False}

        if kind == "stale":
            self.connectivity = "STALE"
            return {"changed": False, "state": prev, "connectivity": "STALE", "reason": "stale_telemetry_ignored", "new_job": False}

        if kind == "observer_restart":
            self.last_event_ts = max(self.last_event_ts, event_ts)
            return {"changed": False, "state": prev, "connectivity": self.connectivity, "reason": "observer_restart_recovered", "new_job": False}

        self.connectivity = "ONLINE"
        if seq is not None:
            seq_val = int(seq)
            self.last_sequence = seq_val
            self.last_sequence_by_source[source_key] = seq_val
        self.last_event_ts = event_ts

        reported = normalize_reported_state(event.get("state"))
        progress = event.get("progress")
        try:
            prog_val = float(progress) if progress is not None else None
        except (TypeError, ValueError):
            prog_val = None
        task_name = event.get("task_name")
        layer = event.get("current_layer", event.get("layer"))
        try:
            layer_val = int(float(layer)) if layer is not None else None
        except (TypeError, ValueError):
            layer_val = None
        try:
            total_layers = int(float(event["total_layers"])) if event.get("total_layers") is not None else None
        except (TypeError, ValueError):
            total_layers = None

        new_job = False
        reason = "unchanged"
        target = prev

        # Detect rapid transition to a new job: progress dropped substantially or task changed while active/terminal
        if task_name and self.last_task_name and task_name != self.last_task_name and reported not in ACTIVE_PRINT_STATES:
            self.conflicts.append({
                "kind": "terminal_identity_mismatch",
                "previous_task": self.last_task_name,
                "task_name": task_name,
                "reported": reported,
                "timestamp": now,
            })
            return {
                "changed": False,
                "state": prev,
                "connectivity": self.connectivity,
                "reason": "terminal_identity_mismatch",
                "new_job": False,
                "rejected": True,
            }
        incoming_start = event.get("start_time") or event.get("print_id")
        current_id = self.start_time or self.print_id
        if incoming_start and str(incoming_start) in {str(item) for item in self.retired_ids}:
            return {
                "changed": False,
                "state": prev,
                "connectivity": self.connectivity,
                "reason": "retired_identity",
                "new_job": False,
                "rejected": True,
            }
        identity_changed = bool(
            incoming_start
            and current_id
            and str(incoming_start) != str(current_id)
        )
        if identity_changed and reported not in ACTIVE_PRINT_STATES:
            return {
                "changed": False,
                "state": prev,
                "connectivity": self.connectivity,
                "reason": "terminal_identity_mismatch",
                "new_job": False,
                "rejected": True,
            }
        if identity_changed and reported in ACTIVE_PRINT_STATES:
            if current_id:
                self.retired_ids.append(str(current_id))
            new_job = True
            self.printer_reported_complete = False
            self.last_progress = None
            self.last_layer = None
            self.total_layers = None
            target = reported
            reason = "new_job_start_identity"
        elif task_name and self.last_task_name and task_name != self.last_task_name and reported in ACTIVE_PRINT_STATES:
            new_job = True
            self.printer_reported_complete = False
            self.last_progress = None
            self.last_layer = None
            self.total_layers = None
            target = reported
            reason = "new_job_task_changed"
        elif prev in TERMINAL_STATES and reported in {"PREPARING", "HEATING", "CALIBRATING", "PRINTING"}:
            new_job = True
            self.printer_reported_complete = False
            self.last_progress = None
            self.last_layer = None
            self.total_layers = None
            target = reported
            reason = "new_job_after_terminal"
        elif (
            prog_val is not None
            and self.last_progress is not None
            and prog_val + 15.0 < self.last_progress
            and reported in ACTIVE_PRINT_STATES
            and prev in ACTIVE_PRINT_STATES
            and not (task_name and self.last_task_name and task_name != self.last_task_name)
        ):
            self.conflicts.append({
                "kind": "progress_drop_ambiguous",
                "previous_progress": self.last_progress,
                "progress": prog_val,
                "timestamp": now,
            })
            return {
                "changed": False,
                "state": prev,
                "connectivity": self.connectivity,
                "reason": "progress_drop_ambiguous",
                "new_job": False,
                "rejected": True,
            }
        elif prev in {"IDLE", "UNKNOWN", "OFFLINE"} and reported in ACTIVE_PRINT_STATES:
            new_job = True
            self.printer_reported_complete = False
            target = reported
            reason = "print_started_or_detected"
        elif prev == "PAUSED" and reported == "PRINTING":
            target = "RESUMING" if event.get("explicit_resume") else "PRINTING"
            reason = "resumed_from_pause"
        elif prev == "COMPLETION_PENDING" and reported == "COMPLETED":
            target = "COMPLETED"
            self.printer_reported_complete = True
            reason = "printer_reported_complete"
        elif reported in TERMINAL_STATES and prev in TERMINAL_STATES and reported != prev:
            conflict = {"previous_terminal": prev, "new_terminal": reported, "timestamp": now}
            self.conflicts.append(conflict)
            target = "OUTCOME_UNKNOWN"
            reason = "conflicting_terminal_states"
        elif reported == "COMPLETED":
            target = "COMPLETED"
            self.printer_reported_complete = True
            reason = "printer_reported_complete"
        elif reported in {"FAILED", "CANCELLED", "INTERRUPTED", "OUTCOME_UNKNOWN"}:
            target = reported
            reason = f"printer_reported_{reported.lower()}"
        elif reported == "IDLE" and prev in ACTIVE_PRINT_STATES:
            # Missing completion event! Transition honestly to OUTCOME_UNKNOWN, never COMPLETED.
            target = "OUTCOME_UNKNOWN"
            reason = "missing_completion_event_went_idle"
        elif reported == "IDLE" and prev in TERMINAL_STATES:
            self.device_status = "IDLE"
            target = prev
            reason = "device_idle_terminal_preserved"
        elif reported == "IDLE":
            self.device_status = "IDLE"
            target = "IDLE"
            reason = "idle"
        elif reported in ACTIVE_PRINT_STATES:
            target = reported
            reason = "printer_reported_state"

        # Progress 100 while status still says printing -> COMPLETION_PENDING, never COMPLETED
        if prog_val is not None and prog_val >= 100.0 and target == "PRINTING":
            target = "COMPLETION_PENDING"
            reason = "progress_100_is_not_completion"

        if reported != "IDLE" and prog_val is not None:
            self.last_progress = prog_val
        elif new_job:
            self.last_progress = prog_val
        if task_name is not None:
            self.last_task_name = str(task_name)
        if new_job:
            self.last_layer = layer_val
            self.total_layers = total_layers
        else:
            if layer_val is not None:
                self.last_layer = layer_val
            if total_layers is not None:
                self.total_layers = total_layers
        if event.get("start_time"):
            self.start_time = str(event.get("start_time"))
        if event.get("print_id"):
            self.print_id = str(event.get("print_id"))
        if reported in ACTIVE_PRINT_STATES or reported in TERMINAL_STATES:
            self.device_status = reported

        changed = target != prev
        if changed or new_job:
            self._record(
                prev,
                target,
                reason=reason,
                now=now,
                evidence={"reported": reported, "progress": prog_val, "layer": layer_val, "task_name": task_name},
            )
        return {
            "changed": changed,
            "state": self.state,
            "previous": prev,
            "connectivity": self.connectivity,
            "reason": reason,
            "new_job": new_job,
            "printer_reported_complete": self.printer_reported_complete,
            "confirmed_physical_success": False,
        }
