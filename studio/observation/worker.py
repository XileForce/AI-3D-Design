"""Persistent single-instance background observer worker for the Bambu Lab H2D.

Strictly read-only: no printer-control imports, methods, or HTTP/WS commands.
"""

from __future__ import annotations

import json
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
from studio.observation.scheduler import CaptureDecision, CaptureScheduler
from studio.observation.telemetry import HomeAssistantTelemetryStream
from studio.printer_intelligence import load_credentials


def _build_id() -> str:
    root = Path(__file__).resolve().parents[2]
    head = root / ".git" / "HEAD"
    try:
        text = head.read_text(encoding="utf-8").strip()
        if text.startswith("ref:"):
            ref = root / ".git" / text.split(" ", 1)[1]
            return ref.read_text(encoding="utf-8").strip()[:12]
        return text[:12]
    except OSError:
        return "unknown"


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
        self.build_id = _build_id()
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
        self._rejected_events: list[dict[str, Any]] = []
        self._obligations: list[dict[str, Any]] = []
        self._awaiting_recovery_confirmation = False
        self._started_at: float = 0.0
        self._stream = HomeAssistantTelemetryStream(
            on_event=self._enqueue_event,
            stop_check=self._should_stop,
        )
        self._load_obligations()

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

    def _obligations_path(self) -> Path:
        return self.root / "capture_obligations.json"

    def _load_obligations(self) -> None:
        path = self._obligations_path()
        if not path.is_file():
            self._obligations = []
            return
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self._obligations = []
            return
        self._obligations = list(payload.get("obligations") or [])
        pending = next((row for row in self._obligations if row.get("status") in {"pending", "claimed"}), None)
        if pending and pending.get("due_epoch") is not None:
            self.scheduler.completion_followup_due = float(pending["due_epoch"])

    def _save_obligations(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self._obligations_path().write_text(
            json.dumps({"version": 1, "obligations": self._obligations}, indent=2, default=str) + "\n",
            encoding="utf-8",
        )

    def _sync_counts(self, session: dict[str, Any]) -> None:
        occ = str(session["occurrence_id"])
        frames = [row for row in self.repo.list_frames(occ, limit=10000) if not row.get("duplicate")]
        session["frame_count"] = len(frames)
        session["keyframe_count"] = sum(1 for row in frames if row.get("is_keyframe"))
        session["inspection_count"] = len(self.repo.list_inspections(occ, limit=10000))
        session["capture_obligations"] = [row for row in self._obligations if row.get("occurrence_id") == occ]
        if self._active_session and self._active_session.get("occurrence_id") == occ:
            session["lifecycle_snapshot"] = self.lifecycle.to_dict()
            session["scheduler_snapshot"] = self.scheduler.to_dict()

    def _recover_session(self) -> None:
        self._load_obligations()
        session = self.repo.active_session()
        if not session:
            return
        if session.get("lifecycle_snapshot"):
            self.lifecycle = PrintLifecycle.from_dict(session.get("lifecycle_snapshot"))
        if session.get("scheduler_snapshot"):
            self.scheduler = CaptureScheduler.from_dict(session.get("scheduler_snapshot"))
        if session.get("state") in ACTIVE_PRINT_STATES:
            self._active_session = session
            self.lifecycle.state = str(session.get("state") or self.lifecycle.state or "UNKNOWN")
            self.lifecycle.last_task_name = session.get("task_name") or self.lifecycle.last_task_name
            self._awaiting_recovery_confirmation = True
            self.lifecycle.apply({"kind": "observer_restart", "timestamp": time.time()}, now=time.time())
            self.logger.info("Recovered active session %s in state %s; capture waits for matching telemetry", session["occurrence_id"], self.lifecycle.state)
            return
        self._active_session = session
        self.lifecycle.state = str(session.get("state") or self.lifecycle.state or "UNKNOWN")
        self.lifecycle.last_task_name = session.get("task_name") or self.lifecycle.last_task_name
        self.logger.info("Recovered completed occurrence %s for pending follow-up", session["occurrence_id"])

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
                "build_id": self.build_id,
                "checkout_id": _build_id(),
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

    def _current_layer(self, event: dict[str, Any] | None = None) -> int | None:
        if event is not None and event.get("current_layer") is not None:
            try:
                return int(event["current_layer"])
            except (TypeError, ValueError):
                return None
        if self.lifecycle.last_layer is not None:
            return int(self.lifecycle.last_layer)
        if self._active_session and self._active_session.get("last_layer") is not None:
            try:
                return int(self._active_session["last_layer"])
            except (TypeError, ValueError):
                return None
        return None

    def perform_capture(
        self,
        *,
        occurrence_id: str,
        reason: str,
        is_keyframe: bool,
        protected: bool,
        now: float,
        capture_fn=None,
        progress: float | None = None,
        layer: int | None = None,
    ) -> dict[str, Any]:
        attempt = {
            "occurrence_id": occurrence_id,
            "reason": reason,
            "attempted_at": now,
            "status": "attempted",
        }
        fn = capture_fn or _fetch_h2d_camera_bytes
        data, err = fn()
        if not data:
            attempt["status"] = "camera_unavailable"
            attempt["error"] = err
            self._record_error(f"camera_capture:{err or 'empty'}")
            return {"captured": None, "attempt": attempt, "defects_implied": False}
        captured = store_frame(
            self.root,
            occurrence_id,
            data,
            state=self.lifecycle.state,
            progress=progress,
            layer=layer,
            capture_reason=reason,
            is_keyframe=is_keyframe,
            protected=protected,
            min_free_disk_mb=self.cfg.min_free_disk_mb,
            epoch=now,
        )
        if not captured.get("saved") and not captured.get("recorded"):
            attempt["status"] = captured.get("status") or "rejected"
            attempt["error"] = captured.get("reason")
            return {"captured": captured, "attempt": attempt, "defects_implied": False}
        self.scheduler.record_capture(
            now,
            state=self.lifecycle.state,
            progress=progress,
            reason=reason,
            milestone_step=self.cfg.progress_milestone_pct,
        )
        self._last_frame_meta = captured
        if captured.get("saved"):
            self._last_frame_bytes = data
            self._last_frame_occurrence = occurrence_id
        session = self.repo.get_session(occurrence_id)
        if session:
            self._sync_counts(session)
            self.repo.save_session(session)
            if self._active_session and self._active_session.get("occurrence_id") == occurrence_id:
                self._active_session = session
        if self.cfg.auto_inspect and is_keyframe and captured.get("saved"):
            import hashlib
            fp = str(captured.get("sha256") or hashlib.sha256(data).hexdigest())
            self.inspect_queue.enqueue(
                occurrence_id=occurrence_id,
                frame_id=captured["frame_id"],
                frame_path=captured.get("path"),
                frame_content_fingerprint=fp,
                capture_timestamp=now,
                capture_reason=reason,
                requested_model=self.cfg.ollama_model,
                now=now,
            )
        if reason == "post_completion_followup":
            for row in self._obligations:
                if row.get("occurrence_id") == occurrence_id and row.get("status") in {"pending", "claimed"}:
                    row["status"] = "completed"
            self.scheduler.completion_followup_due = None
            self._save_obligations()
        attempt["status"] = "duplicate" if captured.get("duplicate") else "saved"
        return {"captured": captured, "attempt": attempt, "defects_implied": False}

    def process_event(self, event: dict[str, Any], *, now: float | None = None, capture_fn=None) -> dict[str, Any]:
        ts = time.time() if now is None else now
        prev_state = self.lifecycle.state
        res = self.lifecycle.apply(event, now=ts)
        if res.get("rejected") or res.get("reason") in {
            "duplicate_or_out_of_order_sequence",
            "out_of_order_timestamp",
            "malformed_telemetry",
            "stale_telemetry_ignored",
            "progress_drop_ambiguous",
            "terminal_identity_mismatch",
            "retired_identity",
        }:

            self._rejected_events.append({"event": {k: event.get(k) for k in ("source", "sequence", "progress", "state", "timestamp")}, "reason": res.get("reason"), "at": ts})
            return {"lifecycle": res, "capture_decision": "rejected", "captured": None, "rejected": True}

        if self._awaiting_recovery_confirmation:
            matched = event.get("kind") == "telemetry" and (
                (event.get("start_time") and event.get("start_time") == self.lifecycle.start_time)
                or (event.get("task_name") and event.get("task_name") == self.lifecycle.last_task_name)
            )
            if not matched and not res.get("new_job"):
                return {"lifecycle": res, "capture_decision": "awaiting_recovery_confirmation", "captured": None}
            self._awaiting_recovery_confirmation = False
        if event.get("kind") == "telemetry":
            self._last_telemetry_at = ts
            reopened = False
            for row in self._obligations:
                if row.get("status") == "deferred":
                    row["status"] = "pending"
                    reopened = True
            if reopened:
                self._save_obligations()

        if res.get("new_job") or (self._active_session is None and self.lifecycle.state in ACTIVE_PRINT_STATES):
            if self._active_session is not None:
                for row in self._obligations:
                    if row.get("occurrence_id") == self._active_session.get("occurrence_id") and row.get("status") == "pending":
                        row["status"] = "superseded"
                self._save_obligations()
            self._active_session = self.repo.new_occurrence(
                task_name=event.get("task_name"),
                gcode_filename=event.get("gcode_filename"),
                association_confidence="UNASSOCIATED",
                state=self.lifecycle.state,
                now=ts,
            )
            self.scheduler = CaptureScheduler()
            self._last_frame_bytes = None
            self._last_frame_meta = None
            self._last_frame_occurrence = self._active_session["occurrence_id"]
            self.logger.info("New physical occurrence %s (%s)", self._active_session["occurrence_id"], self.lifecycle.state)

        if res.get("changed") and self.lifecycle.state == "COMPLETED" and self._active_session is not None:
            self._ensure_followup_obligation(self._active_session["occurrence_id"], ts)

        if self._active_session is not None:
            self._active_session["state"] = self.lifecycle.state
            self._active_session["printer_reported_complete"] = self.lifecycle.printer_reported_complete
            self._active_session["device_status"] = self.lifecycle.device_status
            if res.get("new_job") or self.lifecycle.last_progress is not None:
                self._active_session["last_progress"] = self.lifecycle.last_progress
            if res.get("new_job") or self.lifecycle.last_layer is not None:
                self._active_session["last_layer"] = self.lifecycle.last_layer
            if res.get("new_job") or self.lifecycle.total_layers is not None:
                self._active_session["total_layers"] = self.lifecycle.total_layers
            if res.get("new_job"):
                self._last_inspection = None
            if res.get("changed"):
                self._active_session.setdefault("transitions", []).append({
                    "from": prev_state,
                    "to": self.lifecycle.state,
                    "reason": res.get("reason"),
                    "timestamp": ts,
                })
            append_telemetry(self.root, self._active_session["occurrence_id"], event)
            self._sync_counts(self._active_session)
            self.repo.save_session(self._active_session)

        decision = self.scheduler.evaluate(
            state=self.lifecycle.state,
            previous_state=prev_state,
            progress=self.lifecycle.last_progress,
            layer=self._current_layer(event),
            now=ts,
            cfg=self.cfg,
        )
        captured = None
        if decision.reason == "post_completion_followup":
            claimed = self._claim_followup(now=ts)
            if claimed is None:
                decision = CaptureDecision(False, "followup_already_claimed")
        if decision.should_capture and self._active_session is not None:
            result = self.perform_capture(
                occurrence_id=self._active_session["occurrence_id"],
                reason=decision.reason,
                is_keyframe=decision.is_keyframe,
                protected=decision.protected,
                now=ts,
                capture_fn=capture_fn,
                progress=self.lifecycle.last_progress,
                layer=self._current_layer(event),
            )
            captured = result.get("captured")
            if decision.reason == "post_completion_followup" and not (captured and (captured.get("saved") or captured.get("recorded"))):
                for row in self._obligations:
                    if row.get("status") == "claimed":
                        row["status"] = "pending"
                self._save_obligations()
        return {"lifecycle": res, "capture_decision": decision.reason, "captured": captured}

    def set_resource_mode(self, mode: str) -> str:
        self.cfg.resource_mode = str(mode or "AUTOMATIC").upper()
        self.cfg.validated()
        from studio.observation.configuration import save_config
        save_config(self.cfg, self.root)
        return self.cfg.resource_mode

    def _prior_frame(self, occurrence_id: str, *, frame_id: str, epoch: float, digest: str | None) -> bytes | None:
        rows = self.repo.list_frames(occurrence_id, limit=10000)
        earlier = [
            row for row in rows
            if row.get("frame_id") != frame_id
            and not row.get("duplicate")
            and float(row.get("epoch") or 0) < float(epoch)
            and (not digest or row.get("sha256") != digest)
        ]
        if not earlier:
            return None
        earlier.sort(key=lambda row: float(row.get("epoch") or 0))
        chosen = earlier[-1]
        path = self.root / str(chosen.get("relative_path") or "")
        if not path.is_file():
            return None
        data = path.read_bytes()
        import hashlib
        if chosen.get("sha256") and hashlib.sha256(data).hexdigest() != chosen.get("sha256"):
            return None
        return data

    def process_one_inspection(self, *, inspect_fn=None, now: float | None = None) -> dict[str, Any]:
        ts = time.time() if now is None else now
        self.cfg = load_config(self.root) if (self.root / "config.json").is_file() else self.cfg.validated()
        pending = self.inspect_queue.pending_count()
        policy = compute_resource_policy(
            self.cfg.resource_mode,
            hardware=self.hardware,
            gaming_override=self.gaming_override,
            pending_backlog=pending,
        )
        if not policy.allow_multimodal:
            return {"status": "deferred_policy", "resource_mode": self.cfg.resource_mode, "effective_mode": self.cfg.resource_mode, "model_calls": 0, "pending": pending}
        job = self.inspect_queue.claim_next_job(self.worker_id, lease_s=120.0, now=ts)
        if job is None:
            return {"status": "empty"}
        policy = compute_resource_policy(
            self.cfg.resource_mode,
            hardware=self.hardware,
            gaming_override=self.gaming_override,
            pending_backlog=pending,
        )
        if not policy.allow_multimodal:
            self.inspect_queue.defer_job(
                job["inspection_job_id"],
                status="DEFERRED_RESOURCE",
                reason=self.cfg.resource_mode.lower(),
                attempt_id=job.get("attempt_id"),
                worker_id=self.worker_id,
                now=ts,
            )
            return {"status": "deferred_policy", "resource_mode": self.cfg.resource_mode, "model_calls": 0, "pending": pending}
        job_id = job["inspection_job_id"]
        attempt_id = job.get("attempt_id")
        frame_path = job.get("frame_path")
        if not frame_path or not Path(frame_path).is_file():
            self.inspect_queue.fail_job(job_id, error="frame_file_missing", attempt_id=attempt_id, worker_id=self.worker_id, now=ts)
            return {"status": "failed", "reason": "frame_file_missing", "job_id": job_id}
        data = Path(frame_path).read_bytes()
        import hashlib
        digest = hashlib.sha256(data).hexdigest()
        if digest != str(job.get("frame_content_fingerprint") or ""):
            self.inspect_queue.fail_job(job_id, error="frame_digest_mismatch", attempt_id=attempt_id, worker_id=self.worker_id, now=ts)
            return {"status": "failed", "reason": "frame_digest_mismatch", "job_id": job_id}
        self.cfg = load_config(self.root) if (self.root / "config.json").is_file() else self.cfg.validated()
        policy = compute_resource_policy(
            self.cfg.resource_mode,
            hardware=self.hardware,
            gaming_override=self.gaming_override,
            pending_backlog=pending,
        )
        if not policy.allow_multimodal:
            self.inspect_queue.defer_job(
                job_id,
                status="DEFERRED_RESOURCE",
                reason=self.cfg.resource_mode.lower(),
                attempt_id=attempt_id,
                worker_id=self.worker_id,
                now=ts,
            )
            return {"status": "deferred_policy", "resource_mode": self.cfg.resource_mode, "model_calls": 0, "pending": pending}
        try:
            frames = {row.get("frame_id"): row for row in self.repo.list_frames(job["occurrence_id"], limit=10000) if not row.get("duplicate")}
            target_epoch = float(job.get("capture_timestamp") or 0)
            prev_ins = []
            for row in self.repo.list_inspections(job["occurrence_id"], limit=50):
                frame_ids = row.get("frame_ids") or []
                source = frames.get(frame_ids[0]) if frame_ids else None
                if source is None or source.get("epoch") is None:
                    continue
                if float(source["epoch"]) < target_epoch and source.get("frame_id") != job.get("frame_id"):
                    prev_ins.append(row)
            prev_frame = self._prior_frame(
                job["occurrence_id"],
                frame_id=str(job.get("frame_id") or ""),
                epoch=float(job.get("capture_timestamp") or ts),
                digest=job.get("frame_content_fingerprint"),
            )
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
            result = dict(result)
            result["occurrence_id"] = job["occurrence_id"]
            result["frame_ids"] = [job["frame_id"]]
            result["capture_timestamp"] = job.get("capture_timestamp")
            result["frame_content_fingerprint"] = digest
            finish_at = time.time() if now is None else ts
            published = self.inspect_queue.complete_job(
                job_id,
                result_id=str(result.get("inspection_id") or f"ins-{uuid.uuid4().hex[:10]}"),
                payload=result,
                attempt_id=attempt_id,
                worker_id=self.worker_id,
                now=finish_at,
            )
            if published.get("published") is False:
                return {"status": "stale_attempt", "job_id": job_id, "reason": published.get("reason")}
            store_inspection(self.root, job["occurrence_id"], result)
            self._last_inspection = result
            session = self.repo.get_session(job["occurrence_id"])
            if session:
                self._sync_counts(session)
                self.repo.save_session(session)
                if self._active_session and self._active_session.get("occurrence_id") == session["occurrence_id"]:
                    self._active_session = session
            fusion = result.get("fusion") or {}
            if fusion.get("escalate_alert") and self._active_session and self._active_session.get("occurrence_id") == job["occurrence_id"]:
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
                job_id, error=f"{exc.__class__.__name__}:{exc}", attempt_id=attempt_id, worker_id=self.worker_id, now=ts
            )
            self._record_error(f"inspection_error:{exc.__class__.__name__}")
            return {"status": next_st, "job_id": job_id, "error": str(exc)}

    def _ensure_followup_obligation(self, occurrence_id: str, now: float) -> None:
        if any(row.get("occurrence_id") == occurrence_id and row.get("reason") == "post_completion_followup" for row in self._obligations):
            return
        due = now + float(self.cfg.post_completion_delay_s)
        self._obligations.append({
            "occurrence_id": occurrence_id,
            "reason": "post_completion_followup",
            "due_epoch": due,
            "status": "pending",
        })
        self.scheduler.completion_followup_due = due
        self._save_obligations()

    def _claim_followup(self, *, now: float) -> dict[str, Any] | None:
        pending = next((row for row in self._obligations if row.get("status") in {"pending", "claimed"} and row.get("reason") == "post_completion_followup"), None)
        if pending and pending.get("status") == "claimed":
            expires = float(pending.get("claim_expires_at") or 0)
            if expires and now < expires:
                return None
            pending["status"] = "pending"
        if pending is None:
            return None
        if now < float(pending.get("due_epoch") or 0):
            return None
        pending["status"] = "claimed"
        pending["claimed_at"] = now
        pending["claim_owner"] = self.worker_id
        pending["claim_expires_at"] = now + 30.0
        self.scheduler.completion_followup_due = None
        self._save_obligations()
        return pending

    def tick(self, *, now: float, capture_fn=None) -> dict[str, Any]:
        self.inspect_queue.recover_expired_leases(now=now)
        if self._awaiting_recovery_confirmation:
            return {"status": "awaiting_recovery_confirmation", "occurrence_id": (self._active_session or {}).get("occurrence_id")}
        pending = next((row for row in self._obligations if row.get("status") in {"pending", "claimed"}), None)
        if pending:
            intervening = (
                self._active_session is not None
                and self._active_session.get("occurrence_id") != pending.get("occurrence_id")
                and self.lifecycle.state in ACTIVE_PRINT_STATES
            )
            if intervening:
                pending["status"] = "superseded"
                self._save_obligations()
                return {"status": "superseded", "occurrence_id": pending.get("occurrence_id")}
            if now >= float(pending.get("due_epoch") or 0):
                fresh = self._last_telemetry_at is not None and (now - float(self._last_telemetry_at)) <= self.cfg.stale_telemetry_s
                if not fresh:
                    pending["status"] = "deferred"
                    pending["detail"] = "freshness_unverified"
                    self._save_obligations()
                    return {"status": "deferred", "occurrence_id": pending.get("occurrence_id"), "defects_implied": False}
                claimed = self._claim_followup(now=now)
                if claimed is None:
                    return {"status": "followup_already_claimed", "occurrence_id": pending.get("occurrence_id")}
                result = self.perform_capture(
                    occurrence_id=str(pending["occurrence_id"]),
                    reason="post_completion_followup",
                    is_keyframe=True,
                    protected=True,
                    now=now,
                    capture_fn=capture_fn,
                    progress=self.lifecycle.last_progress,
                    layer=self._current_layer(),
                )
                captured = result.get("captured")
                if not (captured and (captured.get("saved") or captured.get("recorded"))):
                    claimed["status"] = "pending"
                    self._save_obligations()
                return {"status": "followup", "captured": captured}
        if self._active_session is not None and self.lifecycle.state in ACTIVE_PRINT_STATES:
            due = self.scheduler.evaluate(
                state=self.lifecycle.state,
                previous_state=self.lifecycle.state,
                progress=self._active_session.get("last_progress"),
                layer=self._current_layer(),
                now=now,
                cfg=self.cfg,
            )
            if due.should_capture:
                return self.perform_capture(
                    occurrence_id=self._active_session["occurrence_id"],
                    reason=due.reason,
                    is_keyframe=due.is_keyframe,
                    protected=due.protected,
                    now=now,
                    capture_fn=capture_fn,
                    progress=self._active_session.get("last_progress"),
                    layer=self._current_layer(),
                )
        return {"status": "idle"}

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

                if not self._should_stop() and now - self._last_tick_at >= 5.0:
                    self._last_tick_at = now
                    self.tick(now=now)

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
