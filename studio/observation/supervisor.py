"""Single-instance supervisor for the persistent detached H2D observer worker."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from studio.observation.configuration import default_observation_root, load_config, save_config
from studio.observation.health import build_health_report, is_pid_alive, read_worker_state, stop_flag_path
from studio.observation.recovery import recover_stale_state


def start_observer(root: Path | None = None, *, wait_s: float = 8.0) -> dict[str, Any]:
    obs_root = Path(root or default_observation_root())
    obs_root.mkdir(parents=True, exist_ok=True)
    recover_stale_state(obs_root)
    health = build_health_report(obs_root)
    if health.get("worker_running"):
        return {
            "started": False,
            "already_running": True,
            "worker_id": health.get("worker_id"),
            "pid": health.get("pid"),
            "health": health,
            "printer_commands_issued": 0,
        }

    stop_flag_path(obs_root).unlink(missing_ok=True)
    cmd = [sys.executable, "-m", "studio.observation.worker", "--root", str(obs_root)]
    creationflags = 0
    if os.name == "nt":
        creationflags = (
            getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        )
    repo_root = Path(__file__).resolve().parents[2]
    proc = subprocess.Popen(
        cmd,
        cwd=str(repo_root),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags,
        close_fds=True,
    )

    t_launch = time.time()
    deadline = t_launch + max(1.0, float(wait_s))
    while time.time() < deadline:
        state = read_worker_state(obs_root)
        hb = float(state.get("last_heartbeat") or 0.0)
        if hb >= t_launch - 0.5 and is_pid_alive(state.get("pid")):
            return {
                "started": True,
                "already_running": False,
                "worker_id": state.get("worker_id"),
                "pid": state.get("pid"),
                "health": build_health_report(obs_root),
                "printer_commands_issued": 0,
            }
        if proc.poll() is not None and not is_pid_alive(state.get("pid")):
            break
        time.sleep(0.25)

    h = build_health_report(obs_root)
    return {
        "started": bool(h.get("worker_running")),
        "already_running": False,
        "worker_id": h.get("worker_id"),
        "pid": h.get("pid") or proc.pid,
        "health": h,
        "warning": "worker_did_not_report_heartbeat_within_timeout" if not h.get("worker_healthy") else None,
        "printer_commands_issued": 0,
    }


def stop_observer(root: Path | None = None, *, wait_s: float = 25.0) -> dict[str, Any]:
    obs_root = Path(root or default_observation_root())
    state = read_worker_state(obs_root)
    pid = state.get("pid")
    worker_id = state.get("worker_id")
    if not pid or not is_pid_alive(int(pid)):
        recover_stale_state(obs_root)
        return {"stopped": True, "was_running": False, "worker_id": worker_id, "printer_commands_issued": 0}

    stop_flag_path(obs_root).write_text(str(worker_id or ""), encoding="utf-8")
    deadline = time.time() + max(1.0, float(wait_s))
    while time.time() < deadline:
        if not is_pid_alive(int(pid)):
            stop_flag_path(obs_root).unlink(missing_ok=True)
            recover_stale_state(obs_root)
            return {"stopped": True, "was_running": True, "worker_id": worker_id, "pid": pid, "printer_commands_issued": 0}
        time.sleep(0.25)

    return {
        "stopped": False,
        "was_running": True,
        "worker_id": worker_id,
        "pid": pid,
        "reason": "graceful_shutdown_timeout",
        "printer_commands_issued": 0,
    }


def _startup_script_path() -> Path:
    appdata = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
    return appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "AI3D-Observer.cmd"


def set_login_startup(enabled: bool, root: Path | None = None) -> dict[str, Any]:
    """Explicit, reversible user-level Windows login startup toggle. Never called automatically."""
    obs_root = Path(root or default_observation_root())
    cfg = load_config(obs_root)
    cfg.start_at_login = bool(enabled)
    save_config(cfg, obs_root)
    script = _startup_script_path()
    if enabled:
        repo_root = Path(__file__).resolve().parents[2]
        content = (
            "@echo off\r\n"
            f'cd /d "{repo_root}"\r\n'
            f'"{sys.executable}" -m studio.cli observe start\r\n'
        )
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text(content, encoding="utf-8")
        return {"enabled": True, "script": str(script), "reversible": True}
    script.unlink(missing_ok=True)
    return {"enabled": False, "script": str(script), "removed": True}
