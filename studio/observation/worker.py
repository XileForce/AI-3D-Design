"""Persistent single-instance background observer worker for the Bambu Lab H2D.

Strictly read-only: no printer-control imports, methods, or HTTP/WS commands.
"""

from __future__ import annotations

import os
import queue
import signal
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from studio.inspection.resources import compute_resource_policy
from studio.inspection.service import inspect_image
from studio.observation.configuration import ObservationConfig, default_observation_root, load_config
from studio.observation.evidence import append_telemetry, enforce_retention, store_frame, store_inspection
from studio.observation.health import configure_logger, stop_flag_path, write_worker_state
from studio.observation.inspection_queue import DurableInspectionQueue
from studio.observation.lifecycle import ACTIVE_PRINT_STATES, PrintLifecycle
from studio.observation.recovery import acquire_lock, release_lock
from studio.observation.repository import ObservationRepository
from studio.observation.scheduler import CaptureScheduler
from studio.observation.telemetry import HomeAssistantTelemetryStream
from studio.printer_intelligence import load_credentials


def _fetch_h2d_camera_bytes() -> tuple[bytes | None, str | None]:
    home = load_credentials().get("home_assistant")
    home = home if isinstance(home, dict) else {}
    entity = str(home.get("camera_entity_id") or "")
    base = str(home.get("base_url") or home.get("url") or "")
    token = str(home.get("token") or "")
    if not entity or not base or not token:
        return None, "camera_not_configured"
    if not entity.startswith("camera.") or "h2d" not in entity.lower():
        return None, "camera_is_not_the_h2d"
    url = base.rstrip("/") + "/api/camera_proxy/" + urllib.parse.quote(entity)
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + token})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = resp.read()
        return (data, None) if data else (None, "empty_frame")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return None, exc.__class__.__name__


class ObserverWorker:
    def __init__(
        self,
        root: Path | None = None,
        config: ObservationConfig | None = None,
        *,
        hardware: dict | None = None,
        gaming_override: bool | None = None,
    ):
        self.root = Path(root or default_observation_root())
        self.cfg = (config or load_config(self.root)).validated()
        self.hardware = None if hardware is None else dict(hardware)
        self.gaming_override = gaming_override
        self.worker_id = f"obs-{uuid.uuid4().hex[:12]}"
        self.repo = ObservationRepository(self.root)
        self.inspect_queue = DurableInspectionQueue(self.root / "inspection_queue.sqlite3")
        self.logger = configure_logger(self.root, max_bytes=self.cfg.log_max_bytes, backups=self.cfg.log_backups)
        self.lifecycle = PrintLifecycle()
        self.scheduler = CaptureScheduler()
        self._stop_event = threading.Event()
        self._events: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=self.cfg.max_queue_size)
        self._active_session: dict[str, Any] | None = None
        self._last_frame_meta: dict[str, Any] | None = None
        self._last_frame_bytes: bytes | None = None
        self._last_frame_occurrence: str | None = None
        self._last_inspection: dict[str, Any] | None = None
        self._last_telemetry_at: float | None = None
        self._last_retention_at: float = 0.0
        self._last_tick_at: float = 0.0
        self._errors: list[str] = []
        self._started_at: float = 0.0
        self._stream = HomeAssistantTelemetryStream(
            on_event=self._enqueue_event,
            stop_check=self._should_stop,
        )

    def _should_stop(self) -> bool:
        return self._stop_event.is_set() or stop_flag_path(self.root).is_file()

    def _enqueue_event(self, event: dict[str, Any]) -> None:
        try:
            self._events.put_nowait(event)
        except queue.Full:
            try:
                self._events.get_nowait()
            except queue.Empty:
                pass
            try:
                self._events.put_nowait(event)
            except queue.Full:
                pass

    def _recover_session(self) -> None:
        session = self.repo.active_session()
        if session and session.get("state") in ACTIVE_PRINT_STATES:
            self._active_session = session
            self.lifecycle.state = str(session.get("state") or "UNKNOWN")
            self.lifecycle.last_task_name = session.get("task_name")
            self.lifecycle.apply({"kind": "observer_restart", "timestamp": time.time()}, now=time.time())
            self.logger.info("Recovered active session %s in state %s", session["occurrence_id"], self.lifecycle.state)

    def _record_error(self, message: str) -> None:
        self._errors.append(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}: {message}")
        if len(self._errors) > 25:
            self._errors = self._errors[-25:]
        self.logger.warning("%s", message)

    def _persist_state(self) -> None:
        now = time.time()
        fresh = bool(self._last_telemetry_at and (now - self._last_telemetry_at) <= self.cfg.stale_telemetry_s)
        pending = self.inspect_queue.pending_count()
        policy = compute_resource_policy(
            self.cfg.resource_mode,
            hardware=self.hardware,
            gaming_override=self.gaming_override,
            pending_backlog=pending,
        )
        write_worker_state(
            self.root,
            {
                "worker_id": self.worker_id,
                "pid": os.getpid(),
                "started_at": self._started_at,
                "last_heartbeat": now,
                "last_telemetry_at": self._last_telemetry_at,
                "telemetry_fresh": fresh,
                "telemetry_mode": self._stream.mode,
                "lifecycle_state": self.lifecycle.state,
                "connectivity": self.lifecycle.connectivity,
                "active_occurrence_id": self._active_session.get("occurrence_id") if self._active_session else None,
                "last_frame": {
                    "frame_id": self._last_frame_meta.get("frame_id"),
                    "utc_timestamp": self._last_frame_meta.get("utc_timestamp"),
                    "quality": (self._last_frame_meta.get("quality") or {}),
                    "capture_reason": self._last_frame_meta.get("capture_reason"),
                } if self._last_frame_meta else None,
                "last_inspection": {
                    "inspection_id": self._last_inspection.get("inspection_id"),
                    "assessment": self._last_inspection.get("assessment"),
                    "model": self._last_inspection.get("model"),
                    "elapsed_s": self._last_inspection.get("elapsed_s"),
                } if self._last_inspection else None,
                "pending_inspections": pending,
                "inspection_queue_status": self.inspect_queue.counts_by_status(),
                "resource_mode": self.cfg.resource_mode,
                "effective_resource_policy": policy.to_dict(),
                "errors": self._errors[-10:],
                "printer_commands_issued": 0,
            },
        )

    def process_event(self, event: dict[str, Any], *, now: float | None = None, capture_fn=None) -> dict[str, Any]:
        ts = time.time() if now is None else now
        prev_state = self.lifecycle.state
        res = self.lifecycle.apply(event, now=ts)
        if event.get("kind") == "telemetry":
            self._last_telemetry_at = ts

        if res.get("new_job") or (self._active_session is None and self.lifecycle.state in ACTIVE_PRINT_STATES):
            self._active_session = self.repo.new_occurrence(
                task_name=event.get("task_name"),
                gcode_filename=event.get("gcode_filename"),
                association_confidence="UNASSOCIATED",
                state=self.lifecycle.state,
                now=ts,
            )
            # Cross-occurrence isolation: never leak frames, scheduler, or context across prints
            self.scheduler = CaptureScheduler()
            self._last_frame_bytes = None
            self._last_frame_meta = None
            self._last_frame_occurrence = self._active_session["occurrence_id"]
            self.logger.info("New physical occurrence %s (%s)", self._active_session["occurrence_id"], self.lifecycle.state)

        if self._active_session is not None:
            self._active_session["state"] = self.lifecycle.state
            self._active_session["printer_reported_complete"] = self.lifecycle.printer_reported_complete
            if event.get("progress") is not None:
                self._active_session["last_progress"] = event.get("progress")
            if event.get("layer") is not None:
                self._active_session["last_layer"] = event.get("layer")
            if res.get("changed"):
                self._active_session.setdefault("transitions", []).append({
                    "from": prev_state,
                    "to": self.lifecycle.state,
                    "reason": res.get("reason"),
                    "timestamp": ts,
                })
            append_telemetry(self.root, self._active_session["occurrence_id"], event)
            self.repo.save_session(self._active_session)

        decision = self.scheduler.evaluate(
            state=self.lifecycle.state,
            previous_state=prev_state,
            progress=event.get("progress"),
            layer=int(event["layer"]) if event.get("layer") is not None else None,
            now=ts,
            cfg=self.cfg,
        )
        captured = None
        if decision.should_capture and self._active_session is not None:
            fn = capture_fn or _fetch_h2d_camera_bytes
            data, err = fn()
            if data:
                captured = store_frame(
                    self.root,
                    self._active_session["occurrence_id"],
                    data,
                    state=self.lifecycle.state,
                    progress=event.get("progress"),
                    layer=int(event["layer"]) if event.get("layer") is not None else None,
                    capture_reason=decision.reason,
                    is_keyframe=decision.is_keyframe,
                    protected=decision.protected,
                    min_free_disk_mb=self.cfg.min_free_disk_mb,
                )
                if captured.get("saved"):
                    self.scheduler.record_capture(ts, state=self.lifecycle.state, progress=event.get("progress"), reason=decision.reason)
                    self._last_frame_meta = captured
                    self._active_session["frame_count"] = int(self._active_session.get("frame_count") or 0) + 1
                    if decision.is_keyframe:
                        self._active_session["keyframe_count"] = int(self._active_session.get("keyframe_count") or 0) + 1
                    self.repo.save_session(self._active_session)
                    if self.cfg.auto_inspect and decision.is_keyframe:
                        import hashlib
                        fp = str(captured.get("sha256") or hashlib.sha256(data).hexdigest())
                        self.inspect_queue.enqueue(
                            occurrence_id=self._active_session["occurrence_id"],
                            frame_id=captured["frame_id"],
                            frame_path=captured.get("path"),
                            frame_content_fingerprint=fp,
                            capture_timestamp=ts,
                            capture_reason=decision.reason,
                            requested_model=self.cfg.ollama_model,
                            now=ts,
                        )
                    self._last_frame_bytes = data
                    self._last_frame_occurrence = self._active_session["occurrence_id"]
            elif err:
                self._record_error(f"camera_capture:{err}")
        return {"lifecycle": res, "capture_decision": decision.reason, "captured": captured}

    def process_one_inspection(self, *, inspect_fn=None, now: float | None = None) -> dict[str, Any]:
        ts = time.time() if now is None else now
        pending = self.inspect_queue.pending_count()
        policy = compute_resource_policy(
            self.cfg.resource_mode,
            hardware=self.hardware,
            gaming_override=self.gaming_override,
            pending_backlog=pending,
        )
        if not policy.allow_multimodal:
            return {"status": "deferred_policy", "resource_mode": self.cfg.resource_mode, "pending": pending}
        job = self.inspect_queue.claim_next_job(self.worker_id, lease_s=120.0, now=ts)
        if job is None:
            return {"status": "empty"}
        job_id = job["inspection_job_id"]
        attempt_id = job.get("attempt_id")
        frame_path = job.get("frame_path")
        if not frame_path or not Path(frame_path).is_file():
            self.inspect_queue.fail_job(job_id, error="frame_file_missing", attempt_id=attempt_id, now=ts)
            return {"status": "failed", "reason": "frame_file_missing", "job_id": job_id}
        data = Path(frame_path).read_bytes()
        try:
            prev_ins = self.repo.list_inspections(job["occurrence_id"], limit=5)
            prev_frame = self._last_frame_bytes if self._last_frame_occurrence == job["occurrence_id"] else None
            fn = inspect_fn or inspect_image
            result = fn(
                data,
                occurrence_id=job["occurrence_id"],
                frame_ids=[job["frame_id"]],
                previous_frame=prev_frame,
                previous_inspections=prev_ins,
                resource_mode=self.cfg.resource_mode,
                endpoint=self.cfg.ollama_endpoint,
                model=job.get("requested_model") or self.cfg.ollama_model,
                timeout_s=self.cfg.ollama_timeout_s,
                retries=self.cfg.ollama_retries,
            )
            store_inspection(self.root, job["occurrence_id"], result)
            self.inspect_queue.complete_job(
                job_id,
                result_id=str(result.get("inspection_id") or f"ins-{uuid.uuid4().hex[:10]}"),
                payload=result,
                attempt_id=attempt_id,
                now=ts,
            )
            self._last_inspection = result
            session = self.repo.get_session(job["occurrence_id"])
            if session:
                session["inspection_count"] = int(session.get("inspection_count") or 0) + 1
                self.repo.save_session(session)
            fusion = result.get("fusion") or {}
            if fusion.get("escalate_alert"):
                self.scheduler.mark_anomaly(time.time())
                self.repo.record_alert({
                    "occurrence_id": job["occurrence_id"],
                    "frame_id": job["frame_id"],
                    "inspection_id": result.get("inspection_id"),
                    "category": "visual_anomaly",
                    "fusion_state": fusion.get("assessment"),
                    "summary": result.get("observation"),
                    "severity": "MODERATE" if fusion.get("assessment") == "REPEATED_ANOMALY" else "HIGH",
                })
            return {"status": "completed", "job_id": job_id, "inspection_id": result.get("inspection_id")}
        except Exception as exc:
            next_st = self.inspect_queue.fail_job(
                job_id, error=f"{exc.__class__.__name__}:{exc}", attempt_id=attempt_id, now=ts
            )
            self._record_error(f"inspection_error:{exc.__class__.__name__}")
            return {"status": next_st, "job_id": job_id, "error": str(exc)}

    def _inspection_loop(self) -> None:
        while not self._should_stop():
            res = self.process_one_inspection()
            if res.get("status") in {"empty", "deferred_policy"}:
                self._stop_event.wait(timeout=2.0)

    def run(self) -> int:
        stop_flag_path(self.root).unlink(missing_ok=True)
        lock = acquire_lock(self.root, worker_id=self.worker_id)
        if not lock.get("acquired"):
            self.logger.info("Worker did not acquire lock: %s", lock.get("reason"))
            return 2

        self._started_at = time.time()
        self._recover_session()
        self._persist_state()

        def _handle_sig(_signum, _frame):
            self._stop_event.set()

        for sig_name in ("SIGINT", "SIGTERM"):
            sig = getattr(signal, sig_name, None)
            if sig is not None:
                try:
                    signal.signal(sig, _handle_sig)
                except (OSError, ValueError):
                    pass

        ws_thread = None
        if self.cfg.use_websocket:
            ws_thread = threading.Thread(target=self._stream.run_ws_loop, name="ha-ws", daemon=True)
            ws_thread.start()

        ins_thread = threading.Thread(target=self._inspection_loop, name="local-inspect", daemon=True)
        ins_thread.start()

        last_poll = 0.0
        try:
            while not self._should_stop():
                now = time.time()
                # Process queued WS/poll events
                while True:
                    try:
                        ev = self._events.get_nowait()
                    except queue.Empty:
                        break
                    self.process_event(ev, now=now)

                # Periodic HTTP reconciliation / polling fallback
                interval = self.cfg.reconcile_interval_s if self._stream.mode == "websocket" else self.cfg.poll_interval_s
                if not self._should_stop() and now - last_poll >= interval:
                    last_poll = now
                    ev = self._stream.poll_once()
                    if ev.get("kind") == "disconnect":
                        self.process_event(ev, now=now)

                # Monotonic time-driven housekeeping: recover expired leases & evaluate due captures
                if not self._should_stop() and now - self._last_tick_at >= 5.0:
                    self._last_tick_at = now
                    self.inspect_queue.recover_expired_leases(now=now)
                    if self._active_session is not None and self.lifecycle.state in ACTIVE_PRINT_STATES:
                        due = self.scheduler.evaluate(
                            state=self.lifecycle.state,
                            previous_state=self.lifecycle.state,
                            progress=self._active_session.get("last_progress"),
                            layer=int(self._active_session["last_layer"]) if self._active_session.get("last_layer") is not None else None,
                            now=now,
                            cfg=self.cfg,
                        )
                        if due.should_capture:
                            data, err = _fetch_h2d_camera_bytes()
                            if data:
                                captured = store_frame(
                                    self.root,
                                    self._active_session["occurrence_id"],
                                    data,
                                    state=self.lifecycle.state,
                                    progress=self._active_session.get("last_progress"),
                                    layer=int(self._active_session["last_layer"]) if self._active_session.get("last_layer") is not None else None,
                                    capture_reason=due.reason,
                                    is_keyframe=due.is_keyframe,
                                    protected=due.protected,
                                    min_free_disk_mb=self.cfg.min_free_disk_mb,
                                )
                                if captured.get("saved"):
                                    self.scheduler.record_capture(now, state=self.lifecycle.state, progress=self._active_session.get("last_progress"), reason=due.reason)
                                    self._last_frame_meta = captured
                                    self._last_frame_bytes = data
                                    self._last_frame_occurrence = self._active_session["occurrence_id"]
                            elif err:
                                self._record_error(f"scheduled_camera_capture:{err}")

                # Retention housekeeping every 30 minutes
                if not self._should_stop() and now - self._last_retention_at >= 1800.0:
                    self._last_retention_at = now
                    enforce_retention(
                        self.root,
                        max_storage_mb=self.cfg.max_storage_mb,
                        retention_days=self.cfg.retention_days,
                        now=now,
                    )

                self._persist_state()
                self._stop_event.wait(timeout=0.5)
        finally:
            self._stop_event.set()
            self._persist_state()
            stop_flag_path(self.root).unlink(missing_ok=True)
            release_lock(self.root, worker_id=self.worker_id)
            self.logger.info("Observer worker %s stopped cleanly.", self.worker_id)
        return 0


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Run persistent read-only H2D observer worker.")
    parser.add_argument("--root", default=None)
    args = parser.parse_args()
    worker = ObserverWorker(root=Path(args.root) if args.root else None)
    return worker.run()


if __name__ == "__main__":
    raise SystemExit(main())
