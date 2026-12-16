"""Dependency-aware caches for geometry, evaluations and decisions.

A sliced-result cache does not include the selection policy. A decision cache does.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from studio.optimizer.contract import fingerprint


def _read(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _write(path: Path, body: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(body, default=str), encoding="utf-8")
    temp.replace(path)


def evaluation_key(geometry_sha: str, candidate_fingerprint: str, slicer_version: str, fidelity: str) -> str:
    return fingerprint({
        "geometry": geometry_sha,
        "candidate": candidate_fingerprint,
        "slicer": slicer_version,
        "fidelity": fidelity,
    })


def decision_key(evaluation_key_value: str, objective: str, knowledge_fingerprint: str, outcomes_fingerprint: str) -> str:
    return fingerprint({
        "evaluation": evaluation_key_value,
        "objective": objective,
        "knowledge": knowledge_fingerprint,
        "outcomes": outcomes_fingerprint,
    })


def load_evaluation(project: Path, key: str) -> dict[str, Any] | None:
    data = _read(project / ".cache" / "optimizer" / "evals" / f"{key}.json")
    if data and data.get("key") == key:
        return data
    return None


def store_evaluation(project: Path, key: str, body: dict[str, Any]) -> None:
    _write(project / ".cache" / "optimizer" / "evals" / f"{key}.json", {"key": key, **body})


def load_decision(project: Path, key: str) -> dict[str, Any] | None:
    data = _read(project / ".cache" / "optimizer" / "decisions" / f"{key}.json")
    if data and data.get("key") == key:
        return data
    return None


def store_decision(project: Path, key: str, body: dict[str, Any]) -> None:
    _write(project / ".cache" / "optimizer" / "decisions" / f"{key}.json", {"key": key, **body})


def load_report(project: Path, fp: str) -> dict[str, Any] | None:
    data = _read(project / ".cache" / "optimizer" / "reports" / f"{fp}.json")
    if data and data.get("fingerprint") == fp and isinstance(data.get("report"), dict):
        return data["report"]
    return None


def store_report(project: Path, fp: str, report: dict[str, Any]) -> None:
    _write(project / ".cache" / "optimizer" / "reports" / f"{fp}.json", {"fingerprint": fp, "report": report})

