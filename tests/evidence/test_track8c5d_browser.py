"""Browser walkthrough for occurrence-scoped feedback. Uses an isolated store."""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from studio.experience.store import ExperienceStore
from studio.observation.configuration import ObservationConfig
from studio.observation.worker import ObserverWorker


def _free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = int(sock.getsockname()[1])
    sock.close()
    return port


def _shot(seed: int) -> tuple[bytes, None]:
    buf = BytesIO()
    Image.new("RGB", (40, 40), (seed, 30, 60)).save(buf, format="PNG")
    return buf.getvalue(), None


def _seed(root: Path) -> tuple[str, str]:
    worker = ObserverWorker(
        root,
        ObservationConfig(resource_mode="OBSERVATION_ONLY", auto_inspect=False),
        hardware={"vram_mb": 16384, "gaming_deferral": False},
    )

    def send(t: float, state: str, pct: float) -> None:
        worker.process_event(
            {"kind": "telemetry", "state": state, "progress": pct, "task_name": "same-part", "gcode_filename": "same-part.gcode", "timestamp": t},
            now=t,
            capture_fn=lambda: _shot(int(t)),
        )

    send(1, "running", 10)
    first = worker._active_session["occurrence_id"]
    send(2, "finish", 100)
    send(3, "running", 1)
    second = worker._active_session["occurrence_id"]
    send(4, "finish", 100)
    return first, second


def test_browser_feedback_stays_on_selected_print(tmp_path: Path):
    playwright = pytest.importorskip("playwright.sync_api")
    obs = tmp_path / "obs"
    exp = tmp_path / "exp"
    first, second = _seed(obs)
    port = _free_port()
    env = os.environ.copy()
    env["AI3D_OBSERVATION_ROOT"] = str(obs)
    env["AI3D_EXPERIENCE_ROOT"] = str(exp)
    proc = subprocess.Popen(
        [sys.executable, "-m", "studio.serve", str(port)],
        cwd=str(Path(__file__).resolve().parents[2]),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.time() + 15
        while time.time() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                    break
            except OSError:
                time.sleep(0.1)
        else:
            raise AssertionError("viewer did not start")
        with playwright.sync_playwright() as runtime:
            browser = runtime.chromium.launch()
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{port}/", wait_until="domcontentloaded")
            page.wait_for_selector("#observeHistory option", state="attached")
            page.select_option("#observeHistory", first)
            page.wait_for_function(
                "id => document.getElementById('observeTimeline').textContent.includes(id)",
                arg=first,
            )
            page.fill("#expNotes", "first note")
            page.click("#expRatings button[data-rating='good']")
            page.click("text=Save feedback")
            page.wait_for_function("() => document.body.innerText.includes('Saved')")
            page.click("text=Save feedback")
            page.fill("#expNotes", "edited note")
            page.click("text=Save feedback")
            page.wait_for_function("() => document.getElementById('observeTimeline').textContent.includes('good')")
            page.click("#expRatings button[data-rating='poor']")
            page.click("text=Save feedback")
            page.wait_for_function("() => document.getElementById('observeTimeline').textContent.includes('poor')")
            page.reload(wait_until="domcontentloaded")
            page.wait_for_selector("#observeHistory option", state="attached")
            page.select_option("#observeHistory", second)
            page.wait_for_function(
                "id => document.getElementById('observeTimeline').textContent.includes(id) && document.getElementById('observeTimeline').textContent.includes('unknown')",
                arg=second,
            )
            assert page.input_value("#expNotes") == ""
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)
    store = ExperienceStore(exp, profile="evaluation")
    assert store.occurrence_print_count(first) == 1
    assert store.occurrence_print_count(second) == 0
    latest = store.find_occurrence_feedback(first)
    assert latest and latest.get("quick_rating") == "poor"
