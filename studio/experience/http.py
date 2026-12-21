"""Local viewer endpoints for physical print feedback."""

from __future__ import annotations

import base64
from typing import Any
from urllib.parse import parse_qs, urlsplit

from studio.experience.project_index import load_candidates
from studio.experience.schema import ExperienceError, ExperienceStorageError
from studio.experience.service import (
    add_annotation,
    add_measurement,
    compare_attempts,
    diagnose_attempt,
    ingest_photo,
    open_store,
    record_correction,
    record_feedback,
)
from studio.experience.store import ExperienceStore


def _store() -> ExperienceStore:
    return open_store(profile="production")


def _project():
    from studio.serve import active_project

    try:
        return active_project()
    except FileNotFoundError:
        return None


def _send_bytes(handler: Any, data: bytes, content_type: str) -> None:
    handler.send_response(200)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(len(data)))
    handler.send_header("Cache-Control", "private, no-store")
    handler.end_headers()
    handler.wfile.write(data)


def handle_get(handler: Any) -> None:
    parsed = urlsplit(handler.path)
    query = parse_qs(parsed.query)
    store = _store()
    path = parsed.path
    try:
        if path == "/api/experience/history":
            project = _project()
            project_id = project.name if project else None
            handler._send_json({
                "history": store.history(project_id=project_id, limit=50),
                "summary": store.learning_summary(),
            })
            return
        if path == "/api/experience/revisions":
            project = _project()
            handler._send_json({"revisions": [] if project is None else load_candidates(project)})
            return
        if path == "/api/experience/attempt":
            attempt_id = (query.get("id") or [""])[0]
            bundle = store.bundle(attempt_id)
            if bundle is None:
                handler._send_json({"error": "That print is not in the local history."}, status=404)
                return
            photos = []
            for photo in bundle["photos"]:
                check = store.verify_photo(str(photo["photo_id"]))
                photos.append({
                    "photo_id": photo["photo_id"],
                    "width": photo["width"],
                    "height": photo["height"],
                    "viewpoint": photo["viewpoint"],
                    "intact": bool(check["intact"]),
                    "thumbnail": f"/api/experience/photo?id={photo['photo_id']}&variant=thumb" if check["intact"] else None,
                })
            handler._send_json({
                "attempt_id": attempt_id,
                "identity_level": bundle["print"].get("identity_level"),
                "design_revision_id": bundle["print"].get("design_revision_id"),
                "rating": (bundle.get("outcome") or {}).get("quick_rating"),
                "text": (bundle.get("outcome") or {}).get("original_text"),
                "material_family": bundle.get("material_family"),
                "material_variant": bundle.get("material_variant"),
                "defects": [
                    {"code": item["defect_code"], "severity": item["severity"], "source": item["source"], "wording": item.get("original_wording")}
                    for item in bundle["defects"]
                ],
                "photos": photos,
            })
            return
        if path == "/api/experience/photo":
            photo_id = (query.get("id") or [""])[0]
            variant = (query.get("variant") or ["thumb"])[0]
            row = store.one("SELECT * FROM photographic_evidence WHERE photo_id = ?", (photo_id,))
            if row is None:
                handler._send_json({"error": "Photograph not found."}, status=404)
                return
            check = store.verify_photo(photo_id)
            if not check["intact"]:
                handler._send_json({"intact": False, "error": "The saved photograph no longer matches its checksum."}, status=409)
                return
            column = {"thumb": "thumb_path", "display": "display_path", "original": "relative_path"}.get(variant)
            if column is None or not row.get(column):
                handler._send_json({"error": "That photograph size is not available."}, status=404)
                return
            data = store.safe_attachment(str(row[column])).read_bytes()
            _send_bytes(handler, data, "image/jpeg" if variant != "original" or str(row.get("format")) == "jpeg" else "application/octet-stream")
            return
        handler._send_json({"error": "Unknown experience request."}, status=404)
    except ExperienceStorageError as exc:
        handler._send_json({"error": str(exc)}, status=500)


def handle_post(handler: Any, body: dict[str, Any]) -> None:
    path = handler.path.split("?", 1)[0]
    store = _store()
    project = _project()
    try:
        if path == "/api/experience/feedback":
            revision = str(body.get("revision") or "").strip()
            if body.get("occurrence_id") and not revision and not body.get("sliced_artifact_sha256"):
                project = None
            identity = {
                "project_id": project.name if project else body.get("project_id"),
                "design_revision_id": revision or None,
                "explicit_revision": bool(revision),
                "sliced_artifact_sha256": body.get("sliced_artifact_sha256") or None,
                "geometry_sha256": body.get("geometry_sha256") or None,
                "submission_id": body.get("submission_id") or None,
                "occurrence_id": body.get("occurrence_id") or None,
                "source": body.get("source"),
            }
            result = record_feedback(
                store,
                candidates=[] if project is None else load_candidates(project),
                identity=identity,
                rating=body.get("rating") or None,
                text=str(body.get("text") or ""),
                categories=list(body.get("categories") or []),
                defects=list(body.get("defects") or []),
                material=body.get("material") if isinstance(body.get("material"), dict) else None,
                printer=body.get("printer") if isinstance(body.get("printer"), dict) else None,
                environment=body.get("environment") if isinstance(body.get("environment"), dict) else None,
                measurements=list(body.get("measurements") or []),
                overrides=list(body.get("overrides") or []),
                fit_class=body.get("fit_class") or None,
                intended_behavior=body.get("intended_behavior") or None,
            )
            handler._send_json(result)
            return
        if path == "/api/experience/photo":
            raw = str(body.get("data_base64") or "")
            if "," in raw:
                raw = raw.split(",", 1)[1]
            data = base64.b64decode(raw, validate=True) if raw else b""
            result = ingest_photo(
                store,
                str(body.get("attempt_id") or ""),
                data,
                filename=str(body.get("filename") or ""),
                description=body.get("description"),
                component_id=body.get("component_id"),
                viewpoint=body.get("viewpoint"),
                scale_reference=bool(body.get("scale_reference")),
            )
            handler._send_json(result)
            return
        if path == "/api/experience/annotation":
            handler._send_json(add_annotation(store, str(body.get("photo_id") or ""), dict(body.get("annotation") or {})))
            return
        if path == "/api/experience/measurement":
            handler._send_json(add_measurement(store, str(body.get("attempt_id") or ""), dict(body.get("measurement") or {})))
            return
        if path == "/api/experience/diagnose":
            handler._send_json(diagnose_attempt(
                store,
                str(body.get("attempt_id") or ""),
                geometry_warnings=list(body.get("geometry_warnings") or []),
            ))
            return
        if path == "/api/experience/correct":
            handler._send_json(record_correction(store, str(body.get("attempt_id") or ""), dict(body.get("action") or {})))
            return
        if path == "/api/experience/compare":
            handler._send_json(compare_attempts(
                store,
                str(body.get("earlier_attempt_id") or ""),
                str(body.get("later_attempt_id") or ""),
                controlled=bool(body.get("controlled")),
            ))
            return
        if path == "/api/experience/delete":
            handler._send_json(store.delete_print(str(body.get("physical_print_id") or "")))
            return
        if path == "/api/experience/export":
            handler._send_json(store.export_document(include_attachments=bool(body.get("include_attachments"))))
            return
        if path == "/api/experience/import":
            handler._send_json(store.import_document(dict(body.get("document") or {})))
            return
        handler._send_json({"error": "Unknown experience request."}, status=404)
    except ExperienceError as exc:
        handler._send_json({"error": str(exc)}, status=400)
    except ExperienceStorageError as exc:
        handler._send_json({"error": str(exc)}, status=500)
