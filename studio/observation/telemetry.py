"""Event-driven Home Assistant telemetry client with polling fallback.

Strictly read-only: only `auth`, `get_states`, and `subscribe_events`
(state_changed) are ever sent. No service-call messages exist in this module.
"""

from __future__ import annotations

import asyncio
import json
import random
import time
import urllib.parse
from typing import Any, Callable

from studio.observation.home_assistant import _BINARY, _SENSORS, _blank, _number, map_print_status, read_job
from studio.printer_intelligence import load_credentials


def _ws_url(base_url: str) -> str:
    parsed = urllib.parse.urlparse(base_url.rstrip("/"))
    scheme = "wss" if parsed.scheme == "https" else "ws"
    return urllib.parse.urlunparse((scheme, parsed.netloc, (parsed.path or "") + "/api/websocket", "", "", ""))


def extract_job_from_states(
    states: dict[str, str],
    *,
    now: float | None = None,
    source: str = "ha_ws",
    sequence: int | None = None,
    connection_id: str | None = None,
) -> dict[str, Any]:
    ts = time.time() if now is None else now
    wanted = {name: states.get(name) for name in (*_SENSORS, *_BINARY)}
    return normalize_job_reading(wanted, now=ts, source=source, sequence=sequence, connection_id=connection_id)


def normalize_job_reading(
    wanted: dict[str, Any],
    *,
    now: float,
    source: str,
    sequence: int | None = None,
    connection_id: str | None = None,
) -> dict[str, Any]:
    from studio.observation.home_assistant import _validated_layer

    state = map_print_status(wanted.get("print_status"), online=wanted.get("online"), error=wanted.get("print_error"))
    current_layer = _validated_layer(wanted.get("current_layer"))
    total_layers = _validated_layer(wanted.get("total_layer_count") or wanted.get("total_layers") or wanted.get("layers"))
    progress = _number(wanted.get("print_progress") if "print_progress" in wanted else wanted.get("progress"))
    return {
        "kind": "telemetry",
        "source": source,
        "connection_id": connection_id,
        "sequence": sequence,
        "timestamp": now,
        "state": state,
        "print_status": wanted.get("print_status"),
        "progress": progress,
        "gcode_filename": _blank(wanted.get("gcode_filename")),
        "task_name": _blank(wanted.get("task_name")),
        "start_time": _blank(wanted.get("start_time")),
        "print_id": _blank(wanted.get("print_id") or wanted.get("start_time")),
        "elapsed": _blank(wanted.get("print_elapsed_time") or wanted.get("elapsed")),
        "remaining": _blank(wanted.get("remaining_time") or wanted.get("remaining")),
        "current_layer": current_layer,
        "total_layers": total_layers,
        "layer": current_layer,
        "bed_type": _blank(wanted.get("print_bed_type") or wanted.get("bed_type")),
        "print_type": _blank(wanted.get("print_type")),
        "nozzle_size": _blank(wanted.get("nozzle_size")),
        "left_nozzle_size": _blank(wanted.get("left_nozzle_size")),
        "right_nozzle_size": _blank(wanted.get("right_nozzle_size")),
        "sd_card_status": _blank(wanted.get("sd_card_status")),
        "hms_errors": wanted.get("hms_errors"),
        "online": wanted.get("online"),
        "timelapse": "unavailable_no_sd_card",
        "printer_commands_issued": 0,
    }


def backoff_delay(attempt: int, *, base: float = 2.0, cap: float = 60.0) -> float:
    exp = min(cap, base * (2 ** max(0, int(attempt))))
    return exp * (0.5 + random.random() * 0.5)


class HomeAssistantTelemetryStream:
    """Subscribes to HA `state_changed` via WebSocket, filtered to one H2D prefix."""

    def __init__(self, *, on_event: Callable[[dict[str, Any]], None], stop_check: Callable[[], bool]):
        self.on_event = on_event
        self.stop_check = stop_check
        self._entity_values: dict[str, str] = {}
        self._last_signature: tuple[Any, ...] | None = None
        self.mode = "polling"
        self.last_error: str | None = None

    def _emit_if_new(self, event: dict[str, Any]) -> None:
        sig = (
            event.get("state"),
            event.get("print_status"),
            event.get("progress"),
            event.get("task_name"),
            event.get("layer"),
            event.get("online"),
            event.get("hms_errors"),
            event.get("start_time"),
            event.get("print_id"),
        )
        if sig == self._last_signature and event.get("source") == "ha_ws_event":
            return
        self._last_signature = sig
        self.on_event(event)

    async def _run_ws(self, base: str, token: str, prefix: str) -> None:
        import websockets

        url = _ws_url(base)
        async with websockets.connect(url, open_timeout=15, ping_interval=30) as ws:
            hello = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
            if hello.get("type") != "auth_required":
                raise RuntimeError("unexpected_ha_ws_greeting")
            await ws.send(json.dumps({"type": "auth", "access_token": token}))
            auth = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
            if auth.get("type") != "auth_ok":
                raise RuntimeError("ha_ws_auth_failed")
            self.mode = "websocket"
            self.last_error = None

            # Initial reconciliation (read-only)
            await ws.send(json.dumps({"id": 1, "type": "get_states"}))
            states_msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=20))
            if states_msg.get("success") and isinstance(states_msg.get("result"), list):
                for item in states_msg["result"]:
                    entity = str(item.get("entity_id") or "")
                    name = entity.split(".", 1)[-1]
                    if name.startswith(prefix + "_"):
                        self._entity_values[name[len(prefix) + 1 :]] = str(item.get("state") or "")
                self._emit_if_new(extract_job_from_states(self._entity_values, source="ha_ws_initial"))

            # Subscribe to state_changed (read-only)
            await ws.send(json.dumps({"id": 2, "type": "subscribe_events", "event_type": "state_changed"}))
            await asyncio.wait_for(ws.recv(), timeout=15)

            while not self.stop_check():
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=15)
                except asyncio.TimeoutError:
                    continue
                msg = json.loads(raw)
                if msg.get("type") != "event":
                    continue
                ev = msg.get("event") or {}
                data = ev.get("data") or {}
                entity = str(data.get("entity_id") or "")
                name = entity.split(".", 1)[-1]
                if not name.startswith(prefix + "_"):
                    continue
                new_state = data.get("new_state") or {}
                suffix = name[len(prefix) + 1 :]
                if suffix not in (*_SENSORS, *_BINARY):
                    continue
                self._entity_values[suffix] = str(new_state.get("state") or "")
                self._emit_if_new(extract_job_from_states(self._entity_values, source="ha_ws_event"))

    def poll_once(self) -> dict[str, Any]:
        job = read_job()
        if job.get("status") != "LIVE_TELEMETRY_VERIFIED":
            self.last_error = str(job.get("reason") or "telemetry_unavailable")
            return {"kind": "disconnect", "timestamp": time.time(), "reason": self.last_error, "source": "ha_poll"}
        event = {
            "kind": "telemetry",
            "source": "ha_poll",
            "timestamp": time.time(),
            "state": job.get("state"),
            "print_status": job.get("print_status"),
            "progress": job.get("progress"),
            "gcode_filename": job.get("gcode_filename"),
            "task_name": job.get("task_name"),
            "elapsed": job.get("elapsed"),
            "remaining": job.get("remaining"),
            "current_layer": job.get("current_layer"),
            "total_layers": job.get("total_layers"),
            "layer": job.get("current_layer"),
            "bed_type": job.get("bed_type"),
            "sd_card_status": job.get("sd_card_status"),
            "hms_errors": job.get("hms_errors"),
            "timelapse": "unavailable_no_sd_card",
            "printer_commands_issued": 0,
        }
        self._emit_if_new(event)
        return event

    def run_ws_loop(self) -> None:
        home = load_credentials().get("home_assistant")
        home = home if isinstance(home, dict) else {}
        base = str(home.get("base_url") or home.get("url") or "").rstrip("/")
        token = str(home.get("token") or "")
        prefix = str(home.get("entity_prefix") or "")
        if not base or not token or not prefix:
            self.mode = "unconfigured"
            self.last_error = "home_assistant_not_configured"
            return
        attempt = 0
        while not self.stop_check():
            try:
                asyncio.run(self._run_ws(base, token, prefix))
                attempt = 0
            except Exception as exc:
                self.mode = "polling_fallback"
                self.last_error = exc.__class__.__name__
                self.on_event({"kind": "disconnect", "timestamp": time.time(), "reason": self.last_error, "source": "ha_ws"})
                delay = backoff_delay(attempt)
                attempt += 1
                end = time.time() + delay
                while time.time() < end and not self.stop_check():
                    time.sleep(0.5)
