"""Adaptive camera capture scheduling for H2D print observation."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from studio.observation.configuration import ObservationConfig


@dataclass
class CaptureDecision:
    should_capture: bool
    reason: str
    is_keyframe: bool = False
    protected: bool = False


@dataclass
class CaptureScheduler:
    """Adapts capture cadence to print lifecycle, layer, milestones, and anomalies."""

    last_capture_at: float | None = None
    last_milestone: int = -1
    last_state: str = "UNKNOWN"
    anomaly_until: float = 0.0
    completion_followup_due: float | None = None
    captured_events: list[str] = field(default_factory=list)

    def mark_anomaly(self, now: float, *, duration_s: float = 180.0) -> None:
        self.anomaly_until = max(self.anomaly_until, now + duration_s)

    def record_capture(self, now: float, *, state: str, progress: float | None, reason: str, milestone_step: float = 10.0) -> None:
        self.last_capture_at = now
        self.last_state = state
        if progress is not None:
            step = max(5.0, float(milestone_step))
            self.last_milestone = int(progress // step)
        self.captured_events.append(reason)
        if len(self.captured_events) > 100:
            self.captured_events = self.captured_events[-100:]

    def evaluate(
        self,
        *,
        state: str,
        previous_state: str,
        progress: float | None,
        layer: int | None,
        now: float,
        cfg: ObservationConfig,
    ) -> CaptureDecision:
        if state in {"COMPLETED", "CANCELLED", "FAILED", "INTERRUPTED", "OUTCOME_UNKNOWN"}:
            if state != previous_state:
                if state == "COMPLETED":
                    self.completion_followup_due = now + cfg.post_completion_delay_s
                    return CaptureDecision(True, "confirmed_completion", is_keyframe=True, protected=True)
                return CaptureDecision(True, f"terminal_{state.lower()}", is_keyframe=True, protected=True)
            if self.completion_followup_due is not None and now >= self.completion_followup_due:
                self.completion_followup_due = None
                return CaptureDecision(True, "post_completion_followup", is_keyframe=True, protected=True)
            return CaptureDecision(False, "terminal_no_periodic_capture")

        if state in {"IDLE", "UNKNOWN", "OFFLINE", "DISCONNECTED"}:
            # Handle scheduled post-completion follow-up even if printer returned to IDLE
            if self.completion_followup_due is not None and now >= self.completion_followup_due:
                self.completion_followup_due = None
                return CaptureDecision(True, "post_completion_followup", is_keyframe=True, protected=True)
            return CaptureDecision(False, "not_printing")

        # Event-triggered captures (deduped against immediate previous state)
        if state != previous_state:
            if state in {"PREPARING", "HEATING", "CALIBRATING"}:
                return CaptureDecision(True, "print_detected", is_keyframe=True, protected=True)
            if state == "PAUSED":
                return CaptureDecision(True, "paused", is_keyframe=True, protected=True)
            if state == "RESUMING":
                return CaptureDecision(True, "resumed", is_keyframe=True, protected=False)
            if state == "COMPLETION_PENDING":
                return CaptureDecision(True, "completion_pending", is_keyframe=True, protected=True)
            if state == "COMPLETED":
                self.completion_followup_due = now + cfg.post_completion_delay_s
                return CaptureDecision(True, "confirmed_completion", is_keyframe=True, protected=True)
            if state in {"FAILED", "CANCELLED", "INTERRUPTED"}:
                return CaptureDecision(True, f"terminal_{state.lower()}", is_keyframe=True, protected=True)

        if self.completion_followup_due is not None and now >= self.completion_followup_due:
            self.completion_followup_due = None
            return CaptureDecision(True, "post_completion_followup", is_keyframe=True, protected=True)

        if self.last_capture_at is None:
            return CaptureDecision(True, "initial_reference", is_keyframe=True, protected=True)

        elapsed = now - self.last_capture_at

        # Anomaly burst mode
        if now < self.anomaly_until and elapsed >= cfg.anomaly_interval_s:
            return CaptureDecision(True, "anomaly_followup", is_keyframe=True, protected=True)

        # First-layer & early layers (layers 0..5 or progress <= 8%)
        if (layer is not None and layer <= 5) or (progress is not None and progress <= 8.0):
            if elapsed >= cfg.first_layer_interval_s:
                return CaptureDecision(True, "first_layers", is_keyframe=(layer in {0, 1}), protected=(layer == 1))
            return CaptureDecision(False, "first_layer_cooldown")

        # Progress milestone (~10% increments)
        if progress is not None:
            step = max(5.0, cfg.progress_milestone_pct)
            milestone = int(progress // step)
            if milestone > self.last_milestone and elapsed >= 15.0:
                self.last_milestone = milestone
                return CaptureDecision(True, f"milestone_{int(milestone * step)}pct", is_keyframe=True)

        # Normal periodic capture
        if elapsed >= cfg.normal_interval_s:
            return CaptureDecision(True, "periodic_normal", is_keyframe=False)

        return CaptureDecision(False, "interval_not_elapsed")

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "CaptureScheduler":
        data = data or {}
        return cls(
            last_capture_at=data.get("last_capture_at"),
            last_milestone=int(data.get("last_milestone") if data.get("last_milestone") is not None else -1),
            last_state=str(data.get("last_state") or "UNKNOWN"),
            anomaly_until=float(data.get("anomaly_until") or 0.0),
            completion_followup_due=data.get("completion_followup_due"),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "last_capture_at": self.last_capture_at,
            "last_milestone": self.last_milestone,
            "last_state": self.last_state,
            "anomaly_until": self.anomaly_until,
            "completion_followup_due": self.completion_followup_due,
        }
