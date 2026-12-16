"""Local ComfyUI client. Talks only to 127.0.0.1 unless a loopback URL is configured.

Jobs are identified by the prompt id returned for that submission. Results are
read from that prompt's history, not from the newest file in the output folder.
A failed job is not resubmitted.
"""

from __future__ import annotations

import json
import mimetypes
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any


class ComfyError(RuntimeError):
    pass


class ComfyUnavailable(ComfyError):
    pass


def _loopback(base_url: str) -> str:
    parsed = urllib.parse.urlparse(base_url)
    host = (parsed.hostname or "").lower()
    if host not in {"127.0.0.1", "localhost"}:
        raise ComfyError(f"Refusing to contact a non-local ComfyUI address: {base_url}")
    if parsed.scheme not in {"http", "ws"}:
        raise ComfyError(f"Unsupported ComfyUI URL scheme: {parsed.scheme}")
    return base_url.rstrip("/")


class _LocalRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect to a public host is refused before the next request is sent."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _loopback(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def free_comfy_vram(base_url: str = "http://127.0.0.1:8188") -> dict:
    """Safely ask an idle local ComfyUI server to unload models and free GPU VRAM."""
    try:
        client = ComfyClient(base_url=base_url, timeout=5)
        return client.free_memory()
    except Exception as exc:
        return {"freed": False, "reason": f"ComfyUI unreachable or busy: {exc}"}


def ensure_comfy_running(base_url: str = "http://127.0.0.1:8188", *, wait_s: float = 45.0) -> dict:
    """Reuse a running local ComfyUI instance, or start the installed ComfyUI backend if stopped."""
    import os
    import subprocess
    import sys

    client = ComfyClient(base_url)
    try:
        return client.system_stats()
    except ComfyUnavailable:
        pass

    local_app = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    roaming = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
    comfy_dir = local_app / "Comfy-Desktop" / "ComfyUI-Installs" / "ComfyUI" / "ComfyUI"
    py_exe = comfy_dir / ".venv" / "Scripts" / "python.exe"
    main_py = comfy_dir / "main.py"
    if not py_exe.is_file() or not main_py.is_file():
        raise ComfyUnavailable("ComfyUI is not running and the local ComfyUI Desktop installation was not found.")

    cmd = [
        str(py_exe),
        str(main_py),
        "--listen",
        "127.0.0.1",
        "--port",
        "8188",
        "--input-directory",
        str(local_app / "Comfy-Desktop" / "ComfyUI-Shared" / "input"),
        "--output-directory",
        str(local_app / "Comfy-Desktop" / "ComfyUI-Shared" / "output"),
    ]
    yaml_dir = roaming / "Comfy Desktop" / "instance-model-paths"
    if yaml_dir.is_dir():
        yamls = sorted(yaml_dir.glob("*.yaml"))
        if yamls:
            cmd.extend(["--extra-model-paths-config", str(yamls[0])])

    flags = (subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW) if sys.platform == "win32" else 0
    subprocess.Popen(cmd, cwd=str(comfy_dir), creationflags=flags, close_fds=True)

    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        try:
            return client.system_stats()
        except ComfyUnavailable:
            time.sleep(1.0)
    raise ComfyUnavailable(f"Started local ComfyUI, but {base_url} did not answer within {wait_s:.0f}s.")


def _open(request: urllib.request.Request, timeout: float):
    opener = urllib.request.build_opener(_LocalRedirect)
    return opener.open(request, timeout=timeout)


class ComfyClient:
    def __init__(self, base_url: str = "http://127.0.0.1:8188", *, timeout: float = 30) -> None:
        self.base_url = _loopback(base_url)
        self.timeout = timeout
        self.client_id = uuid.uuid4().hex

    def _request(self, method: str, path: str, payload: dict | None = None, timeout: float | None = None) -> dict:
        url = self.base_url + path
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        last_exc: Exception | None = None
        for attempt in range(4):
            request = urllib.request.Request(url, data=data, method=method)
            request.add_header("Connection", "close")
            if data is not None:
                request.add_header("Content-Type", "application/json")
            try:
                with _open(request, timeout or self.timeout) as response:
                    body = response.read()
                if not body:
                    return {}
                return json.loads(body.decode("utf-8"))
            except (urllib.error.URLError, OSError) as exc:
                last_exc = exc
                if ("10055" in str(exc) or "10048" in str(exc)) and attempt < 3:
                    time.sleep(2.0 * (attempt + 1))
                    continue
                raise ComfyUnavailable(f"ComfyUI is not reachable at {self.base_url}. {exc}") from exc
        raise ComfyUnavailable(f"ComfyUI is not reachable at {self.base_url}. {last_exc}")

    def system_stats(self) -> dict:
        return self._request("GET", "/system_stats")

    def object_info(self, class_name: str | None = None) -> dict:
        path = "/object_info" if class_name is None else f"/object_info/{urllib.parse.quote(class_name)}"
        return self._request("GET", path, timeout=60)

    def queue(self) -> dict:
        return self._request("GET", "/queue")

    def free_memory(self) -> dict:
        """Unload ComfyUI models and free VRAM only if no jobs are running or queued."""
        q = self.queue()
        running = q.get("queue_running") or []
        pending = q.get("queue_pending") or []
        if running or pending:
            return {
                "freed": False,
                "reason": f"ComfyUI has {len(running)} running and {len(pending)} pending job(s); refusing to unload.",
            }
        try:
            self._request("POST", "/free", {"unload_models": True, "free_memory": True}, timeout=10)
            return {"freed": True, "reason": "ComfyUI models unloaded and VRAM freed."}
        except ComfyError as exc:
            return {"freed": False, "reason": str(exc)}

    def upload_image(self, path: Path) -> str:
        """Upload one image and return the name ComfyUI stored."""
        path = path.resolve()
        if not path.is_file():
            raise FileNotFoundError(path)
        if path.stat().st_size > 30 * 1024 * 1024:
            raise ComfyError(f"Image is larger than 30 MB: {path}")
        boundary = "----studio" + uuid.uuid4().hex
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        import hashlib

        file_bytes = path.read_bytes()
        # Queued prompts resolve input names at execution time across all projects.
        upload_name = f"studio-{hashlib.sha256(file_bytes).hexdigest()}{path.suffix.lower()}"
        chunks = [
            f"--{boundary}\r\n".encode(),
            f'Content-Disposition: form-data; name="image"; filename="{upload_name}"\r\n'.encode(),
            f"Content-Type: {mime}\r\n\r\n".encode(),
            file_bytes,
            f"\r\n--{boundary}\r\n".encode(),
            b'Content-Disposition: form-data; name="overwrite"\r\n\r\nfalse\r\n',
            f"--{boundary}--\r\n".encode(),
        ]
        body = b"".join(chunks)
        for attempt in range(4):
            request = urllib.request.Request(self.base_url + "/upload/image", data=body, method="POST")
            request.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
            request.add_header("Connection", "close")
            try:
                with _open(request, self.timeout) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                break
            except (urllib.error.URLError, OSError) as exc:
                if ("10055" in str(exc) or "10048" in str(exc)) and attempt < 3:
                    time.sleep(2.0 * (attempt + 1))
                    continue
                raise ComfyUnavailable(f"Image upload failed. {exc}") from exc
        name = payload.get("name")
        if not name:
            raise ComfyError(f"ComfyUI did not return an uploaded filename: {payload}")
        return str(name)

    def submit(self, prompt: dict) -> str:
        """Submit an API-format prompt. Does not retry."""
        response = self._request(
            "POST",
            "/prompt",
            {"prompt": prompt, "client_id": self.client_id},
            timeout=60,
        )
        if response.get("node_errors"):
            raise ComfyError(f"ComfyUI rejected the workflow: {json.dumps(response['node_errors'])[:2000]}")
        prompt_id = response.get("prompt_id")
        if not prompt_id:
            raise ComfyError(f"ComfyUI did not return a prompt id: {response}")
        return str(prompt_id)

    def history(self, prompt_id: str) -> dict:
        return self._request("GET", f"/history/{urllib.parse.quote(prompt_id)}")

    def interrupt_if_current(self, prompt_id: str) -> bool:
        """Interrupt only when this prompt is the one currently running."""
        running = self.queue().get("queue_running") or []
        current_ids = []
        for item in running:
            if isinstance(item, list) and len(item) > 1:
                current_ids.append(str(item[1]))
        if prompt_id not in current_ids:
            return False
        self._request("POST", "/interrupt", {})
        return True

    def wait(self, prompt_id: str, *, timeout: float, poll: float = 3.0) -> dict:
        """Poll history until this prompt id finishes or the timeout expires.

        Progress also listens on the local WebSocket when the optional
        websocket-client package is installed. Polling remains the source of
        the final history record.
        """
        deadline = time.monotonic() + timeout
        socket = _progress_socket(self.base_url, self.client_id)
        try:
            while time.monotonic() < deadline:
                if socket is not None:
                    _drain_socket(socket, seconds=0.2)
                record = self.history(prompt_id)
                entry = record.get(prompt_id)
                if entry and entry.get("status", {}).get("completed"):
                    status = entry["status"]
                    if status.get("status_str") == "error":
                        raise ComfyError(_format_execution_error(entry))
                    return entry
                if entry and entry.get("status", {}).get("status_str") == "error":
                    raise ComfyError(_format_execution_error(entry))
                time.sleep(poll)
        finally:
            if socket is not None:
                socket.close()
        raise ComfyError(f"ComfyUI did not finish prompt {prompt_id} within {timeout:.0f} seconds.")

    def download_output(self, item: dict, destination: Path) -> Path:
        filename = item.get("filename") or ""
        subfolder = item.get("subfolder") or ""
        if not filename or Path(filename).name != filename or ".." in subfolder or Path(subfolder).is_absolute():
            raise ComfyError(f"Refusing an output path that is not a local file name: {item}")
        query = urllib.parse.urlencode(
            {
                "filename": filename,
                "subfolder": subfolder,
                "type": item.get("type") or "output",
            }
        )
        url = self.base_url + "/view?" + query
        destination.parent.mkdir(parents=True, exist_ok=True)
        for attempt in range(4):
            try:
                req = urllib.request.Request(url)
                req.add_header("Connection", "close")
                with _open(req, self.timeout) as response:
                    destination.write_bytes(response.read())
                return destination
            except (urllib.error.URLError, OSError) as exc:
                if ("10055" in str(exc) or "10048" in str(exc)) and attempt < 3:
                    time.sleep(2.0 * (attempt + 1))
                    continue
                raise ComfyUnavailable(f"Could not download {filename}. {exc}") from exc
        return destination


def handoff_smoke_prompt(image_filename: str | None = None) -> dict[str, Any]:
    """Lightweight real neural ComfyUI graph (BiRefNet) for GPU handoff verification."""
    if image_filename:
        return {
            "1": {
                "class_type": "LoadBackgroundRemovalModel",
                "inputs": {"bg_removal_name": "birefnet.safetensors"},
            },
            "2": {
                "class_type": "LoadImage",
                "inputs": {"image": image_filename},
            },
            "3": {
                "class_type": "RemoveBackground",
                "inputs": {"bg_removal_model": ["1", 0], "image": ["2", 0]},
            },
            "4": {
                "class_type": "MaskToImage",
                "inputs": {"mask": ["3", 0]},
            },
            "5": {
                "class_type": "PreviewImage",
                "inputs": {"images": ["4", 0]},
            },
        }
    return {
        "1": {
            "class_type": "EmptyImage",
            "inputs": {"width": 64, "height": 64, "batch_size": 1, "color": 0},
        },
        "2": {
            "class_type": "PreviewImage",
            "inputs": {"images": ["1", 0]},
        },
    }


def run_comfy_inference(
    prompt: dict[str, Any] | None = None,
    *,
    base_url: str = "http://127.0.0.1:8188",
    timeout: float = 180.0,
    smoke_image: Path | None = None,
) -> dict[str, Any]:
    """Submit a ComfyUI prompt and return only after that prompt succeeds."""
    client = ComfyClient(base_url)
    client.system_stats()
    if prompt is None and smoke_image is not None and Path(smoke_image).is_file():
        uploaded = client.upload_image(Path(smoke_image))
        prompt = handoff_smoke_prompt(uploaded)
    prompt_id = client.submit(prompt or handoff_smoke_prompt())
    entry = client.wait(prompt_id, timeout=timeout)
    status = str((entry.get("status") or {}).get("status_str") or "")
    if status != "success":
        raise ComfyError(f"ComfyUI inference finished with status {status or 'unknown'}.")
    return {"ok": True, "prompt_id": prompt_id, "status": status}


def output_files(history_entry: dict) -> list[dict]:
    """Collect files this prompt reported. Ignores every other output."""
    found: list[dict] = []

    def walk(value: object) -> None:
        if isinstance(value, dict):
            if "filename" in value and ("type" in value or "subfolder" in value):
                found.append(value)
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(history_entry.get("outputs") or {})
    return found


def execution_timings(history_entry: dict) -> dict:
    """Extract ComfyUI server-side execution timing and cached nodes from history."""
    status = history_entry.get("status") or {}
    messages = status.get("messages") or []
    ts_start = None
    ts_end = None
    cached_nodes: list[str] = []
    for item in messages:
        if not isinstance(item, list) or len(item) < 2 or not isinstance(item[1], dict):
            continue
        kind, payload = item[0], item[1]
        if kind == "execution_start" and "timestamp" in payload:
            ts_start = payload["timestamp"]
        elif kind == "execution_cached" and "nodes" in payload:
            cached_nodes = list(payload["nodes"])
        elif kind == "execution_success" and "timestamp" in payload:
            ts_end = payload["timestamp"]
    server_ms = None
    if isinstance(ts_start, (int, float)) and isinstance(ts_end, (int, float)) and ts_end >= ts_start:
        server_ms = int(ts_end - ts_start)
    return {
        "server_execution_ms": server_ms,
        "cached_nodes": cached_nodes,
        "status_str": status.get("status_str"),
    }


def _format_execution_error(entry: dict) -> str:
    messages = entry.get("status", {}).get("messages") or []
    text = json.dumps(messages)[:2000]
    lowered = text.lower()
    if "out of memory" in lowered or "cuda" in lowered and "memory" in lowered:
        return "ComfyUI ran out of GPU memory. " + text
    return "ComfyUI reported a node failure. " + text


def _progress_socket(base_url: str, client_id: str):
    try:
        import websocket
    except ImportError:
        return None
    parsed = urllib.parse.urlparse(base_url)
    url = f"ws://{parsed.hostname}:{parsed.port or 8188}/ws?clientId={client_id}"
    try:
        socket = websocket.create_connection(url, timeout=5)
    except Exception:
        return None
    socket.settimeout(0.2)
    return socket


def _drain_socket(socket, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            socket.recv()
        except Exception:
            return
