"""Durable SQLite transactional inspection queue for Track 8C.1.

Guarantees:
- No silent job loss under gaming deferral, resource limits, or queue pressure.
- Survival across worker and machine restarts.
- Atomic leasing with expiration recovery.
- Exactly-once logical result publication per job.
- Priority ordering so terminal/completion/anomaly photos are never starved.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

PRIORITY_BY_REASON = {
    "failure": 1,
    "failed": 1,
    "terminal_failure": 1,
    "completion": 2,
    "completed": 2,
    "completion_pending": 2,
    "anomaly": 3,
    "first_layer": 4,
    "early_layer": 4,
    "transition": 5,
    "state_change": 5,
    "print_start": 5,
    "milestone": 6,
    "periodic": 6,
    "redundant": 7,
}

TERMINAL_STATES = frozenset({"COMPLETED", "FAILED_TERMINAL", "SUPERSEDED", "EXPIRED_BY_POLICY"})


def priority_for_reason(reason: str | None) -> int:
    text = str(reason or "").lower()
    for key, prio in PRIORITY_BY_REASON.items():
        if key in text:
            return prio
    return 6


class DurableInspectionQueue:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS inspection_jobs (
                    inspection_job_id TEXT PRIMARY KEY,
                    occurrence_id TEXT NOT NULL,
                    frame_id TEXT NOT NULL,
                    frame_path TEXT,
                    frame_content_fingerprint TEXT NOT NULL,
                    capture_timestamp REAL NOT NULL,
                    enqueue_timestamp REAL NOT NULL,
                    priority INTEGER NOT NULL DEFAULT 6,
                    requested_model TEXT NOT NULL,
                    pipeline_version TEXT NOT NULL DEFAULT '8c1.1',
                    status TEXT NOT NULL,
                    attempt_count INTEGER NOT NULL DEFAULT 0,
                    max_attempts INTEGER NOT NULL DEFAULT 3,
                    next_attempt_time REAL NOT NULL,
                    lease_owner TEXT,
                    lease_expiration REAL,
                    last_failure TEXT,
                    completion_timestamp REAL,
                    result_reference TEXT,
                    UNIQUE(occurrence_id, frame_content_fingerprint, pipeline_version)
                );

                CREATE TABLE IF NOT EXISTS inspection_attempts (
                    attempt_id TEXT PRIMARY KEY,
                    inspection_job_id TEXT NOT NULL REFERENCES inspection_jobs(inspection_job_id),
                    attempt_number INTEGER NOT NULL,
                    worker_id TEXT NOT NULL,
                    started_at REAL NOT NULL,
                    finished_at REAL,
                    outcome TEXT,
                    error TEXT
                );

                CREATE TABLE IF NOT EXISTS inspection_leases (
                    inspection_job_id TEXT PRIMARY KEY REFERENCES inspection_jobs(inspection_job_id),
                    lease_owner TEXT NOT NULL,
                    acquired_at REAL NOT NULL,
                    expires_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS inspection_results (
                    inspection_job_id TEXT PRIMARY KEY REFERENCES inspection_jobs(inspection_job_id),
                    result_id TEXT NOT NULL UNIQUE,
                    occurrence_id TEXT NOT NULL,
                    frame_id TEXT NOT NULL,
                    model TEXT,
                    assessment TEXT,
                    published_at REAL NOT NULL,
                    payload_json TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_jobs_ready
                    ON inspection_jobs(status, next_attempt_time, priority, enqueue_timestamp);
                """
            )

    def enqueue(
        self,
        *,
        occurrence_id: str,
        frame_id: str,
        frame_content_fingerprint: str,
        frame_path: str | None = None,
        capture_timestamp: float | None = None,
        priority: int | None = None,
        capture_reason: str | None = None,
        requested_model: str = "qwen3.5:9b",
        pipeline_version: str = "8c1.1",
        max_attempts: int = 3,
        initial_status: str = "PENDING",
        now: float | None = None,
    ) -> dict[str, Any]:
        ts = time.time() if now is None else now
        cap_ts = ts if capture_timestamp is None else capture_timestamp
        prio = priority if priority is not None else priority_for_reason(capture_reason)
        job_id = f"ij-{uuid.uuid4().hex[:12]}"
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                existing = conn.execute(
                    "SELECT * FROM inspection_jobs WHERE occurrence_id=? AND frame_content_fingerprint=? AND pipeline_version=?",
                    (occurrence_id, frame_content_fingerprint, pipeline_version),
                ).fetchone()
                if existing is not None:
                    conn.execute("COMMIT")
                    return {**dict(existing), "deduplicated": True}
                conn.execute(
                    """
                    INSERT INTO inspection_jobs (
                        inspection_job_id, occurrence_id, frame_id, frame_path,
                        frame_content_fingerprint, capture_timestamp, enqueue_timestamp,
                        priority, requested_model, pipeline_version, status,
                        attempt_count, max_attempts, next_attempt_time
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                    """,
                    (
                        job_id, occurrence_id, frame_id, frame_path,
                        frame_content_fingerprint, cap_ts, ts,
                        int(prio), requested_model, pipeline_version, initial_status,
                        int(max_attempts), ts,
                    ),
                )
                row = conn.execute("SELECT * FROM inspection_jobs WHERE inspection_job_id=?", (job_id,)).fetchone()
                conn.execute("COMMIT")
                return {**dict(row), "deduplicated": False}
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def recover_expired_leases(self, now: float | None = None) -> int:
        ts = time.time() if now is None else now
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                rows = conn.execute(
                    """
                    SELECT inspection_job_id, attempt_count, max_attempts
                    FROM inspection_jobs
                    WHERE status IN ('LEASED', 'RUNNING') AND (lease_expiration IS NULL OR lease_expiration <= ?)
                    """,
                    (ts,),
                ).fetchall()
                recovered = 0
                for r in rows:
                    next_state = "FAILED_TERMINAL" if int(r["attempt_count"]) >= int(r["max_attempts"]) else "RETRY_SCHEDULED"
                    conn.execute(
                        """
                        UPDATE inspection_jobs
                        SET status=?, lease_owner=NULL, lease_expiration=NULL, next_attempt_time=?, last_failure='lease_expired'
                        WHERE inspection_job_id=?
                        """,
                        (next_state, ts, r["inspection_job_id"]),
                    )
                    conn.execute("DELETE FROM inspection_leases WHERE inspection_job_id=?", (r["inspection_job_id"],))
                    recovered += 1
                conn.execute("COMMIT")
                return recovered
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def claim_next_job(
        self,
        worker_id: str,
        *,
        lease_s: float = 120.0,
        now: float | None = None,
        include_deferred: bool = True,
    ) -> dict[str, Any] | None:
        ts = time.time() if now is None else now
        self.recover_expired_leases(ts)
        eligible = ("PENDING", "RETRY_SCHEDULED", "DEFERRED_RESOURCE", "DEFERRED_DEPENDENCY") if include_deferred else ("PENDING", "RETRY_SCHEDULED")
        placeholders = ",".join("?" for _ in eligible)
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(
                    f"""
                    SELECT * FROM inspection_jobs
                    WHERE status IN ({placeholders}) AND next_attempt_time <= ?
                    ORDER BY priority ASC, enqueue_timestamp ASC
                    LIMIT 1
                    """,
                    (*eligible, ts),
                ).fetchone()
                if row is None:
                    conn.execute("COMMIT")
                    return None
                job_id = row["inspection_job_id"]
                attempt_no = int(row["attempt_count"]) + 1
                expires_at = ts + max(5.0, float(lease_s))
                conn.execute(
                    """
                    UPDATE inspection_jobs
                    SET status='LEASED', attempt_count=?, lease_owner=?, lease_expiration=?
                    WHERE inspection_job_id=?
                    """,
                    (attempt_no, worker_id, expires_at, job_id),
                )
                conn.execute(
                    """
                    INSERT OR REPLACE INTO inspection_leases(inspection_job_id, lease_owner, acquired_at, expires_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (job_id, worker_id, ts, expires_at),
                )
                attempt_id = f"att-{uuid.uuid4().hex[:10]}"
                conn.execute(
                    """
                    INSERT INTO inspection_attempts(attempt_id, inspection_job_id, attempt_number, worker_id, started_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (attempt_id, job_id, attempt_no, worker_id, ts),
                )
                updated = conn.execute("SELECT * FROM inspection_jobs WHERE inspection_job_id=?", (job_id,)).fetchone()
                conn.execute("COMMIT")
                return {**dict(updated), "attempt_id": attempt_id}
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def _authorize_lease(
        self,
        conn: sqlite3.Connection,
        job_id: str,
        *,
        attempt_id: str | None,
        worker_id: str | None,
        now: float,
    ) -> str | None:
        job = conn.execute(
            "SELECT status, lease_owner, lease_expiration FROM inspection_jobs WHERE inspection_job_id=?",
            (job_id,),
        ).fetchone()
        if job is None:
            return "missing"
        if job["status"] not in {"LEASED", "RUNNING"}:
            return "not_leased"
        if job["lease_expiration"] is not None and float(job["lease_expiration"]) < float(now):
            return "lease_expired"
        if worker_id and job["lease_owner"] and job["lease_owner"] != worker_id:
            return "stale_worker"
        if attempt_id:
            attempt = conn.execute(
                "SELECT worker_id, finished_at FROM inspection_attempts WHERE attempt_id=?",
                (attempt_id,),
            ).fetchone()
            if attempt is None or attempt["finished_at"] is not None:
                return "stale_attempt"
            if job["lease_owner"] and attempt["worker_id"] != job["lease_owner"]:
                return "stale_attempt"
        return None

    def renew_lease(self, job_id: str, *, worker_id: str, attempt_id: str, lease_s: float = 120.0, now: float | None = None) -> dict[str, Any]:
        ts = time.time() if now is None else now
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                denied = self._authorize_lease(conn, job_id, attempt_id=attempt_id, worker_id=worker_id, now=ts)
                if denied:
                    conn.execute("COMMIT")
                    return {"renewed": False, "reason": denied}
                expires = ts + max(5.0, float(lease_s))
                conn.execute(
                    "UPDATE inspection_jobs SET lease_expiration=? WHERE inspection_job_id=?",
                    (expires, job_id),
                )
                conn.execute(
                    "UPDATE inspection_leases SET expires_at=? WHERE inspection_job_id=?",
                    (expires, job_id),
                )
                conn.execute("COMMIT")
                return {"renewed": True, "expires_at": expires}
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def defer_job(
        self,
        job_id: str,
        *,
        status: str = "DEFERRED_RESOURCE",
        reason: str = "gaming_mode",
        retry_after_s: float = 5.0,
        attempt_id: str | None = None,
        worker_id: str | None = None,
        now: float | None = None,
    ) -> dict[str, Any]:
        if status not in {"DEFERRED_RESOURCE", "DEFERRED_DEPENDENCY", "RETRY_SCHEDULED"}:
            raise ValueError(f"Invalid deferral status: {status}")
        ts = time.time() if now is None else now
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                if attempt_id or worker_id:
                    denied = self._authorize_lease(conn, job_id, attempt_id=attempt_id, worker_id=worker_id, now=ts)
                    if denied:
                        conn.execute("COMMIT")
                        return {"deferred": False, "reason": denied}
                # Resource deferral should not burn retry attempts
                if status in {"DEFERRED_RESOURCE", "DEFERRED_DEPENDENCY"}:
                    conn.execute(
                        """
                        UPDATE inspection_jobs
                        SET status=?, lease_owner=NULL, lease_expiration=NULL,
                            attempt_count=MAX(0, attempt_count - 1),
                            next_attempt_time=?, last_failure=?
                        WHERE inspection_job_id=?
                        """,
                        (status, ts + max(0.0, float(retry_after_s)), reason, job_id),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE inspection_jobs
                        SET status=?, lease_owner=NULL, lease_expiration=NULL,
                            next_attempt_time=?, last_failure=?
                        WHERE inspection_job_id=?
                        """,
                        (status, ts + max(0.0, float(retry_after_s)), reason, job_id),
                    )
                conn.execute("DELETE FROM inspection_leases WHERE inspection_job_id=?", (job_id,))
                if attempt_id:
                    conn.execute(
                        "UPDATE inspection_attempts SET finished_at=?, outcome=?, error=? WHERE attempt_id=?",
                        (ts, status, reason, attempt_id),
                    )
                conn.execute("COMMIT")
                return {"deferred": True}
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def fail_job(
        self,
        job_id: str,
        *,
        error: str,
        retry_after_s: float = 15.0,
        attempt_id: str | None = None,
        worker_id: str | None = None,
        now: float | None = None,
    ) -> str:
        ts = time.time() if now is None else now
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                if attempt_id or worker_id:
                    denied = self._authorize_lease(conn, job_id, attempt_id=attempt_id, worker_id=worker_id, now=ts)
                    if denied:
                        conn.execute("COMMIT")
                        return "STALE_ATTEMPT"
                row = conn.execute(
                    "SELECT attempt_count, max_attempts FROM inspection_jobs WHERE inspection_job_id=?", (job_id,)
                ).fetchone()
                if row is None:
                    conn.execute("COMMIT")
                    return "MISSING"
                terminal = int(row["attempt_count"]) >= int(row["max_attempts"])
                next_status = "FAILED_TERMINAL" if terminal else "RETRY_SCHEDULED"
                conn.execute(
                    """
                    UPDATE inspection_jobs
                    SET status=?, lease_owner=NULL, lease_expiration=NULL,
                        next_attempt_time=?, last_failure=?
                    WHERE inspection_job_id=?
                    """,
                    (next_status, ts + max(0.0, float(retry_after_s)), error[:300], job_id),
                )
                conn.execute("DELETE FROM inspection_leases WHERE inspection_job_id=?", (job_id,))
                if attempt_id:
                    conn.execute(
                        "UPDATE inspection_attempts SET finished_at=?, outcome=?, error=? WHERE attempt_id=?",
                        (ts, next_status, error[:300], attempt_id),
                    )
                conn.execute("COMMIT")
                return next_status
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def complete_job(
        self,
        job_id: str,
        *,
        result_id: str,
        payload: dict[str, Any],
        attempt_id: str | None = None,
        worker_id: str | None = None,
        now: float | None = None,
    ) -> dict[str, Any]:
        ts = time.time() if now is None else now
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                existing = conn.execute(
                    "SELECT result_id FROM inspection_results WHERE inspection_job_id=?", (job_id,)
                ).fetchone()
                if existing is not None:
                    conn.execute("COMMIT")
                    return {"idempotent_replay": True, "published": True, "result_id": existing["result_id"]}
                if attempt_id or worker_id:
                    denied = self._authorize_lease(conn, job_id, attempt_id=attempt_id, worker_id=worker_id, now=ts)
                    if denied:
                        conn.execute("COMMIT")
                        return {"published": False, "idempotent_replay": False, "reason": denied}
                job = conn.execute(
                    "SELECT occurrence_id, frame_id FROM inspection_jobs WHERE inspection_job_id=?", (job_id,)
                ).fetchone()
                if job is None:
                    conn.execute("ROLLBACK")
                    raise KeyError(f"Unknown inspection job: {job_id}")
                conn.execute(
                    """
                    INSERT INTO inspection_results(
                        inspection_job_id, result_id, occurrence_id, frame_id,
                        model, assessment, published_at, payload_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        job_id,
                        result_id,
                        job["occurrence_id"],
                        job["frame_id"],
                        payload.get("model"),
                        payload.get("assessment"),
                        ts,
                        json.dumps(payload, sort_keys=True, default=str),
                    ),
                )
                conn.execute(
                    """
                    UPDATE inspection_jobs
                    SET status='COMPLETED', lease_owner=NULL, lease_expiration=NULL,
                        completion_timestamp=?, result_reference=?
                    WHERE inspection_job_id=?
                    """,
                    (ts, result_id, job_id),
                )
                conn.execute("DELETE FROM inspection_leases WHERE inspection_job_id=?", (job_id,))
                if attempt_id:
                    conn.execute(
                        "UPDATE inspection_attempts SET finished_at=?, outcome='COMPLETED' WHERE attempt_id=?",
                        (ts, attempt_id),
                    )
                conn.execute("COMMIT")
                return {"idempotent_replay": False, "published": True, "result_id": result_id}
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def release_deferred_now(self, status: str = "DEFERRED_RESOURCE", now: float | None = None) -> int:
        ts = time.time() if now is None else now
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "UPDATE inspection_jobs SET status='PENDING', next_attempt_time=? WHERE status=?",
                (ts, status),
            )
            return int(cur.rowcount or 0)

    def pending_count(self) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM inspection_jobs WHERE status IN ('PENDING','DEFERRED_RESOURCE','DEFERRED_DEPENDENCY','RETRY_SCHEDULED','LEASED','RUNNING')"
            ).fetchone()
            return int(row["c"]) if row else 0

    def counts_by_status(self) -> dict[str, int]:
        with self._connect() as conn:
            rows = conn.execute("SELECT status, COUNT(*) AS c FROM inspection_jobs GROUP BY status").fetchall()
            return {r["status"]: int(r["c"]) for r in rows}

    def list_results(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM inspection_results ORDER BY published_at ASC").fetchall()
            return [dict(r) for r in rows]

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM inspection_jobs WHERE inspection_job_id=?", (job_id,)).fetchone()
            return dict(row) if row else None
