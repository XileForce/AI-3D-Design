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


def live_status(
    project: Path,
    manifest: dict | None = None,
    *,
    expected_settings_fingerprint: str | None = None,
    expected_slicer_version: str | None = None,
) -> dict:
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
    overall_stale = source_stale or input_stale or mfg_stale or not artifact_ok or not report_ok or fidelity_blocked

    slice_ok = False
    slice_stored_ok = False
    slice_config_matches = True
    slice_rel = manifest.get("slice_artifact") or ""
    if manifest.get("slice_verified") and slice_rel and not overall_stale:
        slice_path = _resolve_inside(project, slice_rel)
        slice_sha = manifest.get("slice_artifact_checksum") or ""
        slice_src_sha = manifest.get("slice_source_checksum") or ""
        slice_rev = manifest.get("slice_revision")
        pub_rev = manifest.get("published_revision")
        sfp = manifest.get("slice_settings_fingerprint") or ""
        srep_rel = manifest.get("slice_report") or ""
        srep_sha = manifest.get("slice_report_checksum") or ""

        mandatory_present = bool(slice_sha and slice_src_sha and slice_rev and sfp and srep_rel and srep_sha)
        rev_ok = bool(slice_rev) and (pub_rev is None or slice_rev == pub_rev)

        srep_ok = False
        srep_data: dict = {}
        if srep_rel:
            srep_path = _resolve_inside(project, srep_rel)
            if srep_path is not None and srep_path.is_file() and srep_sha and file_sha256(srep_path) == srep_sha:
                try:
                    srep_data = json.loads(srep_path.read_text(encoding="utf-8"))
                    if isinstance(srep_data, dict):
                        srep_sfp = srep_data.get("settings_fingerprint")
                        srep_ok = not (sfp and srep_sfp and srep_sfp != sfp)
                except (OSError, json.JSONDecodeError):
                    srep_ok = False

        current_art_sha = checksum or (file_sha256(path) if (artifact and (path := _resolve_inside(project, artifact)) and path.is_file()) else "")
        slice_stored_ok = (
            mandatory_present
            and rev_ok
            and srep_ok
            and slice_path is not None
            and slice_path.is_file()
            and file_sha256(slice_path) == slice_sha
            and (not current_art_sha or slice_src_sha == current_art_sha)
        )
        if expected_settings_fingerprint and sfp != expected_settings_fingerprint:
            slice_config_matches = False
        recorded_slicer_ver = manifest.get("slicer_version") or srep_data.get("slicer_version")
        if expected_slicer_version and recorded_slicer_ver and recorded_slicer_ver != expected_slicer_version:
            slice_config_matches = False
        config = srep_data.get("configuration") or {}
        from studio.intent import load_persisted_brief
        saved = load_persisted_brief(project) or {}
        if config.get("algorithm") or saved.get("support_policy") == "strict_support_free":
            from studio.assessment import VERSION
            if config.get("algorithm") != VERSION or config.get("brief") != saved:
                slice_config_matches = False
        slice_ok = slice_stored_ok and slice_config_matches

    return {
        "published_readiness": manifest.get("published_readiness"),
        "latest_readiness": manifest.get("latest_readiness"),
        "published_revision": manifest.get("published_revision"),
        "latest_revision": manifest.get("latest_revision"),
        "design_fidelity_status": fid_status,
        "stale": overall_stale,
        "artifact_ok": artifact_ok,
        "report_ok": report_ok,
        "manufacturing_stale": mfg_stale,
        "fidelity_blocked": fidelity_blocked,
        "manufacturing_artifact": artifact,
        "slice_verified_stored": slice_stored_ok,
        "slice_config_matches": slice_config_matches,
        "slice_verified_live": slice_ok,
        "slice_artifact": slice_rel if slice_ok else None,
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


def open_decision(project: Path, *, mode: str = "auto") -> dict:
    status = live_status(project)
    state = status["published_readiness"]
    geom_path, geom_rel = select_manufacturing_artifact(project)
    slice_rel = status.get("slice_artifact") or ""
    slice_path = _resolve_inside(project, slice_rel) if (status.get("slice_verified_live") and slice_rel) else None

    if mode == "sliced":
        path, relative, kind = slice_path, slice_rel, "sliced"
    elif mode == "geometry":
        path, relative, kind = geom_path, geom_rel, "geometry"
    elif slice_path is not None and slice_path.is_file():
        path, relative, kind = slice_path, slice_rel, "sliced"
    else:
        path, relative, kind = geom_path, geom_rel, "geometry"

    allowed = state in OPENABLE and not status["stale"] and path is not None and path.is_file()
    if mode == "sliced" and not status.get("slice_verified_live"):
        allowed = False
    detail = meaning(state) if state else "No manufacturing file has been published."
    if status["fidelity_blocked"]:
        detail += " Design fidelity was unacceptable."
    elif status["stale"]:
        detail += " The published file does not match the current source, input, report, or checksum."
    elif mode == "sliced" and not status.get("slice_verified_live"):
        detail += " No current verified sliced project exists; slice the model first."
    return {
        "allowed": allowed,
        "path": path,
        "relative": relative,
        "artifact_kind": kind,
        "detail": detail,
        **status,
    }
