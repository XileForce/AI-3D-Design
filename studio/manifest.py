"""Project manifest. Stale is recomputed from files, not trusted from the last save."""

from __future__ import annotations

import json
import os
from pathlib import Path

from studio.fingerprint import file_sha256, manufacturing_fingerprint, source_fingerprint
from studio.readiness import OPENABLE, meaning


def read_manifest(project: Path) -> dict:
    path = project / "project.json"
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def write_manifest(project: Path, body: dict) -> None:
    path = project / "project.json"
    tmp = path.with_suffix(".json.tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        handle.write(json.dumps(body, indent=2))
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def update_manifest(project: Path, updates: dict) -> dict:
    """Merge updates atomically. Publication fields already in `updates` replace the saved ones."""
    body = read_manifest(project)
    body.update(updates)
    body["manifest_version"] = 1
    body["stale"] = live_status(project, body)["stale"]
    write_manifest(project, body)
    return body


def _resolve_inside(project: Path, relative: str) -> Path | None:
    if not relative:
        return None
    root = project.resolve()
    candidate = (root / relative).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    return candidate


def live_status(project: Path, manifest: dict | None = None) -> dict:
    manifest = dict(manifest if manifest is not None else read_manifest(project))
    published_fp = manifest.get("published_source_fingerprint") or ""
    current_fp = source_fingerprint(project) if (project / "src" / "design.py").is_file() else ""
    source_stale = bool(published_fp) and current_fp != published_fp
    published_input = manifest.get("published_input") or ""
    recorded_input = manifest.get("published_input_fingerprint") or ""
    input_stale = False
    if published_input:
        input_path = _resolve_inside(project, published_input)
        input_stale = (input_path is None) or (not input_path.is_file()) or file_sha256(input_path) != recorded_input
    mfg_fp = manifest.get("published_manufacturing_fingerprint") or ""
    mfg_stale = bool(mfg_fp) and mfg_fp != manufacturing_fingerprint()

    artifact = manifest.get("manufacturing_artifact")
    checksum = manifest.get("manufacturing_checksum") or ""
    artifact_ok = True
    if artifact:
        path = _resolve_inside(project, artifact)
        artifact_ok = (path is not None) and path.is_file() and (not checksum or file_sha256(path) == checksum)

    report_ok = True
    validation_rel = manifest.get("validation")
    val_checksum = manifest.get("validation_checksum") or ""
    if manifest.get("published_revision") and validation_rel:
        report_path = _resolve_inside(project, validation_rel)
        if report_path is None or not report_path.is_file():
            report_ok = False
        elif val_checksum and file_sha256(report_path) != val_checksum:
            report_ok = False
        else:
            try:
                rep_data = json.loads(report_path.read_text(encoding="utf-8"))
                if not isinstance(rep_data, dict) or "readiness" not in rep_data:
                    report_ok = False
                elif rep_data.get("revision") and rep_data.get("revision") != manifest.get("published_revision"):
                    report_ok = False
            except (OSError, json.JSONDecodeError):
                report_ok = False

    fid_status = manifest.get("design_fidelity_status")
    fidelity_blocked = fid_status == "UNACCEPTABLE_RECONSTRUCTION"

    return {
        "published_readiness": manifest.get("published_readiness"),
        "latest_readiness": manifest.get("latest_readiness"),
        "published_revision": manifest.get("published_revision"),
        "latest_revision": manifest.get("latest_revision"),
        "design_fidelity_status": fid_status,
        "stale": source_stale or input_stale or mfg_stale or not artifact_ok or not report_ok or fidelity_blocked,
        "artifact_ok": artifact_ok,
        "report_ok": report_ok,
        "manufacturing_stale": mfg_stale,
        "fidelity_blocked": fidelity_blocked,
        "manufacturing_artifact": artifact,
    }


def select_manufacturing_artifact(project: Path) -> tuple[Path | None, str]:
    """Return the published manufacturing file named by the manifest, constrained to project."""
    manifest = read_manifest(project)
    relative = manifest.get("manufacturing_artifact")
    if relative:
        path = _resolve_inside(project, relative)
        if path is None:
            return None, ""
        return path, relative
    name = manifest.get("name") or project.name
    candidate = project / "exports" / "3mf" / f"{name}.3mf"
    if candidate.is_file():
        return candidate.resolve(), candidate.relative_to(project).as_posix()
    found = sorted((project / "exports" / "3mf").glob("*.3mf"))
    if len(found) == 1:
        return found[0].resolve(), found[0].relative_to(project).as_posix()
    return None, ""


def open_decision(project: Path) -> dict:
    status = live_status(project)
    state = status["published_readiness"]
    path, relative = select_manufacturing_artifact(project)
    allowed = state in OPENABLE and not status["stale"] and path is not None and path.is_file()
    detail = meaning(state) if state else "No manufacturing file has been published."
    if status["fidelity_blocked"]:
        detail += " Design fidelity was unacceptable."
    elif status["stale"]:
        detail += " The published file does not match the current source, input, report, or checksum."
    return {
        "allowed": allowed,
        "path": path,
        "relative": relative,
        "detail": detail,
        **status,
    }
