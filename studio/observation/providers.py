"""Read-only observation providers. This module cannot start or change a print."""

from __future__ import annotations

PRINT_COMMANDS_ISSUED = 0
EXTERNAL_IMAGE_TRANSFERS = 0


class ReplayProvider:
    def __init__(self, events: list[dict]):
        self.events = list(events)

    def read(self) -> dict:
        return {"provider": "replay", "events": self.events, "live": False}


def home_assistant_capabilities() -> dict:
    """Report whether Home Assistant credentials exist. Never include the token."""
    from studio.printer_intelligence import load_credentials

    creds = load_credentials()
    home = creds.get("home_assistant") if isinstance(creds.get("home_assistant"), dict) else {}
    url = str(home.get("base_url") or home.get("url") or "")
    token = str(home.get("token") or "")
    return {
        "provider": "home_assistant",
        "configured": bool(url and token),
        "base_url_present": bool(url),
        "token_present": bool(token),
        "printer_entity_present": bool(home.get("entity_id") or home.get("entity_prefix")),
        "camera_entity_present": bool(home.get("camera_entity_id")),
        "job_sensors_configured": bool(home.get("entity_prefix")),
        "credentials_disclosed": False,
        "print_commands_issued": PRINT_COMMANDS_ISSUED,
    }


def live_status() -> dict:
    """One read-only telemetry probe. Failure stays a dependency, not a fabricated print."""
    capabilities = home_assistant_capabilities()
    if not capabilities["configured"]:
        return {**capabilities, "status": "BLOCKED_DEPENDENCY", "state": "DISCONNECTED", "live": False}
    from studio.printer_intelligence import fetch_printer_telemetry

    try:
        payload = fetch_printer_telemetry()
    except Exception as exc:
        return {**capabilities, "status": "BLOCKED_DEPENDENCY", "state": "DISCONNECTED", "error": exc.__class__.__name__, "live": False}
    from studio.observation.home_assistant import read_job

    job = read_job()
    return {
        **capabilities,
        "status": "LIVE_TELEMETRY_VERIFIED" if payload else job.get("status", "BLOCKED_DEPENDENCY"),
        "connection_status": (payload or {}).get("connection_status"),
        "printer_model": (payload or {}).get("printer_model"),
        "telemetry_stale": (payload or {}).get("stale"),
        "job_state_available": bool(job.get("job_state_available")),
        "state": job.get("state") or "UNKNOWN",
        "print_status": job.get("print_status"),
        "progress": job.get("progress"),
        "gcode_filename": job.get("gcode_filename"),
        "task_name": job.get("task_name"),
        "elapsed": job.get("elapsed"),
        "remaining": job.get("remaining"),
        "layers": job.get("layers"),
        "current_layer": job.get("current_layer"),
        "total_layers": job.get("total_layers"),
        "bed_type": job.get("bed_type"),
        "sd_card_status": job.get("sd_card_status"),
        "timelapse": "unavailable_no_sd_card",
        "live": bool(payload) or job.get("status") == "LIVE_TELEMETRY_VERIFIED",
        "printer_reported_complete": bool(job.get("printer_reported_complete")),
        "confirmed_physical_success": False,
        "error": None if payload or job.get("status") == "LIVE_TELEMETRY_VERIFIED" else job.get("reason"),
    }
