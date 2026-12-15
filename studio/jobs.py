"""Thread-safe job-specific cancellation and publication commit-boundary state machine."""

from __future__ import annotations

import threading
from typing import Any


class JobCancelledError(RuntimeError):
    """Raised when a job is cancelled before entering the publication commit boundary."""


class JobToken:
    """Job-specific cancellation token and synchronized publication commit gate.

    State transitions:
      running -> cancelling -> cancelled
      running -> committing -> committed | failed
    """

    def __init__(self, job_id: str) -> None:
        self.job_id = job_id
        self._lock = threading.Lock()
        self._cancel_event = threading.Event()
        self._state = "running"

    @property
    def state(self) -> str:
        with self._lock:
            return self._state

    def is_set(self) -> bool:
        """Compatible with threading.Event.is_set() for cancellation polling."""
        with self._lock:
            return self._cancel_event.is_set() and self._state in {"cancelling", "cancelled"}

    def set(self) -> None:
        """Request cancellation (compatible with threading.Event.set())."""
        self.cancel()

    def cancel(self) -> dict[str, Any]:
        """Attempt to cancel this job. Refuses if already at or past commit boundary."""
        with self._lock:
            if self._state in {"committing", "committed"}:
                return {
                    "accepted": False,
                    "state": self._state,
                    "reason": "Publication has already entered or completed the commit boundary.",
                }
            if self._state == "failed":
                return {
                    "accepted": False,
                    "state": self._state,
                    "reason": "Job has already failed.",
                }
            self._cancel_event.set()
            if self._state == "running":
                self._state = "cancelling"
            return {"accepted": True, "state": self._state}

    def enter_commit_boundary(self) -> None:
        """Synchronized authorization to enter publication commit.

        Raises JobCancelledError if cancellation was accepted before this boundary.
        """
        with self._lock:
            if self._cancel_event.is_set() or self._state in {"cancelling", "cancelled"}:
                self._state = "cancelled"
                raise JobCancelledError(f"Job {self.job_id} was cancelled before the publication commit boundary.")
            if self._state != "running":
                raise RuntimeError(f"Job {self.job_id} cannot enter commit boundary from state '{self._state}'.")
            self._state = "committing"

    def mark_committed(self) -> None:
        with self._lock:
            self._state = "committed"

    def mark_cancelled(self) -> None:
        with self._lock:
            if self._state not in {"committing", "committed"}:
                self._cancel_event.set()
                self._state = "cancelled"

    def mark_failed(self) -> None:
        with self._lock:
            if self._state != "committed":
                if self._cancel_event.is_set():
                    self._state = "cancelled"
                else:
                    self._state = "failed"
