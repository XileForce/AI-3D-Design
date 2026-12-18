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
        latest = root / "latest.jpg"
        if not latest.is_file():
            handler._send_json({"error": "No captured frame available."}, status=404)
            return
        cfg = load_config(root)
        occ = body.get("occurrence_id") or None
        result = inspect_image(
            latest.read_bytes(),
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
