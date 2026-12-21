"""Immutable session-associated photographic evidence storage.

Structure:
    observation/<occurrence_id>/
        session.json
        telemetry/
        frames/
        keyframes/
        inspections/
        annotations/
        outcome/

`latest.jpg` is maintained only as a convenience pointer and is never the sole
evidence record.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from studio.experience.photos import prepare_image

EXTERNAL_IMAGE_TRANSFERS = 0


def _atomic_write_bytes(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_bytes(data)
    tmp.replace(target)


def _atomic_write_json(target: Path, payload: dict[str, Any]) -> None:
    raw = json.dumps(payload, indent=2, sort_keys=True, default=str).encode("utf-8")
    _atomic_write_bytes(target, raw)


def _utc_and_offset() -> tuple[str, str]:
    now_local = datetime.now().astimezone()
    utc = now_local.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    offset = now_local.strftime("%z")
    return utc, offset


def free_disk_mb(path: Path) -> float:
    try:
        target = path if path.exists() else path.parent
        target.mkdir(parents=True, exist_ok=True)
        return shutil.disk_usage(str(target)).free / (1024 * 1024)
    except OSError:
        return 0.0


def storage_usage_bytes(root: Path) -> int:
    total = 0
    if not root.is_dir():
        return 0
    for p in root.rglob("*"):
        if p.is_file():
            try:
                total += p.stat().st_size
            except OSError:
                pass
    return total


def ensure_session_dirs(root: Path, occurrence_id: str) -> Path:
    session_dir = root / occurrence_id
    for sub in ("telemetry", "frames", "keyframes", "inspections", "annotations", "outcome"):
        (session_dir / sub).mkdir(parents=True, exist_ok=True)
    return session_dir


def store_frame(
    root: Path,
    occurrence_id: str,
    data: bytes,
    *,
    source: str = "h2d_camera",
    state: str = "UNKNOWN",
    progress: float | None = None,
    layer: int | None = None,
    capture_reason: str = "scheduled",
    is_keyframe: bool = False,
    protected: bool = False,
    min_free_disk_mb: float = 256.0,
    update_latest: bool = True,
    epoch: float | None = None,
) -> dict[str, Any]:
    """Validate and atomically store an immutable camera frame with metadata."""
    if free_disk_mb(root) < min_free_disk_mb:
        return {
            "saved": False,
            "status": "DISK_EXHAUSTION",
            "reason": "free_disk_below_threshold",
            "transmitted_externally": EXTERNAL_IMAGE_TRANSFERS,
        }
    if not data:
        return {"saved": False, "status": "EMPTY_FRAME", "reason": "empty_frame"}
    try:
        prepared = prepare_image(data, filename="h2d-camera.jpg")
    except Exception as exc:
        return {
            "saved": False,
            "status": "CORRUPT_FRAME",
            "reason": exc.__class__.__name__,
            "defects_implied": False,
        }

    sha = prepared["sha256"]
    session_dir = ensure_session_dirs(root, occurrence_id)
    folder = session_dir / ("keyframes" if is_keyframe else "frames")
    ext = "jpg" if str(prepared.get("format") or "").lower() in {"jpeg", "jpg"} else "png"

    # Content deduplication within this occurrence
    meta_index = session_dir / "frames_index.jsonl"
    duplicate_of = None
    if meta_index.is_file():
        for line in meta_index.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if rec.get("sha256") == sha:
                duplicate_of = rec.get("frame_id")
                break

    frame_id = f"fr-{uuid.uuid4().hex[:12]}"
    utc_ts, offset = _utc_and_offset()
    if duplicate_of:
        reason_row = {
            "frame_id": duplicate_of,
            "occurrence_id": occurrence_id,
            "utc_timestamp": utc_ts,
            "epoch": time.time() if epoch is None else float(epoch),
            "sha256": sha,
            "capture_reason": capture_reason,
            "duplicate": True,
            "duplicate_of": duplicate_of,
            "is_keyframe": is_keyframe,
            "defects_implied": False,
        }
        with meta_index.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(reason_row, sort_keys=True, default=str) + "\n")
        return {
            "saved": False,
            "recorded": True,
            "duplicate": True,
            "duplicate_of": duplicate_of,
            "frame_id": duplicate_of,
            "occurrence_id": occurrence_id,
            "sha256": sha,
            "capture_reason": capture_reason,
            "status": "DEDUPLICATED",
            "defects_implied": False,
            "transmitted_externally": EXTERNAL_IMAGE_TRANSFERS,
        }

    image_path = folder / f"{frame_id}.{ext}"
    meta_path = folder / f"{frame_id}.json"
    try:
        _atomic_write_bytes(image_path, data)
        if hashlib.sha256(image_path.read_bytes()).hexdigest() != sha:
            image_path.unlink(missing_ok=True)
            return {"saved": False, "status": "CHECKSUM_MISMATCH", "reason": "write_verification_failed"}
        metadata = {
            "frame_id": frame_id,
            "occurrence_id": occurrence_id,
            "utc_timestamp": utc_ts,
            "local_offset": offset,
            "epoch": time.time() if epoch is None else float(epoch),
            "source": source,
            "lifecycle_state": state,
            "progress": progress,
            "layer": layer,
            "sha256": sha,
            "bytes": len(data),
            "width": prepared["width"],
            "height": prepared["height"],
            "format": ext,
            "quality": prepared.get("quality") or {},
            "capture_reason": capture_reason,
            "is_keyframe": is_keyframe,
            "protected": bool(protected or state in {"FAILED", "CANCELLED", "COMPLETED"}),
            "inspection_status": "PENDING",
            "relative_path": str(image_path.relative_to(root)).replace("\\", "/"),
            "defects_implied": False,
            "transmitted_externally": EXTERNAL_IMAGE_TRANSFERS,
        }
        _atomic_write_json(meta_path, metadata)
        with meta_index.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(metadata, sort_keys=True, default=str) + "\n")
        if update_latest:
            _atomic_write_bytes(root / "latest.jpg", data)
    except OSError as exc:
        return {"saved": False, "status": "WRITE_ERROR", "reason": exc.__class__.__name__}

    return {**metadata, "saved": True, "duplicate": False, "status": "LIVE_CAMERA_VERIFIED", "path": str(image_path)}


def store_inspection(root: Path, occurrence_id: str, inspection: dict[str, Any]) -> Path:
    session_dir = ensure_session_dirs(root, occurrence_id)
    inspection_id = str(inspection.get("inspection_id") or f"ins-{uuid.uuid4().hex[:12]}")
    target = session_dir / "inspections" / f"{inspection_id}.json"
    _atomic_write_json(target, inspection)
    return target


def append_telemetry(root: Path, occurrence_id: str, event: dict[str, Any]) -> None:
    session_dir = ensure_session_dirs(root, occurrence_id)
    log_path = session_dir / "telemetry" / "events.jsonl"
    try:
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, sort_keys=True, default=str) + "\n")
    except OSError:
        pass


def enforce_retention(
    root: Path,
    *,
    max_storage_mb: float = 1024.0,
    retention_days: float = 7.0,
    now: float | None = None,
) -> dict[str, Any]:
    """Delete expired or over-budget unprotected intermediate frames with audit trail."""
    moment = time.time() if now is None else now
    cutoff = moment - retention_days * 86400.0
    removed: list[dict[str, Any]] = []
    if not root.is_dir():
        return {"removed": removed, "total_bytes": 0}

    candidates: list[tuple[float, Path, Path, dict[str, Any]]] = []
    for meta_path in root.glob("*/frames/*.json"):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if meta.get("protected"):
            continue
        rel = meta.get("relative_path")
        img_path = (root / rel) if rel else meta_path.with_suffix(".jpg")
        epoch = float(meta.get("epoch") or meta_path.stat().st_mtime)
        candidates.append((epoch, meta_path, img_path, meta))

    # Pass 1: age expiration
    survivors = []
    for epoch, meta_path, img_path, meta in sorted(candidates, key=lambda x: x[0]):
        if epoch < cutoff:
            _delete_pair(img_path, meta_path, meta, reason="retention_expired", removed=removed)
        else:
            survivors.append((epoch, meta_path, img_path, meta))

    # Pass 2: storage cap (oldest unprotected frames first)
    max_bytes = int(max_storage_mb * 1024 * 1024)
    total = storage_usage_bytes(root)
    for epoch, meta_path, img_path, meta in survivors:
        if total <= max_bytes:
            break
        size = img_path.stat().st_size if img_path.exists() else 0
        _delete_pair(img_path, meta_path, meta, reason="storage_cap", removed=removed)
        total = max(0, total - size)

    if removed:
        audit_path = root / "deletion_audit.jsonl"
        try:
            with audit_path.open("a", encoding="utf-8") as fh:
                for entry in removed:
                    fh.write(json.dumps({**entry, "deleted_at": moment}, sort_keys=True) + "\n")
        except OSError:
            pass
    return {"removed": removed, "removed_count": len(removed), "total_bytes": total, "transmitted_externally": False}


def _delete_pair(img_path: Path, meta_path: Path, meta: dict[str, Any], *, reason: str, removed: list[dict[str, Any]]) -> None:
    try:
        if img_path.exists():
            img_path.unlink()
        if meta_path.exists():
            meta_path.unlink()
        removed.append({"frame_id": meta.get("frame_id"), "occurrence_id": meta.get("occurrence_id"), "reason": reason})
    except OSError:
        pass
