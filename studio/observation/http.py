"""Local-only WebViewer endpoints for read-only H2D observation.

Strict path restrictions, localhost origin enforcement (handled by serve.py),
and zero printer-control actions.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from studio.observation.configuration import default_observation_root, load_config, save_config
from studio.observation.health import build_health_report
from studio.observation.providers import home_assistant_capabilities, live_status
from studio.observation.repository import ObservationRepository
from studio.observation.supervisor import set_login_startup, start_observer, stop_observer


def _send_bytes(handler: Any, data: bytes, content_type: str) -> None:
    handler.send_response(200)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(len(data)))
    handler.send_header("Cache-Control", "private, no-store")
    handler.end_headers()
    handler.wfile.write(data)


def _safe_under(root: Path, relative_path: str) -> Path | None:
    if not relative_path or ".." in relative_path.replace("\\", "/").split("/"):
        return None
    root_resolved = root.resolve()
    target = (root_resolved / relative_path).resolve()
    try:
        target.relative_to(root_resolved)
    except ValueError:
        return None
    return target


def _physical_result(occurrence_id: str) -> dict[str, Any] | str:
    try:
        from studio.experience.service import open_store
        row = open_store().find_occurrence_feedback(occurrence_id)
    except Exception:
        row = None
    if not row or not row.get("quick_rating"):
        return "unknown"
    return {"rating": row.get("quick_rating"), "verified_measurement": False, "source": "human_report"}


def _committed_assessment(root: Path, occurrence_id: str, inspections: list[dict[str, Any]]) -> str | None:
    from studio.observation.inspection_queue import DurableInspectionQueue
    queue = DurableInspectionQueue(root / "inspection_queue.sqlite3")
    committed = [row for row in queue.list_results() if row.get("occurrence_id") == occurrence_id]
    if not committed:
        return None
    frames = {row.get("frame_id"): row for row in ObservationRepository(root).list_frames(occurrence_id, limit=10000)}
    def sort_key(row: dict[str, Any]) -> tuple[float, str]:
        frame = frames.get(row.get("frame_id")) or {}
        return (float(frame.get("epoch") or 0), str(row.get("frame_id") or ""))
    committed.sort(key=sort_key)
    return committed[-1].get("assessment")


def build_review(root: Path, occurrence_id: str, *, redacted: bool = False) -> dict[str, Any]:
    repo = ObservationRepository(root)
    session = repo.get_session(occurrence_id)
    if session is None:
        return {"error": "occurrence_not_found", "occurrence_id": occurrence_id}
    frames = repo.list_frames(occurrence_id, limit=200)
    frames.sort(key=lambda row: float(row.get("epoch") or 0))
    inspections = repo.list_inspections(occurrence_id, limit=50)
    alerts = [row for row in repo.list_alerts(limit=100) if row.get("occurrence_id") == occurrence_id]
    payload = {
        "occurrence_id": occurrence_id,
        "monitoring": session.get("state"),
        "connectivity": (session.get("lifecycle_snapshot") or {}).get("connectivity"),
        "last_progress": session.get("last_progress"),
        "current_layer": session.get("last_layer"),
        "total_layers": session.get("total_layers"),
        "printer_reported_outcome": session.get("state"),
        "printer_reported_complete": bool(session.get("printer_reported_complete")),
        "visual_assessment": _committed_assessment(root, occurrence_id, inspections),
        "physical_result": _physical_result(occurrence_id),
        "confirmed_physical_success": False,
        "resource_mode": (session.get("lifecycle_snapshot") or {}).get("resource_mode"),
        "frames": [
            {
                "frame_id": row.get("frame_id"),
                "reason": row.get("capture_reason"),
                "epoch": row.get("epoch"),
                "layer": row.get("layer"),
                "progress": row.get("progress"),
                "duplicate": bool(row.get("duplicate")),
                "relative_path": None if redacted else row.get("relative_path"),
            }
            for row in frames
        ],
        "inspections": [
            {"assessment": row.get("assessment"), "model": row.get("model"), "advisory": True}
            for row in inspections
        ],
        "alerts": [
            {"alert_id": row.get("alert_id"), "acknowledged": bool(row.get("acknowledged")), "summary": row.get("summary")}
            for row in alerts
        ],
        "gaps": [row for row in (session.get("capture_obligations") or []) if row.get("status") in {"deferred", "missed"}],
        "physical_evidence": False,
        "evidence_class": "REPLAY",
        "frame_count": len(frames),
    }
    if redacted:
        return {
            "occurrence_id": occurrence_id,
            "monitoring": payload["monitoring"],
            "current_layer": payload["current_layer"],
            "total_layers": payload["total_layers"],
            "printer_reported_complete": payload["printer_reported_complete"],
            "visual_assessment": payload["visual_assessment"],
            "physical_result": payload["physical_result"] if payload["physical_result"] == "unknown" else {"rating": payload["physical_result"].get("rating"), "verified_measurement": False},
            "frame_count": len(frames),
            "capture_reasons": [row.get("capture_reason") for row in frames if row.get("capture_reason")],
            "gaps": [{"status": row.get("status"), "reason": row.get("reason")} for row in payload["gaps"]],
            "alert_count": len(alerts),
            "evidence_class": "REPLAY",
            "confirmed_physical_success": False,
        }
    return payload


def handle_get(handler: Any) -> None:
    parsed = urlsplit(handler.path)
    query = parse_qs(parsed.query)
    path = parsed.path
    root = default_observation_root()
    repo = ObservationRepository(root)

    if path == "/api/observe/status":
        data = live_status()
        data["observer"] = build_health_report(root)
        data["alerts"] = repo.list_alerts(limit=10)
        handler._send_json(data)
        return
    if path == "/api/observe/capabilities":
        handler._send_json(home_assistant_capabilities())
        return
    if path == "/api/observe/health":
        handler._send_json(build_health_report(root))
        return
    if path == "/api/observe/config":
        handler._send_json(load_config(root).to_dict())
        return
    if path == "/api/observe/sessions":
        handler._send_json({"sessions": repo.list_sessions(limit=50)})
        return
    if path == "/api/observe/alerts":
        handler._send_json({"alerts": repo.list_alerts(limit=50)})
        return
    if path == "/api/observe/review":
        occ = (query.get("occurrence_id") or [""])[0]
        if not occ:
            handler._send_json({"error": "occurrence_id required"}, status=400)
            return
        handler._send_json(build_review(root, occ))
        return
    if path == "/api/observe/history":
        occ = (query.get("occurrence_id") or [""])[0]
        if not occ:
            handler._send_json({"sessions": repo.list_sessions(limit=50), "alerts": repo.list_alerts(limit=50)})
            return
        handler._send_json({
            "session": repo.get_session(occ),
            "frames": repo.list_frames(occ, limit=100),
            "inspections": repo.list_inspections(occ, limit=50),
        })
        return
    if path == "/api/observe/frame":
        rel = (query.get("path") or ["latest.jpg"])[0]
        target = _safe_under(root, rel)
        if target is None or not target.is_file() or target.suffix.lower() not in {".jpg", ".jpeg", ".png"}:
            handler._send_json({"error": "Frame not found or path not permitted."}, status=404)
            return
        ctype = "image/png" if target.suffix.lower() == ".png" else "image/jpeg"
        _send_bytes(handler, target.read_bytes(), ctype)
        return
    handler._send_json({"error": "Unknown observe endpoint."}, status=404)


def handle_post(handler: Any, body: dict[str, Any]) -> None:
    path = handler.path.split("?", 1)[0]
    root = default_observation_root()
    repo = ObservationRepository(root)

    if path == "/api/observe/start":
        handler._send_json(start_observer(root))
        return
    if path == "/api/observe/stop":
        handler._send_json(stop_observer(root))
        return
    if path == "/api/observe/snapshot":
        from studio.observation.camera import capture_h2d_snapshot
        handler._send_json(capture_h2d_snapshot())
        return
    if path == "/api/observe/inspect":
        from studio.inspection.service import inspect_image
        from studio.observation.evidence import store_inspection
        cfg = load_config(root)
        occ = body.get("occurrence_id") or None
        frame_id = body.get("frame_id")
        image_bytes = None
        if occ and frame_id:
            match = next((row for row in repo.list_frames(str(occ), limit=500) if row.get("frame_id") == frame_id and not row.get("duplicate")), None)
            if match is None:
                handler._send_json({"error": "Frame is not part of this occurrence."}, status=404)
                return
            digest = str(body.get("sha256") or match.get("sha256") or "")
            if digest and match.get("sha256") and digest != match.get("sha256"):
                handler._send_json({"error": "Frame digest does not match the stored occurrence."}, status=409)
                return
            target = _safe_under(root, str(match.get("relative_path") or ""))
            if target is None or not target.is_file():
                handler._send_json({"error": "Stored frame is missing."}, status=404)
                return
            image_bytes = target.read_bytes()
        else:
            latest = root / "latest.jpg"
            if not latest.is_file():
                handler._send_json({"error": "No captured frame available."}, status=404)
                return
            image_bytes = latest.read_bytes()
            occ = None
        if cfg.resource_mode in {"GAMING", "OBSERVATION_ONLY"}:
            handler._send_json({"status": "deferred_policy", "model_calls": 0, "assessment": "INSUFFICIENT_EVIDENCE", "advisory": True})
            return
        result = inspect_image(
            image_bytes,
            occurrence_id=occ,
            resource_mode=str(body.get("resource_mode") or cfg.resource_mode),
            endpoint=cfg.ollama_endpoint,
            model=str(body.get("model") or cfg.ollama_model),
            timeout_s=cfg.ollama_timeout_s,
            retries=cfg.ollama_retries,
        )
        if occ:
            store_inspection(root, str(occ), result)
        handler._send_json(result)
        return
    if path == "/api/observe/config":
        cfg = load_config(root)
        for key in ("normal_interval_s", "first_layer_interval_s", "max_storage_mb", "retention_days", "resource_mode", "auto_inspect"):
            if key in body:
                setattr(cfg, key, body[key])
        save_config(cfg, root)
        if "start_at_login" in body:
            set_login_startup(bool(body["start_at_login"]), root)
        handler._send_json(load_config(root).to_dict())
        return
    if path == "/api/observe/alert/ack":
        alert_id = str(body.get("alert_id") or "")
        handler._send_json(repo.acknowledge_alert(alert_id, false_positive=bool(body.get("false_positive"))))
        return
    handler._send_json({"error": "Unknown observe action."}, status=404)
