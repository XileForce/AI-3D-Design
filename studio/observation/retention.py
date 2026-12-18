"""Local capture policy and retention. Images are not uploaded."""

from __future__ import annotations

import time
from pathlib import Path

CAPTURE_INTERVALS = {
    "IDLE": None,
    "PREPARING": 0,
    "PRINTING": 180,
    "FIRST_LAYERS": 30,
    "PAUSED": 0,
    "FAILED": 0,
    "FINISHING": 0,
    "COMPLETED": 0,
}

DEFAULT_RETENTION_S = 7 * 24 * 60 * 60


def next_capture_due(*, state: str, stage: str, last_capture_at: float | None, now: float) -> bool:
    if state in {"IDLE", "DISCONNECTED", "UNKNOWN"} and stage != "FIRST_LAYERS":
        return False
    key = "FIRST_LAYERS" if stage == "FIRST_LAYERS" else state
    interval = CAPTURE_INTERVALS.get(key)
    if interval is None:
        return False
    if interval == 0:
        return last_capture_at is None
    if last_capture_at is None:
        return True
    return now - last_capture_at >= interval


def housekeeping(root: Path, *, now: float | None = None, retention_s: float = DEFAULT_RETENTION_S, preserve: set[str] | None = None) -> dict:
    """Delete expired temporary frames. Annotated and confirmed files are named in preserve."""
    moment = time.time() if now is None else now
    preserve = preserve or set()
    removed = []
    if not root.is_dir():
        return {"removed": removed}
    for path in root.glob("*.jpg"):
        if path.name in preserve or path.name.startswith("confirmed-") or path.name.startswith("annotated-"):
            continue
        age = moment - path.stat().st_mtime
        if age > retention_s:
            path.unlink()
            removed.append(path.name)
    return {"removed": removed, "transmitted_externally": False}
