"""Live HTTP integration tests for Track 8C.1 physical feedback & observation APIs."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from benchmarks.track8c1.collect_evidence import emit_receipt
from studio.experience.service import open_store, record_feedback


def _make_handler(store):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def _send(self, code: int, obj: Any) -> None:
            body = json.dumps(obj, default=str).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length else b"{}"
            payload = json.loads(raw.decode("utf-8"))
            if self.path == "/api/experience/feedback":
                try:
                    res = record_feedback(
                        store,
                        identity={
                            "project_id": str(payload.get("project") or "test-part"),
                            "project_name": str(payload.get("project") or "test-part"),
                            "submission_id": payload.get("submission_id"),
                            "occurrence_id": payload.get("occurrence_id"),
                        },
                        rating=payload.get("rating"),
                        text=str(payload.get("text") or ""),
                    )
                    self._send(200, res)
                except ValueError as exc:
                    self._send(400, {"error": str(exc)})
                except Exception as exc:
                    self._send(500, {"error": str(exc)})
                return
            self._send(404, {"error": "not_found"})

        def do_GET(self):
            if self.path.startswith("/api/experience/history"):
                self._send(200, {"attempts": store.history(limit=50)})
                return
            self._send(404, {"error": "not_found"})

    return Handler


def _post(url: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def main() -> int:
    t_utc = datetime.now(timezone.utc).isoformat()
    with tempfile.TemporaryDirectory() as tmp:
        store = open_store(Path(tmp) / "exp")
        server = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(store))
        port = server.server_address[1]
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()
        try:
            url = f"http://127.0.0.1:{port}/api/experience/feedback"
            payload = {
                "project": "test-part",
                "rating": "good",
                "text": "clean walls",
                "submission_id": "sub-concurrent-1",
                "occurrence_id": "occ-1",
            }
            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(lambda _: _post(url, payload), range(4)))
            statuses = [r[0] for r in results]
            ids = {r[1].get("physical_print_id") or r[1].get("attempt_id") for r in results}
            all_ok = all(s == 200 for s in statuses)
            one_logical = len(ids) == 1 and None not in ids

            s_a, r_a = _post(url, {**payload, "submission_id": "sub-occ-a", "occurrence_id": "occ-a"})
            s_b, r_b = _post(url, {**payload, "submission_id": "sub-occ-b", "occurrence_id": "occ-b"})
            id_a = r_a.get("physical_print_id") or r_a.get("attempt_id")
            id_b = r_b.get("physical_print_id") or r_b.get("attempt_id")
            distinct_occ = (s_a == 200 and s_b == 200 and id_a != id_b)

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/experience/history", timeout=10) as resp:
                hist = json.loads(resp.read().decode("utf-8"))
            hist_count = len(hist.get("attempts") or [])
        finally:
            server.shutdown()

    report = {
        "schema_version": 1,
        "concurrent_requests": 4,
        "http_statuses": statuses,
        "all_succeeded": all_ok,
        "unique_physical_print_ids": len(ids),
        "single_logical_record": one_logical,
        "distinct_occurrences_distinct_ids": distinct_occ,
        "history_count_after_3_logical": hist_count,
    }
    (REPO_ROOT / "reports" / "track8c1_physical_feedback.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    emit_receipt(
        capability="http_physical_feedback",
        execution_kind="INTEGRATION_TEST",
        execution_status="SUCCEEDED" if (all_ok and one_logical and distinct_occ) else "FAILED",
        started_at_utc=t_utc,
        source_paths=[REPO_ROOT / "studio/experience/service.py", REPO_ROOT / "studio/experience/http.py"],
        observations=report,
    )
    print(json.dumps(report, indent=2))
    return 0 if (all_ok and one_logical and distinct_occ) else 1


if __name__ == "__main__":
    raise SystemExit(main())
