"""Project manifest. Stale is recomputed from files, not trusted from the last save."""

from __future__ import annotations

import json
from pathlib import Path

from studio.fingerprint import file_sha256, source_fingerprint
from studio.readiness import OPENABLE, meaning


def read_manifest(project: Path) -> dict:
    path = project / "project.json"
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def write_manifest(project: Path, body: dict) -> None:
    (project / "project.json").write_text(json.dumps(body, indent=2), encoding="utf-8")


def update_manifest(project: Path, updates: dict) -> dict:
    """Merge updates. Publication fields already in `updates` replace the saved ones."""
    body = read_manifest(project)
    body.update(updates)
    body["manifest_version"] = 1
    body["stale"] = live_status(project, body)["stale"]
    write_manifest(project, body)
    return body


def live_status(project: Path, manifest: dict | None = None) -> dict:
    manifest = dict(manifest if manifest is not None else read_manifest(project))
    published_fp = manifest.get("published_source_fingerprint") or ""
    current_fp = source_fingerprint(project) if (project / "src" / "design.py").is_file() else ""
    source_stale = bool(published_fp) and current_fp != published_fp
    published_input = manifest.get("published_input") or ""
    recorded_input = manifest.get("published_input_fingerprint") or ""
    input_stale = False
    if published_input:
        input_path = project / published_input
        input_stale = (not input_path.is_file()) or file_sha256(input_path) != recorded_input
    artifact = manifest.get("manufacturing_artifact")
    checksum = manifest.get("manufacturing_checksum") or ""
    artifact_ok = True
    if artifact:
        path = project / artifact
        artifact_ok = path.is_file() and (not checksum or file_sha256(path) == checksum)
    return {
        "published_readiness": manifest.get("published_readiness"),
        "latest_readiness": manifest.get("latest_readiness"),
        "published_revision": manifest.get("published_revision"),
        "latest_revision": manifest.get("latest_revision"),
        "stale": source_stale or input_stale or not artifact_ok,
        "artifact_ok": artifact_ok,
        "manufacturing_artifact": artifact,
    }


def select_manufacturing_artifact(project: Path) -> tuple[Path | None, str]:
    """Return the published manufacturing file named by the manifest.

    A CAD project published before this field existed falls back to its named 3MF.
    """
    manifest = read_manifest(project)
    relative = manifest.get("manufacturing_artifact")
    if relative:
        path = (project / relative).resolve()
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
    if status["stale"]:
        detail += " The published file does not match the current source, input, or checksum."
    return {
        "allowed": allowed,
        "path": path,
        "relative": relative,
        "detail": detail,
        **status,
    }
