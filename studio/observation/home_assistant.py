"""Read-only H2D job sensors from Home Assistant. Timelapse is ignored."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from studio.observation.lifecycle import reduce_state
from studio.printer_intelligence import load_credentials

# Suffixes that describe a print. IP, serial, Wi-Fi, and timelapse are omitted on purpose.
_SENSORS = (
    "print_status",
    "print_progress",
    "gcode_filename",
    "task_name",
    "print_elapsed_time",
    "remaining_time",
    "start_time",
    "current_layer",
    "total_layer_count",
    "print_weight",
    "print_length",
    "print_bed_type",
    "print_type",
    "speed_profile",
    "nozzle_size",
    "nozzle_type",
    "nozzle_temperature",
    "left_nozzle_size",
    "left_nozzle_type",
    "left_nozzle_temperature",
    "right_nozzle_size",
    "right_nozzle_type",
    "right_nozzle_temperature",
    "sd_card_status",
)
_BINARY = ("online", "print_error", "hms_errors")

_STATUS = {
    "idle": "IDLE",
    "finish": "COMPLETED",
    "finished": "COMPLETED",
    "done": "COMPLETED",
    "running": "PRINTING",
    "printing": "PRINTING",
    "pause": "PAUSED",
    "paused": "PAUSED",
    "prepare": "PREPARING",
    "preparing": "PREPARING",
    "init": "PREPARING",
    "slicing": "PREPARING",
    "failed": "FAILED",
    "error": "FAILED",
    "cancel": "CANCELLED",
    "cancelled": "CANCELLED",
    "offline": "DISCONNECTED",
}


def map_print_status(raw: str | None, *, online: str | None = None, error: str | None = None) -> str:
    if str(online or "").lower() in {"off", "unavailable"}:
        return "DISCONNECTED"
    if str(error or "").lower() == "on":
        return "FAILED"
    return _STATUS.get(str(raw or "").strip().lower(), "UNKNOWN")


def _home() -> dict[str, Any]:
    home = load_credentials().get("home_assistant")
    return home if isinstance(home, dict) else {}


def _get_json(url: str, token: str) -> Any:
    request = urllib.request.Request(url, headers={"Authorization": "Bearer " + token})
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read().decode("utf-8"))


def read_job(*, now: float = 0.0) -> dict[str, Any]:
    """Read the configured H2D sensors. Other Home Assistant entities are discarded."""
    home = _home()
    base = str(home.get("base_url") or home.get("url") or "").rstrip("/")
    token = str(home.get("token") or "")
    prefix = str(home.get("entity_prefix") or "")
    if not base or not token or not prefix:
        return {"status": "BLOCKED_DEPENDENCY", "reason": "job_sensors_not_configured", "confirmed_physical_success": False}
    try:
        payload = _get_json(base + "/api/states", token)
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        return {"status": "BLOCKED_DEPENDENCY", "reason": exc.__class__.__name__, "confirmed_physical_success": False}
    values: dict[str, str] = {}
    if isinstance(payload, list):
        for item in payload:
            if not isinstance(item, dict):
                continue
            entity = str(item.get("entity_id") or "")
            name = entity.split(".", 1)[-1]
            if name.startswith(prefix + "_"):
                values[name[len(prefix) + 1:]] = str(item.get("state") or "")
    wanted = {name: values.get(name) for name in (*_SENSORS, *_BINARY)}
    state = map_print_status(wanted.get("print_status"), online=wanted.get("online"), error=wanted.get("print_error"))
    progress = _number(wanted.get("print_progress"))
    event = reduce_state("UNKNOWN", {"state": state, "progress": progress}, now=now)
    if state == "COMPLETED":
        event = reduce_state("FINISHING", {"state": "COMPLETED", "progress": progress}, now=now)
        event["printer_reported_complete"] = True
        event["confirmed_physical_success"] = False
    return {
        "status": "LIVE_TELEMETRY_VERIFIED",
        "state": event["state"],
        "reason": event["reason"],
        "print_status": wanted.get("print_status"),
        "progress": progress,
        "gcode_filename": _blank(wanted.get("gcode_filename")),
        "task_name": _blank(wanted.get("task_name")),
        "elapsed": _blank(wanted.get("print_elapsed_time")),
        "remaining": _blank(wanted.get("remaining_time")),
        "current_layer": _validated_layer(wanted.get("current_layer")),
        "total_layers": _validated_layer(wanted.get("total_layer_count")),
        "layers": _validated_layer(wanted.get("current_layer")),
        "bed_type": _blank(wanted.get("print_bed_type")),
        "print_type": _blank(wanted.get("print_type")),
        "nozzle_size": _blank(wanted.get("nozzle_size")),
        "left_nozzle_size": _blank(wanted.get("left_nozzle_size")),
        "right_nozzle_size": _blank(wanted.get("right_nozzle_size")),
        "sd_card_status": _blank(wanted.get("sd_card_status")),
        "timelapse": "unavailable_no_sd_card",
        "hms_errors": wanted.get("hms_errors"),
        "job_state_available": wanted.get("print_status") not in (None, "", "unknown", "unavailable"),
        "printer_reported_complete": event.get("printer_reported_complete", False),
        "confirmed_physical_success": False,
    }


def _validated_layer(value: str | int | float | None) -> int | None:
    if value is None or str(value).strip().lower() in {"", "unknown", "unavailable", "none"}:
        return None
    try:
        layer = int(float(value))
    except (TypeError, ValueError):
        return None
    if layer < 0:
        return None
    return layer


def _blank(value: str | None) -> str | None:
    if value is None or value.lower() in {"", "unknown", "unavailable", "none"}:
        return None
    return value


def _number(value: str | None) -> float | None:
    try:
        return float(value) if value not in (None, "", "unknown", "unavailable") else None
    except ValueError:
        return None
