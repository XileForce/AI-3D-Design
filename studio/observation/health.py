"""Worker health reporting, identity verification, and log rotation."""

from __future__ import annotations

import json
import logging
import os
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from studio.observation.evidence import _atomic_write_json, free_disk_mb, storage_usage_bytes


def worker_state_path(root: Path) -> Path:
    return root / "worker_state.json"


def worker_lock_path(root: Path) -> Path:
    return root / "worker.lock"


def stop_flag_path(root: Path) -> Path:
    return root / "worker.stop"


def log_path(root: Path) -> Path:
    return root / "observer.log"


def configure_logger(root: Path, *, max_bytes: int = 2_000_000, backups: int = 3) -> logging.Logger:
    root.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("ai3d.observation.worker")
    logger.setLevel(logging.INFO)
    if not any(isinstance(h, RotatingFileHandler) for h in logger.handlers):
        handler = RotatingFileHandler(
            str(log_path(root)),
            maxBytes=max(100_000, int(max_bytes)),
            backupCount=max(1, int(backups)),
            encoding="utf-8",
        )
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)
    return logger


def is_pid_alive(pid: int | None) -> bool:
    if not pid or int(pid) <= 0:
        return False
    target = int(pid)
    if os.name == "nt":
        import ctypes
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, target)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            return bool(ok and code.value == STILL_ACTIVE)
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(target, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def write_worker_state(root: Path, state: dict[str, Any]) -> None:
    root.mkdir(parents=True, exist_ok=True)
    _atomic_write_json(worker_state_path(root), state)


def read_worker_state(root: Path) -> dict[str, Any]:
    path = worker_state_path(root)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def build_health_report(root: Path, *, heartbeat_stale_s: float = 45.0, telemetry_stale_s: float = 60.0) -> dict[str, Any]:
    state = read_worker_state(root)
    pid = state.get("pid")
    alive = is_pid_alive(pid)
    now = time.time()
    last_hb = float(state.get("last_heartbeat") or 0.0)
    hb_age = (now - last_hb) if last_hb else None
    healthy = bool(alive and hb_age is not None and hb_age <= heartbeat_stale_s)
    last_tel = float(state.get("last_telemetry_at") or 0.0)
    tel_age = (now - last_tel) if last_tel else None
    telemetry_fresh = bool(alive and tel_age is not None and tel_age <= telemetry_stale_s)
    started_at = float(state.get("started_at") or 0.0)
    uptime = (now - started_at) if (alive and started_at) else 0.0
    return {
        "worker_running": bool(alive),
        "worker_healthy": healthy,
        "worker_id": state.get("worker_id"),
        "build_id": state.get("build_id"),
        "checkout_id": state.get("checkout_id"),
        "pid": pid,
        "uptime_s": round(uptime, 2),
        "last_heartbeat": last_hb or None,
        "heartbeat_age_s": round(hb_age, 2) if hb_age is not None else None,
        "last_telemetry_at": state.get("last_telemetry_at"),
        "telemetry_fresh": telemetry_fresh,
        "telemetry_mode": state.get("telemetry_mode"),
        "lifecycle_state": state.get("lifecycle_state", "UNKNOWN"),
        "connectivity": state.get("connectivity", "UNKNOWN"),
        "active_occurrence_id": state.get("active_occurrence_id"),
        "last_frame": state.get("last_frame"),
        "last_inspection": state.get("last_inspection"),
        "pending_inspections": int(state.get("pending_inspections") or 0),
        "resource_mode": state.get("resource_mode"),
        "effective_resource_policy": state.get("effective_resource_policy"),
        "errors": list(state.get("errors") or [])[-10:],
        "storage_usage_bytes": storage_usage_bytes(root),
        "free_disk_mb": round(free_disk_mb(root), 1),
        "printer_commands_issued": 0,
        "read_only": True,
    }
