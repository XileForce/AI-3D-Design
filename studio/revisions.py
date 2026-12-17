"""Revision folders that can be restored without colliding in the same second."""

from __future__ import annotations

import json
import os
import shutil
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def new_revision_id(fingerprint: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    return f"{stamp}-{fingerprint[:8]}-{uuid.uuid4().hex[:8]}"


def archive_published(
    project: Path,
    revision: str,
    *,
    summary: str,
    parameters: dict | None = None,
    manifest_snapshot: dict | None = None,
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
    for rep_name in ("validation.json", "mesh_validation.json", "mesh_repair.json"):
        report = project / "reports" / rep_name
        if report.is_file():
            shutil.copy2(report, destination / rep_name)
    if parameters is not None:
        (destination / "parameters.json").write_text(json.dumps(parameters, indent=2), encoding="utf-8")
    overrides = project / "parameter_overrides.json"
    if overrides.is_file():
        shutil.copy2(overrides, destination / "parameter_overrides.json")
    if manifest_snapshot is not None:
        (destination / "manifest_snapshot.json").write_text(json.dumps(manifest_snapshot, indent=2), encoding="utf-8")
    exports = project / "exports"
    if exports.is_dir():
        shutil.copytree(exports, destination / "exports")
    previews = project / "previews"
    if previews.is_dir():
        shutil.copytree(previews, destination / "previews")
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


def keep_review_staging(staging: Path, project: Path, revision: str, summary: str) -> Path:
    """Preserve a repaired candidate that requires user fidelity review without publishing it."""
    destination = project / "archive" / "review" / revision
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
        live_overrides = project / "parameter_overrides.json"
        if live_overrides.is_file():
            shutil.copy2(live_overrides, project / "archive" / backup_id / "parameter_overrides.json")
        (project / "archive" / backup_id / "summary.txt").write_text(
            f"Automatic copy made before restoring {revision}.\n",
            encoding="utf-8",
        )
    if archived_design.is_file():
        current.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(archived_design, current)
    archived_overrides = source / "parameter_overrides.json"
    live_overrides = project / "parameter_overrides.json"
    if archived_overrides.is_file():
        shutil.copy2(archived_overrides, live_overrides)
    elif live_overrides.is_file():
        live_overrides.unlink()
    archived_exports = source / "exports"
    if archived_exports.is_dir():
        destination = project / "exports"
        if destination.exists():
            shutil.rmtree(destination)
        shutil.copytree(archived_exports, destination)
    for rep_name in ("validation.json", "mesh_validation.json", "mesh_repair.json"):
        archived_report = source / rep_name
        if archived_report.is_file():
            reports = project / "reports"
            reports.mkdir(parents=True, exist_ok=True)
            shutil.copy2(archived_report, reports / rep_name)
    archived_previews = source / "previews"
    if archived_previews.is_dir():
        dest_previews = project / "previews"
        if dest_previews.exists():
            shutil.rmtree(dest_previews)
        shutil.copytree(archived_previews, dest_previews)
    snapshot = source / "manifest_snapshot.json"
    if snapshot.is_file():
        from studio.manifest import update_manifest

        snap_data = json.loads(snapshot.read_text(encoding="utf-8"))
        update_manifest(project, snap_data)
    build_cache = project / ".cache" / "build.json"
    build_cache.unlink(missing_ok=True)
    return source


PUBLICATION_DIRS = ("exports", "reports", "previews")


def _journal_path(project: Path) -> Path:
    return project / ".cache" / "publish_journal.json"


def _backup_root(project: Path) -> Path:
    return project / ".cache" / "publish_backup"


def _write_journal(project: Path, events: list[dict]) -> None:
    path = _journal_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        handle.write(json.dumps(events))
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def _rollback(project: Path, events: list[dict]) -> None:
    """Undo only the steps that were actually completed or in-flight.

    Write-ahead intent records (`intent_backup`, `intent_replace`) are harmless
    if the move never happened, and trigger recovery if the move completed.
    """
    backup = _backup_root(project)
    for event in reversed(events):
        name = event["name"]
        action = event["action"]
        if name == "project.json":
            saved_file = backup / "project.json"
            curr_file = project / "project.json"
            if action in {"replaced_file", "intent_replace_file"} and saved_file.is_file():
                shutil.copy2(saved_file, curr_file)
            elif action in {"backed_up_file", "intent_backup_file"} and saved_file.is_file() and not curr_file.is_file():
                shutil.copy2(saved_file, curr_file)
            continue
        current = project / name
        saved = backup / name
        if action in {"replaced", "intent_replace"} and current.exists() and saved.exists():
            shutil.rmtree(current)
            shutil.move(str(saved), str(current))
        elif action == "replaced" and current.exists() and not saved.exists():
            shutil.rmtree(current)
        elif action in {"backed_up", "intent_backup"} and saved.exists() and not current.exists():
            shutil.move(str(saved), str(current))


def recover_publication(project: Path) -> bool:
    """Finish a publication that stopped between steps. Returns True if a journal was applied."""
    path = _journal_path(project)
    if not path.is_file():
        return False
    events = json.loads(path.read_text(encoding="utf-8"))
    _rollback(project, events)
    path.unlink(missing_ok=True)
    backup = _backup_root(project)
    if backup.exists():
        shutil.rmtree(backup, ignore_errors=True)
    return True


@contextmanager
def project_lock(project: Path):
    """One publisher at a time. A lock left by a dead process is removed."""
    cache = project / ".cache"
    cache.mkdir(parents=True, exist_ok=True)
    lock_path = cache / "publish.lock"
    fd = None
    for _ in range(80):
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            break
        except FileExistsError:
            if _lock_is_stale(lock_path):
                lock_path.unlink(missing_ok=True)
                continue
            time.sleep(0.05)
    else:
        raise TimeoutError(f"Another build holds {lock_path}.")
    try:
        yield
    finally:
        if fd is not None:
            os.close(fd)
        lock_path.unlink(missing_ok=True)


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        return True
    import ctypes

    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
    if handle:
        ctypes.windll.kernel32.CloseHandle(handle)
        return True
    return ctypes.windll.kernel32.GetLastError() == 5


def _lock_is_stale(lock_path: Path) -> bool:
    try:
        raw = lock_path.read_text(encoding="utf-8").strip()
    except OSError:
        return True
    if not raw:
        # Handle interrupted lock creation: give a short 0.5s grace window for PID write.
        try:
            age = time.time() - lock_path.stat().st_mtime
            return age > 0.5
        except OSError:
            return True
    try:
        pid = int(raw)
    except ValueError:
        return True
    return not _pid_alive(pid)


def publish_staging(
    staging: Path,
    project: Path,
    *,
    fail_after: str | None = None,
    manifest_updates: dict | None = None,
    cache_update: tuple[Path, dict] | None = None,
    commit_gate: Any = None,
) -> None:
    """Replace published exports, reports, previews, and metadata using one write-ahead journal.

    `fail_after` is for tests. It names a completed step, such as
    `backed_up:exports`, `replaced:reports`, or `replaced:metadata`, and raises after that step.
    Rollback uses the write-ahead journal, including a journal left by an earlier crash.
    """
    from studio.jobs import JobCancelledError

    with project_lock(project):
        if commit_gate is not None:
            if hasattr(commit_gate, "enter_commit_boundary"):
                commit_gate.enter_commit_boundary()
            elif hasattr(commit_gate, "is_set") and commit_gate.is_set():
                raise JobCancelledError("Publication cancelled before commit boundary.")
        recover_publication(project)
        backup = _backup_root(project)
        if backup.exists():
            shutil.rmtree(backup)
        backup.mkdir(parents=True)
        events: list[dict] = []
        try:
            for name in PUBLICATION_DIRS:
                incoming = staging / name
                if not incoming.exists():
                    continue
                current = project / name
                if current.exists():
                    events.append({"action": "intent_backup", "name": name})
                    _write_journal(project, events)
                    shutil.move(str(current), str(backup / name))
                    events.append({"action": "backed_up", "name": name})
                    _write_journal(project, events)
                    if fail_after == f"backed_up:{name}":
                        raise RuntimeError(f"Injected failure after backing up {name}.")
                events.append({"action": "intent_replace", "name": name})
                _write_journal(project, events)
                shutil.move(str(incoming), str(current))
                events.append({"action": "replaced", "name": name})
                _write_journal(project, events)
                if fail_after == f"replaced:{name}":
                    raise RuntimeError(f"Injected failure after replacing {name}.")

            if manifest_updates is not None:
                from studio.manifest import update_manifest

                manifest_file = project / "project.json"
                if manifest_file.is_file():
                    events.append({"action": "intent_backup_file", "name": "project.json"})
                    _write_journal(project, events)
                    shutil.copy2(manifest_file, backup / "project.json")
                    events.append({"action": "backed_up_file", "name": "project.json"})
                    _write_journal(project, events)
                events.append({"action": "intent_replace_file", "name": "project.json"})
                _write_journal(project, events)
                update_manifest(project, manifest_updates)
                events.append({"action": "replaced_file", "name": "project.json"})
                _write_journal(project, events)
                if fail_after == "replaced:metadata":
                    raise RuntimeError("Injected failure after replacing metadata.")

            if cache_update is not None:
                cache_path, cache_body = cache_update
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                tmp_cache = cache_path.with_suffix(".json.tmp")
                with tmp_cache.open("w", encoding="utf-8") as handle:
                    handle.write(json.dumps(cache_body, indent=2))
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(tmp_cache, cache_path)
        except Exception:
            _rollback(project, events)
            _journal_path(project).unlink(missing_ok=True)
            if backup.exists():
                shutil.rmtree(backup, ignore_errors=True)
            if commit_gate is not None and hasattr(commit_gate, "mark_failed"):
                commit_gate.mark_failed()
            raise
        _journal_path(project).unlink(missing_ok=True)
        shutil.rmtree(backup, ignore_errors=True)
        if commit_gate is not None and hasattr(commit_gate, "mark_committed"):
            commit_gate.mark_committed()


def _slice_journal_path(project: Path) -> Path:
    return project / ".cache" / "slice_publish_journal.json"


def _slice_backup_root(project: Path) -> Path:
    return project / ".cache" / "slice_publish_backup"


def _write_slice_journal(project: Path, events: list[dict[str, str]]) -> None:
    path = _slice_journal_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        handle.write(json.dumps(events))
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def _rollback_slice(project: Path, events: list[dict[str, str]]) -> None:
    backup = _slice_backup_root(project)
    for event in reversed(events):
        rel = event["rel"]
        action = event["action"]
        current = project / rel
        saved = backup / event["backup_name"]
        if action in {"replaced", "intent_replace"}:
            if saved.is_file():
                current.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(saved, current)
            elif current.is_file():
                current.unlink(missing_ok=True)
        elif action in {"backed_up", "intent_backup"} and saved.is_file() and not current.is_file():
            current.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(saved, current)


def recover_slice_publication(project: Path) -> bool:
    """Recover an interrupted slice publication from its write-ahead journal."""
    path = _slice_journal_path(project)
    if not path.is_file():
        return False
    events = json.loads(path.read_text(encoding="utf-8"))
    _rollback_slice(project, events)
    path.unlink(missing_ok=True)
    backup = _slice_backup_root(project)
    if backup.exists():
        shutil.rmtree(backup, ignore_errors=True)
    return True


def publish_slice_transaction(
    project: Path,
    *,
    sliced_3mf_src: Path,
    sliced_3mf_rel: str,
    report_body: dict[str, Any],
    report_rel: str,
    manifest_updates: dict[str, Any],
    fail_after: str | None = None,
) -> None:
    """Atomically publish sliced 3MF, slice report, and project.json via write-ahead journal.

    `fail_after` supports deterministic interruption tests:
    `backed_up:sliced_3mf`, `replaced:sliced_3mf`,
    `backed_up:slice_report`, `replaced:slice_report`,
    `backed_up:metadata`, `replaced:metadata`.
    """
    from studio.manifest import read_manifest, update_manifest
    import hashlib
    import time as _time
    import uuid as _uuid

    recover_slice_publication(project)
    backup = _slice_backup_root(project)
    if backup.exists():
        shutil.rmtree(backup)
    backup.mkdir(parents=True, exist_ok=True)
    events: list[dict[str, str]] = []
    prev_manifest = read_manifest(project)
    prev_rev = prev_manifest.get("published_revision") or prev_manifest.get("slice_revision")
    pub_id = f"pub-{_uuid.uuid4().hex[:12]}"
    pub_started = _time.time()
    src_sha = hashlib.sha256(sliced_3mf_src.read_bytes()).hexdigest() if sliced_3mf_src.is_file() else None
    pub_record_rel = "reports/publication_record.json"

    def _backup_target(step_name: str, rel: str, backup_name: str) -> None:
        curr = project / rel
        if curr.is_file():
            events.append({"action": "intent_backup", "name": step_name, "rel": rel, "backup_name": backup_name})
            _write_slice_journal(project, events)
            shutil.copy2(curr, backup / backup_name)
            events.append({"action": "backed_up", "name": step_name, "rel": rel, "backup_name": backup_name})
            _write_slice_journal(project, events)
            if fail_after == f"backed_up:{step_name}":
                raise RuntimeError(f"Injected failure after backing up {step_name}.")

    def _replace_file(step_name: str, rel: str, backup_name: str, src_bytes: bytes | None = None, src_path: Path | None = None) -> None:
        curr = project / rel
        curr.parent.mkdir(parents=True, exist_ok=True)
        tmp = curr.with_suffix(curr.suffix + ".tmp")
        events.append({"action": "intent_replace", "name": step_name, "rel": rel, "backup_name": backup_name})
        _write_slice_journal(project, events)
        if src_path is not None:
            shutil.copy2(src_path, tmp)
        else:
            with tmp.open("wb") as handle:
                handle.write(src_bytes or b"")
                handle.flush()
                os.fsync(handle.fileno())
        os.replace(tmp, curr)
        events.append({"action": "replaced", "name": step_name, "rel": rel, "backup_name": backup_name})
        _write_slice_journal(project, events)
        if fail_after == f"replaced:{step_name}":
            raise RuntimeError(f"Injected failure after replacing {step_name}.")

    try:
        _backup_target("sliced_3mf", sliced_3mf_rel, "sliced.3mf")
        _replace_file("sliced_3mf", sliced_3mf_rel, "sliced.3mf", src_path=sliced_3mf_src)

        _backup_target("slice_report", report_rel, "slice_report.json")
        _replace_file(
            "slice_report",
            report_rel,
            "slice_report.json",
            src_bytes=json.dumps(report_body, indent=2).encode("utf-8"),
        )

        _backup_target("metadata", "project.json", "project.json")
        events.append({"action": "intent_replace", "name": "metadata", "rel": "project.json", "backup_name": "project.json"})
        _write_slice_journal(project, events)
        update_manifest(project, manifest_updates)
        events.append({"action": "replaced", "name": "metadata", "rel": "project.json", "backup_name": "project.json"})
        _write_slice_journal(project, events)
        if fail_after == "replaced:metadata":
            raise RuntimeError("Injected failure after replacing metadata.")

        published_path = project / sliced_3mf_rel
        pub_sha = hashlib.sha256(published_path.read_bytes()).hexdigest() if published_path.is_file() else None
        cfg_body = (report_body.get("configuration") or {}) if isinstance(report_body, dict) else {}
        pub_record = {
            "publication_id": pub_id,
            "candidate_id": cfg_body.get("configuration_fingerprint") or manifest_updates.get("slice_settings_fingerprint"),
            "selected_configuration_fingerprint": manifest_updates.get("slice_settings_fingerprint") or cfg_body.get("configuration_fingerprint"),
            "source_artifact_sha256": src_sha,
            "published_artifact_sha256": pub_sha,
            "publication_started": pub_started,
            "publication_completed": _time.time(),
            "publication_rolled_back": False,
            "previous_revision_identity": prev_rev,
            "published_revision_identity": manifest_updates.get("slice_revision") or manifest_updates.get("published_revision") or prev_rev,
            "verification_reference": {
                "slice_report": report_rel,
                "slice_report_checksum": manifest_updates.get("slice_report_checksum"),
                "verified": bool(report_body.get("verified")) if isinstance(report_body, dict) else False,
            },
        }
        _backup_target("publication_record", pub_record_rel, "publication_record.json")
        _replace_file(
            "publication_record",
            pub_record_rel,
            "publication_record.json",
            src_bytes=json.dumps(pub_record, indent=2).encode("utf-8"),
        )
    except Exception:
        _rollback_slice(project, events)
        _slice_journal_path(project).unlink(missing_ok=True)
        if backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
        raise

    _slice_journal_path(project).unlink(missing_ok=True)
    shutil.rmtree(backup, ignore_errors=True)
