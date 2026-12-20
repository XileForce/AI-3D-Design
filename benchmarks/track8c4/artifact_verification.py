"""Inspect manufacturing artifacts produced by simulated or real evaluators."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inspect_artifact(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"ok": False, "reason": "missing_artifact", "path": str(path)}
    payload = json.loads(path.read_text(encoding="utf-8"))
    required = ("duration_s", "filament_g", "material", "candidate_id", "engine_id")
    missing = [name for name in required if payload.get(name) in {None, ""}]
    return {
        "ok": not missing,
        "reason": None if not missing else "missing_fields:" + ",".join(missing),
        "path": str(path),
        "sha256": sha256_file(path),
        "duration_s": payload.get("duration_s"),
        "filament_g": payload.get("filament_g"),
        "material": payload.get("material"),
        "candidate_id": payload.get("candidate_id"),
        "engine_id": payload.get("engine_id"),
        "backend": payload.get("backend"),
        "payload": payload,
    }
