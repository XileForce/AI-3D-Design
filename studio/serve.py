"""Browser design-review workspace and STL viewer. Runs on 127.0.0.1 only and never starts a print."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from studio.paths import projects_dir, resolve_project, static_dir, workspace_root

SERVER_API_VERSION = 2
SERVER_SERVICE_ID = "ai-3d-design-studio"
CAPABILITIES = [
    "health",
    "projects",
    "state",
    "generate",
    "cancel",
    "slice",
    "open_bambu",
    "candidates",
    "length_axis",
    "shutdown",
]

_JOB_LOCK = threading.Lock()
_CANCEL_EVENT = threading.Event()
_CURRENT_JOB: dict[str, Any] = {
    "state": "idle",
    "stage": "",
    "detail": "",
    "project": None,
    "prompt_id": None,
    "error": None,
}
_ACTIVE_SERVER: ThreadingHTTPServer | None = None


def server_fingerprint() -> str:
    """Hash of the server and frontend entrypoints so outdated background servers are detected."""
    digest = hashlib.sha256()
    for path in (Path(__file__), static_dir() / "viewer.js", static_dir() / "index.html"):
        if path.is_file():
            digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


def _set_job(
    state: str,
    stage: str = "",
    detail: str = "",
    project: str | None = None,
    prompt_id: str | None = None,
    error: str | None = None,
) -> None:
    with _JOB_LOCK:
        _CURRENT_JOB.update(
            {
                "state": state,
                "stage": stage,
                "detail": detail,
                "project": project,
                "prompt_id": prompt_id if prompt_id is not None else _CURRENT_JOB.get("prompt_id"),
                "error": error,
            }
        )


def _plain_status(manifest: dict[str, Any]) -> tuple[str, str]:
    readiness = manifest.get("published_readiness") or manifest.get("latest_readiness") or "DRAFT"
    fid = manifest.get("design_fidelity_status") or manifest.get("latest_design_fidelity_status")
    if fid == "REVIEW_REQUIRED":
        return "Some details changed during repair — review recommended", "warn"
    if fid == "UNACCEPTABLE_RECONSTRUCTION" or readiness == "VALIDATION_FAILED":
        return "Needs repair or attention before printing", "fail"
    if readiness == "SLICE_VERIFIED":
        return "Sliced & verified for Bambu H2D", "ok"
    if readiness == "GEOMETRY_VALIDATED":
        return "Ready for slicing", "ok"
    if readiness == "VALIDATED_WITH_WARNINGS":
        return "Ready for slicing (supports or warnings may apply)", "warn"
    return "Draft — not yet validated for printing", "muted"


def _pointer() -> Path:
    return workspace_root() / ".cache" / "active_project.txt"


def active_project() -> Path:
    pointer = _pointer()
    if not pointer.is_file():
        raise FileNotFoundError("No design has been built yet.")
    raw = pointer.read_text(encoding="utf-8").strip()
    if not raw:
        raise FileNotFoundError("No active project selected.")
    p = Path(raw)
    if not p.is_dir():
        raise FileNotFoundError(f"Active project folder no longer exists: {p}")
    return p


def write_viewer_files(project: Path, manifest: dict, stamp: str) -> None:
    preview = project / "previews"
    preview.mkdir(parents=True, exist_ok=True)
    (preview / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (preview / "stamp.txt").write_text(stamp, encoding="utf-8")


def _port_open(port: int) -> bool:
    import socket

    with socket.socket() as sock:
        sock.settimeout(0.3)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _list_projects() -> list[dict[str, Any]]:
    root = projects_dir()
    if not root.is_dir():
        return []
    found: list[dict[str, Any]] = []
    for pjson in sorted(root.rglob("project.json")):
        pdir = pjson.parent
        if "archive" in pdir.parts or ".cache" in pdir.parts:
            continue
        try:
            data = json.loads(pjson.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        label, tone = _plain_status(data)
        found.append(
            {
                "name": pdir.relative_to(root).as_posix(),
                "display_name": data.get("name") or pdir.name,
                "project_type": data.get("project_type") or "cad",
                "readiness": data.get("published_readiness") or data.get("latest_readiness") or "DRAFT",
                "plain_status": label,
                "tone": tone,
            }
        )
    return found


def _project_state(project: Path) -> dict[str, Any]:
    pjson = project / "project.json"
    manifest = json.loads(pjson.read_text(encoding="utf-8")) if pjson.is_file() else {}
    label, tone = _plain_status(manifest)
    slice_path = project / "reports" / "slice_report.json"
    slice_report = json.loads(slice_path.read_text(encoding="utf-8")) if slice_path.is_file() else None
    candidates: list[dict[str, Any]] = []
    croot = project / "candidates"
    if croot.is_dir():
        for cj in sorted(croot.glob("*/candidate.json")):
            try:
                candidates.append(json.loads(cj.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError):
                pass
    return {
        "active": True,
        "name": project.name,
        "path": project.relative_to(projects_dir()).as_posix() if _is_inside(project, projects_dir()) else project.name,
        "plain_status": label,
        "tone": tone,
        "manifest": manifest,
        "slice": slice_report,
        "candidates": candidates,
        "has_contact_sheet": (project / "previews" / "contact_sheet.png").is_file(),
        "has_reference": (project / "references" / "latest_reference.png").is_file(),
    }


def _slugify_project(name: str) -> str:
    slug = "".join(ch if ch.isalnum() or ch in ("-", "_") else "-" for ch in name.strip().lower())
    while "--" in slug:
        slug = slug.replace("--", "-")
    return slug.strip("-_") or "custom-design"


class _ViewerHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def _send_json(self, payload: Any, status: int = 200) -> None:
        data = json.dumps(payload, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or "0")
        if length <= 0 or length > 2_000_000:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/api/health":
            with _JOB_LOCK:
                job_state = _CURRENT_JOB["state"]
            self._send_json(
                {
                    "ok": True,
                    "service": SERVER_SERVICE_ID,
                    "api_version": SERVER_API_VERSION,
                    "fingerprint": server_fingerprint(),
                    "pid": os.getpid(),
                    "workspace": str(workspace_root().resolve()),
                    "capabilities": CAPABILITIES,
                    "job_state": job_state,
                }
            )
            return
        if path == "/api/projects":
            self._send_json({"projects": _list_projects()})
            return
        if path == "/api/job-status":
            with _JOB_LOCK:
                self._send_json(dict(_CURRENT_JOB))
            return

        static = static_dir()
        if path in ("/", "/index.html"):
            target = static / "index.html"
            self._serve_file(target, static)
            return
        if path.startswith("/static/"):
            target = (static / path[len("/static/") :]).resolve()
            self._serve_file(target, static)
            return

        try:
            project = active_project()
        except FileNotFoundError:
            if path == "/api/state":
                self._send_json(
                    {
                        "active": False,
                        "name": None,
                        "path": None,
                        "plain_status": "No project selected — choose a project or create a new design",
                        "tone": "muted",
                        "manifest": {},
                        "slice": None,
                        "candidates": [],
                        "has_contact_sheet": False,
                        "has_reference": False,
                    }
                )
                return
            self.send_error(404, "No active design")
            return

        if path == "/api/state":
            self._send_json(_project_state(project))
            return

        preview = project / "previews"
        refs = project / "references"
        stl_root = project / "exports" / "stl"
        if path == "/manifest.json":
            target = preview / "manifest.json"
        elif path == "/stamp.txt":
            target = preview / "stamp.txt"
        elif path.startswith("/models/"):
            target = (stl_root / path[len("/models/") :]).resolve()
        elif path.startswith("/previews/"):
            target = (preview / path[len("/previews/") :]).resolve()
        elif path.startswith("/references/"):
            target = (refs / path[len("/references/") :]).resolve()
        else:
            self.send_error(404)
            return
        self._serve_file(target, preview, refs, stl_root)

    def _serve_file(self, target: Path, *roots: Path) -> None:
        if not target.is_file() or not _is_inside(target, *roots):
            self.send_error(404)
            return
        data = target.read_bytes()
        content_type = {
            ".html": "text/html; charset=utf-8",
            ".js": "text/javascript; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".json": "application/json; charset=utf-8",
            ".txt": "text/plain; charset=utf-8",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".stl": "model/stl",
        }.get(target.suffix.lower(), "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        try:
            body = self._read_json_body()
            if path == "/api/shutdown":
                force = bool(body.get("force", False))
                with _JOB_LOCK:
                    busy = _CURRENT_JOB["state"] == "running"
                if busy and not force:
                    self._send_json({"error": "A generation job is currently running."}, status=409)
                    return
                self._send_json({"shutting_down": True, "pid": os.getpid()})
                if _ACTIVE_SERVER is not None:
                    threading.Thread(target=_ACTIVE_SERVER.shutdown, daemon=True).start()
                return

            if path == "/api/select-project":
                target = resolve_project(str(body.get("name", "")))
                _pointer().parent.mkdir(parents=True, exist_ok=True)
                _pointer().write_text(str(target.resolve()), encoding="utf-8")
                self._send_json(_project_state(target))
                return

            if path == "/api/generate":
                with _JOB_LOCK:
                    if _CURRENT_JOB["state"] == "running":
                        self._send_json({"error": "A generation job is already running."}, status=409)
                        return
                raw_name = str(body.get("project") or "custom-design").strip()
                name = _slugify_project(raw_name)
                desc = str(body.get("description") or "").strip()
                size_mm = float(body.get("size_mm") or body.get("height_mm") or 180.0)
                dim_axis = str(body.get("dimension_axis") or "height").lower()
                if dim_axis not in {"height", "length"}:
                    dim_axis = "height"
                mode = str(body.get("quality_mode") or "standard").lower()
                if not desc:
                    self._send_json({"error": "Please enter a design description."}, status=400)
                    return

                _CANCEL_EVENT.clear()
                _set_job("running", "Preparing design", f"Starting {mode} workflow for {name}...", name, None, None)

                def _bg() -> None:
                    try:
                        from studio.intent import DesignBrief, quality_mode_config, route_design
                        from studio.orchestrator import run_text_to_3d

                        cfg = quality_mode_config(mode)
                        brief = DesignBrief(description=desc, quality_mode=mode)
                        routing = route_design(brief)

                        def _on_stage(st: str, det: str) -> None:
                            _set_job("running", st, det, name, None, None)

                        def _on_pid(pid: str) -> None:
                            with _JOB_LOCK:
                                _CURRENT_JOB["prompt_id"] = pid

                        res = run_text_to_3d(
                            name,
                            desc,
                            quality=cfg["gen_quality"],
                            height_mm=size_mm,
                            dimension_axis=dim_axis,
                            cancel_event=_CANCEL_EVENT,
                            on_stage=_on_stage,
                            on_prompt_id=_on_pid,
                        )
                        if _CANCEL_EVENT.is_set():
                            _set_job("cancelled", "Cancelled", "Generation was cancelled.", name, None, None)
                            return
                        gen = res["generation"]
                        mesh_info = gen.get("mesh") or {}
                        if gen.get("readiness") == "VALIDATION_FAILED" or not mesh_info.get("published"):
                            reason = mesh_info.get("note") or gen.get("readiness_meaning") or "Validation or fidelity failed."
                            _set_job("failed", "Validation failed", reason, name, gen.get("prompt_id"), reason)
                            return
                        _pointer().parent.mkdir(parents=True, exist_ok=True)
                        _pointer().write_text(str(Path(res["project"]).resolve()), encoding="utf-8")
                        _set_job("completed", "Design ready", f"Created {name} ({routing['method']}).", name, gen.get("prompt_id"), None)
                    except Exception as exc:
                        if _CANCEL_EVENT.is_set():
                            _set_job("cancelled", "Cancelled", "Generation was cancelled.", name, None, None)
                        else:
                            _set_job("failed", "Generation failed", str(exc), name, None, str(exc))

                threading.Thread(target=_bg, daemon=True).start()
                self._send_json({"started": True, "project": name, "quality_mode": mode, "dimension_axis": dim_axis})
                return

            if path == "/api/cancel":
                _CANCEL_EVENT.set()
                with _JOB_LOCK:
                    pid = _CURRENT_JOB.get("prompt_id")
                    proj = _CURRENT_JOB.get("project")
                    was_running = _CURRENT_JOB.get("state") == "running"
                interrupted = False
                if pid:
                    try:
                        from studio.comfy_client import ComfyClient

                        interrupted = ComfyClient().interrupt_if_current(pid)
                    except Exception:
                        pass
                if was_running:
                    _set_job("cancelled", "Cancelled", "Cancellation requested; ComfyUI interrupted." if interrupted else "Cancellation requested.", proj, pid, None)
                self._send_json({"cancelled": True, "interrupted_comfy": interrupted})
                return

            project = active_project()
            if path == "/api/open-bambu":
                from studio.bambu import open_project

                opened = open_project(project)
                self._send_json({"opened": str(opened), "note": "Bambu Studio opened. No print job was started."})
                return
            if path == "/api/slice":
                from studio.slicer import slice_artifact

                rep = slice_artifact(
                    project,
                    nozzle_mm=float(body.get("nozzle_mm", 0.4)),
                    layer_height=float(body.get("layer_height", 0.20)),
                    material=str(body.get("material", "pla")),
                    supports=bool(body.get("supports", True)),
                )
                self._send_json(rep)
                return
            if path == "/api/select-candidate":
                from studio.candidates import publish_candidate

                cid = str(body.get("candidate_id", ""))
                res = publish_candidate(project, cid, allow_review=bool(body.get("allow_review", False)))
                self._send_json(res)
                return

            self._send_json({"error": "Unknown endpoint"}, status=404)
        except Exception as exc:
            self._send_json({"error": str(exc)}, status=400)


def _is_inside(path: Path, *roots: Path) -> bool:
    resolved = path.resolve()
    for root in roots:
        if not root.exists():
            continue
        try:
            resolved.relative_to(root.resolve())
            return True
        except ValueError:
            continue
    return False


def _probe_health(port: int) -> dict[str, Any] | None:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1.5) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return {"ok": False, "legacy_404": True}
        return None
    except Exception:
        return None


def _listening_studio_pid(port: int) -> tuple[int | None, bool]:
    """Return (pid, is_our_studio_serve) for the process listening on `port`."""
    if os.name != "nt":
        return None, False
    try:
        net = subprocess.run(
            ["netstat", "-ano", "-p", "tcp"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        pid: int | None = None
        target = f":{int(port)}"
        for line in net.stdout.splitlines():
            parts = line.split()
            if len(parts) >= 5 and parts[0].upper() == "TCP" and parts[3].upper() == "LISTENING":
                if parts[1].endswith(target):
                    try:
                        pid = int(parts[4])
                        break
                    except ValueError:
                        continue
        if not pid:
            return None, False
        ps = subprocess.run(
            [
                "powershell",
                "-NoLogo",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                f"(Get-CimInstance Win32_Process -Filter 'ProcessId={pid}').CommandLine",
            ],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        cmd = ps.stdout.strip()
        is_studio = "studio.serve" in cmd and "ComfyUI" not in cmd
        return pid, is_studio
    except Exception:
        return None, False


def viewer_status(port: int = 8765) -> dict[str, Any]:
    if not _port_open(port):
        return {"running": False, "port": port, "compatible": False}
    health = _probe_health(port)
    expected_fp = server_fingerprint()
    expected_ws = str(workspace_root().resolve())
    if health and health.get("ok"):
        compatible = (
            health.get("service") == SERVER_SERVICE_ID
            and health.get("api_version") == SERVER_API_VERSION
            and health.get("fingerprint") == expected_fp
            and health.get("workspace") == expected_ws
        )
        return {"running": True, "port": port, "compatible": compatible, "health": health, "expected_fingerprint": expected_fp}
    pid, is_studio = _listening_studio_pid(port)
    return {"running": True, "port": port, "compatible": False, "legacy_or_unknown": True, "pid": pid, "is_studio_serve": is_studio}


def stop_viewer(port: int = 8765, *, force: bool = False) -> dict[str, Any]:
    """Safely stop only a verified studio.serve process on `port`."""
    if not _port_open(port):
        return {"stopped": True, "reason": "Not running."}
    health = _probe_health(port)
    if health and health.get("ok") and health.get("service") == SERVER_SERVICE_ID:
        if health.get("job_state") == "running" and not force:
            raise RuntimeError("Refusing to stop studio server while a generation job is running.")
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/shutdown",
            data=json.dumps({"force": force}).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            urllib.request.urlopen(req, timeout=3).read()
        except Exception:
            pass
    else:
        pid, is_studio = _listening_studio_pid(port)
        if not pid or not is_studio:
            raise RuntimeError(f"Port {port} is occupied by a non-studio process (pid={pid}); refusing to terminate it.")
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, check=False)

    for _ in range(30):
        if not _port_open(port):
            return {"stopped": True}
        time.sleep(0.1)
    raise RuntimeError(f"Timed out waiting for port {port} to close.")


def restart_viewer(project: Path | None = None, port: int = 8765, *, force: bool = False, open_browser: bool = False) -> str:
    if _port_open(port):
        stop_viewer(port=port, force=force)
    if project is None:
        try:
            project = active_project()
        except FileNotFoundError:
            project = None
    return _start_viewer(project, port=port, open_browser=open_browser)


def serve_forever(port: int = 8765) -> None:
    global _ACTIVE_SERVER
    ThreadingHTTPServer.allow_reuse_address = True
    _ACTIVE_SERVER = ThreadingHTTPServer(("127.0.0.1", port), _ViewerHandler)
    _ACTIVE_SERVER.serve_forever()


def _start_viewer(project: Path | None, *, port: int = 8765, open_browser: bool = False) -> str:
    pointer = _pointer()
    pointer.parent.mkdir(parents=True, exist_ok=True)
    if project is not None:
        pointer.write_text(str(project.resolve()), encoding="utf-8")
    url = f"http://127.0.0.1:{port}/"
    lock_path = pointer.parent / "viewer.starting"
    try:
        lock_fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        for _ in range(50):
            if _port_open(port):
                break
            time.sleep(0.1)
    else:
        os.close(lock_fd)
        try:
            if not _port_open(port):
                flags = 0
                if sys.platform == "win32":
                    flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW
                subprocess.Popen(
                    [sys.executable, "-m", "studio.serve", str(port)],
                    cwd=str(workspace_root()),
                    creationflags=flags,
                    close_fds=True,
                )
                for _ in range(40):
                    if _port_open(port):
                        break
                    time.sleep(0.1)
        finally:
            lock_path.unlink(missing_ok=True)
    if open_browser:
        import webbrowser

        webbrowser.open(url)
    return url


def ensure_viewer(project: Path, port: int = 8765, open_browser: bool = False) -> str:
    """Point the viewer at this project; start or safely restart outdated studio servers."""
    project = project.resolve()
    pointer = _pointer()
    pointer.parent.mkdir(parents=True, exist_ok=True)
    pointer.write_text(str(project), encoding="utf-8")
    url = f"http://127.0.0.1:{port}/"

    if _port_open(port):
        st = viewer_status(port)
        if st.get("compatible"):
            if open_browser:
                import webbrowser

                webbrowser.open(url)
            return url
        # Outdated studio server -> safely restart it; non-studio process -> raise RuntimeError.
        stop_viewer(port=port, force=False)
    return _start_viewer(project, port=port, open_browser=open_browser)


def serve_named(name: str, port: int = 8765, open_browser: bool = True) -> str:
    return ensure_viewer(resolve_project(name), port=port, open_browser=open_browser)


if __name__ == "__main__":
    chosen = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    serve_forever(chosen)
