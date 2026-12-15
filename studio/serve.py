"""Browser viewer for the latest STL exports. It never starts a print.

One background process serves whichever project `.cache/active_project.txt` names,
so a rebuild can switch models without starting a second server.
"""

from __future__ import annotations

import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from studio.paths import resolve_project, static_dir, workspace_root


def _pointer() -> Path:
    return workspace_root() / ".cache" / "active_project.txt"


def active_project() -> Path:
    pointer = _pointer()
    if not pointer.is_file():
        raise FileNotFoundError("No design has been built yet.")
    return Path(pointer.read_text(encoding="utf-8").strip())


def write_viewer_files(project: Path, manifest: dict, stamp: str) -> None:
    preview = project / "previews"
    preview.mkdir(parents=True, exist_ok=True)
    import json

    (preview / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (preview / "stamp.txt").write_text(stamp, encoding="utf-8")


def _port_open(port: int) -> bool:
    import socket

    with socket.socket() as sock:
        sock.settimeout(0.2)
        return sock.connect_ex(("127.0.0.1", port)) == 0


class _ViewerHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        try:
            project = active_project()
        except FileNotFoundError:
            self.send_error(404, "No active design")
            return
        static = static_dir()
        preview = project / "previews"
        stl_root = project / "exports" / "stl"
        if path in ("/", "/index.html"):
            target = static / "index.html"
        elif path.startswith("/static/"):
            target = (static / path[len("/static/") :]).resolve()
        elif path == "/manifest.json":
            target = preview / "manifest.json"
        elif path == "/stamp.txt":
            target = preview / "stamp.txt"
        elif path.startswith("/models/"):
            target = (stl_root / path[len("/models/") :]).resolve()
        else:
            self.send_error(404)
            return
        if not target.is_file() or not _is_inside(target, static, preview, stl_root):
            self.send_error(404)
            return
        data = target.read_bytes()
        content_type = {
            ".html": "text/html; charset=utf-8",
            ".js": "text/javascript; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".json": "application/json; charset=utf-8",
            ".txt": "text/plain; charset=utf-8",
            ".stl": "model/stl",
        }.get(target.suffix.lower(), "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)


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


def serve_forever(port: int = 8765) -> None:
    server = ThreadingHTTPServer(("127.0.0.1", port), _ViewerHandler)
    server.serve_forever()


def ensure_viewer(project: Path, port: int = 8765, open_browser: bool = False) -> str:
    """Point the viewer at this project and start it if it is not already running."""
    import os

    project = project.resolve()
    pointer = _pointer()
    pointer.parent.mkdir(parents=True, exist_ok=True)
    pointer.write_text(str(project), encoding="utf-8")
    url = f"http://127.0.0.1:{port}/"
    if _port_open(port):
        if open_browser:
            import webbrowser

            webbrowser.open(url)
        return url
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


def serve_named(name: str, port: int = 8765, open_browser: bool = True) -> str:
    return ensure_viewer(resolve_project(name), port=port, open_browser=open_browser)


if __name__ == "__main__":
    chosen = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    serve_forever(chosen)
