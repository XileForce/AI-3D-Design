"""Crash recovery and single-instance lock cleanup for the observer worker."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from studio.observation.health import is_pid_alive, read_worker_state, worker_lock_path


def acquire_lock(root: Path, *, worker_id: str, pid: int | None = None) -> dict[str, Any]:
    """Acquire an atomic single-instance lock, cleaning up stale locks from crashed workers."""
    root.mkdir(parents=True, exist_ok=True)
    lock = worker_lock_path(root)
    my_pid = os.getpid() if pid is None else int(pid)
    if lock.is_file():
        try:
            existing = json.loads(lock.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            existing = {}
        other_pid = existing.get("pid")
        if other_pid and int(other_pid) != my_pid and is_pid_alive(int(other_pid)):
            return {
                "acquired": False,
                "reason": "already_running",
                "owner_pid": other_pid,
                "owner_worker_id": existing.get("worker_id"),
            }
        # Stale lock from crashed worker — remove it
        try:
            lock.unlink(missing_ok=True)
        except OSError:
            pass
    payload = {
        "worker_id": worker_id,
        "pid": my_pid,
        "acquired_at": time.time(),
    }
    try:
        fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh)
    except FileExistsError:
        return {"acquired": False, "reason": "lock_contention"}
    return {"acquired": True, **payload}


def release_lock(root: Path, *, worker_id: str) -> bool:
    lock = worker_lock_path(root)
    if not lock.is_file():
        return False
    try:
        existing = json.loads(lock.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    if existing.get("worker_id") != worker_id:
        return False
    try:
        lock.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def recover_stale_state(root: Path) -> dict[str, Any]:
    """Inspect leftover lock/state files after a crash or reboot."""
    state = read_worker_state(root)
    lock = worker_lock_path(root)
    cleaned = False
    if lock.is_file():
        try:
            data = json.loads(lock.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
        if not is_pid_alive(data.get("pid")):
            lock.unlink(missing_ok=True)
            cleaned = True
    return {
        "stale_lock_cleaned": cleaned,
        "previous_occurrence_id": state.get("active_occurrence_id"),
        "previous_lifecycle_state": state.get("lifecycle_state"),
        "previous_worker_id": state.get("worker_id"),
    }
