"""Actual Bambu Studio subprocess instrumentation and execution-event accounting.

Distinguishes real subprocess invocations from cache hits, verification-only
checks, mock evaluations, planning-only steps, and pre-slice geometry rejections.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field
import threading
import time
import uuid
from typing import Any, Iterator

EVENT_KINDS = frozenset({
    "REAL_SLICER_INVOCATION",
    "REAL_SLICER_RETRY",
    "CACHE_HIT",
    "VERIFICATION_ONLY",
    "MOCK_EVALUATION",
    "PLANNING_ONLY",
    "GEOMETRY_REJECTION",
})


@dataclass
class SlicerExecutionEvent:
    execution_id: str
    event_kind: str
    request_id: str | None = None
    candidate_fingerprint: str | None = None
    algorithm_version: str | None = None
    geometry_fingerprint: str | None = None
    started_at: float = 0.0
    ended_at: float = 0.0
    runtime_s: float = 0.0
    exit_code: int | None = None
    timed_out: bool = False
    retry_count: int = 0
    execution_purpose: str = "slice"
    error_class: str | None = None
    artifact_identity: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def sanitize_error_class(exc_or_msg: Any) -> str | None:
    if exc_or_msg is None:
        return None
    text = str(exc_or_msg).lower()
    if not text:
        return None
    if "timeout" in text:
        return "timeout"
    if "floating_region" in text:
        return "floating_region"
    if "strict_support_free" in text:
        return "strict_support_free_violation"
    if "applied_settings" in text or "requested settings" in text:
        return "applied_settings_mismatch"
    if "ironing" in text:
        return "ironing_verification_failed"
    if "not found" in text or "filenotfound" in text or "missing" in text:
        return "missing_dependency_or_profile"
    if "exited with code" in text or "executable" in text:
        return "slicer_nonzero_exit"
    return type(exc_or_msg).__name__ if isinstance(exc_or_msg, BaseException) else "runtime_error"


class SlicerTelemetrySession:
    """Thread-safe collector for slicer execution events within a request/benchmark scope."""

    def __init__(self, request_id: str | None = None) -> None:
        self.request_id = request_id or f"req-{uuid.uuid4().hex[:12]}"
        self._lock = threading.Lock()
        self._events: list[SlicerExecutionEvent] = []

    def record(self, event: SlicerExecutionEvent) -> SlicerExecutionEvent:
        if event.event_kind not in EVENT_KINDS:
            raise ValueError(f"Unsupported slicer telemetry event_kind: {event.event_kind}")
        if event.request_id is None:
            event.request_id = self.request_id
        with self._lock:
            self._events.append(event)
        return event

    def events(self) -> list[dict[str, Any]]:
        with self._lock:
            return [e.as_dict() for e in self._events]

    def summary(self) -> dict[str, Any]:
        with self._lock:
            counts = {k: 0 for k in sorted(EVENT_KINDS)}
            real_runtime_s = 0.0
            for e in self._events:
                counts[e.event_kind] = counts.get(e.event_kind, 0) + 1
                if e.event_kind in {"REAL_SLICER_INVOCATION", "REAL_SLICER_RETRY"}:
                    real_runtime_s += float(e.runtime_s or 0.0)
            total_real = counts["REAL_SLICER_INVOCATION"] + counts["REAL_SLICER_RETRY"]
            return {
                "request_id": self.request_id,
                "total_events": len(self._events),
                "total_real_launches": total_real,
                "real_slicer_invocations": counts["REAL_SLICER_INVOCATION"],
                "real_slicer_retries": counts["REAL_SLICER_RETRY"],
                "cache_hits": counts["CACHE_HIT"],
                "verification_only": counts["VERIFICATION_ONLY"],
                "mock_evaluations": counts["MOCK_EVALUATION"],
                "planning_only": counts["PLANNING_ONLY"],
                "geometry_rejections": counts["GEOMETRY_REJECTION"],
                "real_slicer_runtime_s": round(real_runtime_s, 4),
                "counts": counts,
            }


_CURRENT_SESSION: ContextVar[SlicerTelemetrySession | None] = ContextVar("ai3d_slicer_telemetry_session", default=None)
_CURRENT_PURPOSE: ContextVar[str] = ContextVar("ai3d_slicer_execution_purpose", default="slice")
_GLOBAL_LOCK = threading.Lock()
_GLOBAL_TOTAL_REAL_LAUNCHES = 0


def current_telemetry_session() -> SlicerTelemetrySession | None:
    return _CURRENT_SESSION.get()


def current_execution_purpose() -> str:
    return _CURRENT_PURPOSE.get()


@contextmanager
def slicer_telemetry_scope(request_id: str | None = None, *, purpose: str | None = None) -> Iterator[SlicerTelemetrySession]:
    session = SlicerTelemetrySession(request_id=request_id)
    tok_sess = _CURRENT_SESSION.set(session)
    tok_purp = _CURRENT_PURPOSE.set(purpose) if purpose else None
    try:
        yield session
    finally:
        if tok_purp is not None:
            _CURRENT_PURPOSE.reset(tok_purp)
        _CURRENT_SESSION.reset(tok_sess)


@contextmanager
def slicer_purpose_scope(purpose: str) -> Iterator[None]:
    tok = _CURRENT_PURPOSE.set(purpose)
    try:
        yield
    finally:
        _CURRENT_PURPOSE.reset(tok)


def global_real_launch_count() -> int:
    with _GLOBAL_LOCK:
        return _GLOBAL_TOTAL_REAL_LAUNCHES


def record_slicer_event(
    event_kind: str,
    *,
    request_id: str | None = None,
    candidate_fingerprint: str | None = None,
    algorithm_version: str | None = None,
    geometry_fingerprint: str | None = None,
    started_at: float | None = None,
    ended_at: float | None = None,
    runtime_s: float | None = None,
    exit_code: int | None = None,
    timed_out: bool = False,
    retry_count: int = 0,
    execution_purpose: str | None = None,
    error_class: str | None = None,
    artifact_identity: str | None = None,
) -> SlicerExecutionEvent:
    global _GLOBAL_TOTAL_REAL_LAUNCHES
    now = time.time()
    s_at = now if started_at is None else float(started_at)
    e_at = now if ended_at is None else float(ended_at)
    rt = max(0.0, e_at - s_at) if runtime_s is None else float(runtime_s)
    event = SlicerExecutionEvent(
        execution_id=f"exec-{uuid.uuid4().hex[:12]}",
        event_kind=event_kind,
        request_id=request_id,
        candidate_fingerprint=candidate_fingerprint,
        algorithm_version=algorithm_version,
        geometry_fingerprint=geometry_fingerprint,
        started_at=round(s_at, 6),
        ended_at=round(e_at, 6),
        runtime_s=round(rt, 4),
        exit_code=exit_code,
        timed_out=bool(timed_out),
        retry_count=int(retry_count),
        execution_purpose=execution_purpose or _CURRENT_PURPOSE.get(),
        error_class=error_class,
        artifact_identity=artifact_identity,
    )
    if event_kind in {"REAL_SLICER_INVOCATION", "REAL_SLICER_RETRY"}:
        with _GLOBAL_LOCK:
            _GLOBAL_TOTAL_REAL_LAUNCHES += 1
    sess = _CURRENT_SESSION.get()
    if sess is not None:
        sess.record(event)
    return event
