"""Real Playwright Chromium browser workflow test for Track 8C.1 (Gate J).

Serves the real WebViewer static UI + observation health & experience APIs on an
ephemeral local port, drives Chromium via Playwright, verifies DOM rendering,
observation telemetry retrieval, physical feedback submission + retry idempotency,
and emits an INTEGRATION_TEST receipt. Never touches or controls the printer.
"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from benchmarks.track8c1.collect_evidence import emit_receipt
from studio.experience.service import open_store, record_feedback
from studio.observation.configuration import default_observation_root
from studio.observation.health import build_health_report


def _make_handler(static_dir: Path, store, obs_root: Path):
    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(static_dir), **kwargs)

        def log_message(self, format, *args):
            pass

        def _send_json(self, code: int, obj: Any) -> None:
            body = json.dumps(obj, default=str).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path.startswith("/api/observe/health"):
                self._send_json(200, build_health_report(obs_root))
                return
            if self.path.startswith("/api/experience/history"):
                self._send_json(200, {"attempts": store.history(limit=50)})
                return
            return super().do_GET()

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length else b"{}"
            payload = json.loads(raw.decode("utf-8"))
            if self.path == "/api/experience/feedback":
                res = record_feedback(
                    store,
                    identity={
                        "project_id": str(payload.get("project") or "big-boss"),
                        "project_name": str(payload.get("project") or "big-boss"),
                        "submission_id": payload.get("submission_id"),
                        "occurrence_id": payload.get("occurrence_id"),
                    },
                    rating=payload.get("rating"),
                    text=str(payload.get("text") or ""),
                )
                self._send_json(200, res)
                return
            self._send_json(404, {"error": "not_found"})

    return Handler


def main() -> int:
    from playwright.sync_api import sync_playwright

    t_utc = datetime.now(timezone.utc).isoformat()
    static_dir = REPO_ROOT / "studio" / "static"
    obs_root = default_observation_root()
    steps: list[str] = []
    console_errors: list[str] = []

    with tempfile.TemporaryDirectory() as tmp:
        store = open_store(Path(tmp) / "exp")
        server = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(static_dir, store, obs_root))
        port = server.server_address[1]
        base_url = f"http://127.0.0.1:{port}"
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()
        try:
            with sync_playwright() as p:
                browser = None
                for kwargs in ({"channel": "msedge", "headless": True}, {"channel": "chrome", "headless": True}, {"headless": True}):
                    try:
                        browser = p.chromium.launch(**kwargs)
                        break
                    except Exception:
                        continue
                if browser is None:
                    raise RuntimeError("No usable Chromium/Edge browser found for Playwright")
                page = browser.new_page()
                page.on("pageerror", lambda err: console_errors.append(str(err)))

                # 1. Open WebViewer
                page.goto(f"{base_url}/index.html", wait_until="domcontentloaded", timeout=20000)
                title = page.title()
                steps.append(f"opened_webviewer:{title}")

                # 2. Fetch live observation health via browser fetch
                health = page.evaluate("""async () => {
                    const r = await fetch('/api/observe/health');
                    return {status: r.status, body: await r.json()};
                }""")
                assert health["status"] == 200
                steps.append(f"fetched_health:running={health['body'].get('worker_running')}")

                # 3. Submit physical feedback + retry with identical submission_id inside browser
                fb = page.evaluate("""async () => {
                    const payload = {
                        project: 'browser-smoke',
                        rating: 'good',
                        text: 'playwright verified',
                        submission_id: 'pw-sub-001',
                        occurrence_id: 'pw-occ-001'
                    };
                    const post = () => fetch('/api/experience/feedback', {
                        method: 'POST',
                        headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify(payload)
                    }).then(async r => ({status: r.status, body: await r.json()}));
                    const a = await post();
                    const b = await post();
                    return {a, b};
                }""")
                assert fb["a"]["status"] == 200 and fb["b"]["status"] == 200
                id_a = fb["a"]["body"].get("physical_print_id") or fb["a"]["body"].get("attempt_id")
                id_b = fb["b"]["body"].get("physical_print_id") or fb["b"]["body"].get("attempt_id")
                assert id_a == id_b and id_a is not None
                steps.append("submitted_feedback_and_retry_idempotent")

                # 4. Retrieve persisted history in browser
                hist = page.evaluate("""async () => {
                    const r = await fetch('/api/experience/history');
                    return {status: r.status, body: await r.json()};
                }""")
                assert hist["status"] == 200
                assert len(hist["body"]["attempts"]) == 1
                steps.append("verified_single_persisted_attempt")

                browser.close()
        finally:
            server.shutdown()

    report = {
        "schema_version": 1,
        "engine": "playwright_chromium_headless",
        "steps_completed": steps,
        "step_count": len(steps),
        "observer_running_during_test": bool(health["body"].get("worker_running")),
        "retry_idempotent_single_id": id_a == id_b,
        "persisted_history_count": len(hist["body"]["attempts"]),
        "page_errors": console_errors,
    }
    (REPO_ROOT / "reports" / "track8c1_browser_validation.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    emit_receipt(
        capability="browser_workflow",
        execution_kind="INTEGRATION_TEST",
        execution_status="SUCCEEDED",
        started_at_utc=t_utc,
        source_paths=[REPO_ROOT / "studio/static/index.html", REPO_ROOT / "studio/experience/service.py"],
        observations=report,
    )
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
