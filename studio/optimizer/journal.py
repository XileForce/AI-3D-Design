"""Resumable optimization journal. A corrupt file is quarantined, not trusted."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any


def journal_path(project: Path) -> Path:
    return project / ".cache" / "optimizer" / "journal.json"


def cancel_path(project: Path) -> Path:
    return project / ".cache" / "optimizer" / "cancel.requested"


def load_journal(project: Path, context_fingerprint: str) -> dict[str, Any]:
    path = journal_path(project)
    if not path.is_file():
        return _fresh(context_fingerprint)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        _quarantine(path)
        return _fresh(context_fingerprint)
    if data.get("context_fingerprint") != context_fingerprint or data.get("schema_version") != 1:
        return _fresh(context_fingerprint)
    data.setdefault("evaluations", {})
    data.setdefault("rejected", [])
    data.setdefault("proposals", [])
    return data


def save_journal(project: Path, journal: dict[str, Any]) -> None:
    path = journal_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(journal, indent=2, default=str), encoding="utf-8")
    temp.replace(path)


def request_cancel(project: Path) -> Path:
    path = cancel_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("cancel", encoding="utf-8")
    return path


def clear_cancel(project: Path) -> None:
    path = cancel_path(project)
    if path.is_file():
        path.unlink()


def cancel_requested(project: Path | None) -> bool:
    return bool(project and cancel_path(project).is_file())


def _fresh(context_fingerprint: str) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "context_fingerprint": context_fingerprint,
        "algorithm": "apms-1",
        "proposals": [],
        "rejected": [],
        "evaluations": {},
        "frontier": [],
        "pending": [],
        "registry": {},
        "rows_state": [],
        "search_state": None,
        "budget": {},
        "rng_state": None,
        "stopping_reason": None,
    }


def _quarantine(path: Path) -> None:
    target = path.with_name(f"journal.corrupt-{uuid.uuid4().hex[:8]}.json")
    try:
        path.replace(target)
    except OSError:
        return
