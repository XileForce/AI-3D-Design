"""Revision folders that can be restored without colliding in the same second."""

from __future__ import annotations

import json
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path


def new_revision_id(fingerprint: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    return f"{stamp}-{fingerprint[:8]}-{uuid.uuid4().hex[:8]}"


def archive_published(
    project: Path,
    revision: str,
    *,
    summary: str,
    parameters: dict | None = None,
) -> Path:
    """Copy the current published source and artifacts. Does not delete them."""
    destination = project / "archive" / revision
    if destination.exists():
        raise FileExistsError(f"Revision already exists: {destination}")
    source_dir = destination / "source"
    source_dir.mkdir(parents=True)
    design = project / "src" / "design.py"
    if design.is_file():
        shutil.copy2(design, source_dir / "design.py")
    report = project / "reports" / "validation.json"
    if report.is_file():
        shutil.copy2(report, destination / "validation.json")
    if parameters is not None:
        (destination / "parameters.json").write_text(json.dumps(parameters, indent=2), encoding="utf-8")
    exports = project / "exports"
    if exports.is_dir():
        shutil.copytree(exports, destination / "exports")
    (destination / "summary.txt").write_text(summary.strip() + "\n", encoding="utf-8")
    return destination


def keep_failed_staging(staging: Path, project: Path, revision: str, summary: str) -> Path:
    destination = project / "archive" / "failed" / revision
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        shutil.rmtree(destination)
    shutil.move(str(staging), str(destination))
    (destination / "summary.txt").write_text(summary.strip() + "\n", encoding="utf-8")
    return destination


def find_revision(project: Path, revision: str) -> Path:
    published = project / "archive" / revision
    failed = project / "archive" / "failed" / revision
    if published.is_dir():
        return published
    if failed.is_dir():
        return failed
    raise FileNotFoundError(
        f"No revision '{revision}' under {project / 'archive'}. "
        "Use the folder name, including the hash and unique suffix."
    )


def restore_revision(project: Path, revision: str) -> Path:
    """Put an archived design.py and its artifacts back.

    The current design file is copied aside first. A failed revision can be
    restored for inspection; the caller must say so.
    """
    source = find_revision(project, revision)
    archived_design = source / "source" / "design.py"
    current = project / "src" / "design.py"
    if current.is_file():
        backup_id = new_revision_id("prestore")
        backup = project / "archive" / backup_id / "source"
        backup.mkdir(parents=True)
        shutil.copy2(current, backup / "design.py")
        (project / "archive" / backup_id / "summary.txt").write_text(
            f"Automatic copy made before restoring {revision}.\n",
            encoding="utf-8",
        )
    if archived_design.is_file():
        current.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(archived_design, current)
    archived_exports = source / "exports"
    if archived_exports.is_dir():
        destination = project / "exports"
        if destination.exists():
            shutil.rmtree(destination)
        shutil.copytree(archived_exports, destination)
    archived_report = source / "validation.json"
    if archived_report.is_file():
        reports = project / "reports"
        reports.mkdir(parents=True, exist_ok=True)
        shutil.copy2(archived_report, reports / "validation.json")
    return source


def publish_staging(staging: Path, project: Path) -> None:
    """Replace published exports, reports, and previews, and roll back on failure."""
    names = ("exports", "reports", "previews")
    backup = project / ".cache" / "publish_backup"
    if backup.exists():
        shutil.rmtree(backup)
    backup.mkdir(parents=True)
    moved: list[str] = []
    try:
        for name in names:
            current = project / name
            if current.exists():
                shutil.move(str(current), str(backup / name))
            incoming = staging / name
            if incoming.exists():
                shutil.move(str(incoming), str(current))
                moved.append(name)
    except Exception:
        for name in names:
            current = project / name
            if current.exists():
                shutil.rmtree(current)
            saved = backup / name
            if saved.exists():
                shutil.move(str(saved), str(current))
        raise
    shutil.rmtree(backup, ignore_errors=True)
