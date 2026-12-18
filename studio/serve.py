"""Browser design-review workspace and STL viewer. Runs on 127.0.0.1 only and never starts a print."""

from __future__ import annotations

import hashlib
import json
import re
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from studio.fingerprint import file_sha256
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
    "candidate_preview",
    "length_axis",
    "shutdown",
    "experience",
]

_JOB_LOCK = threading.Lock()
_JOBS: dict[str, dict[str, Any]] = {}
_JOB_TOKENS: dict[str, Any] = {}
_ACTIVE_JOB_ID: str | None = None
_ACTIVE_SLICES = 0
_CURRENT_JOB: dict[str, Any] = {
    "job_id": None,
    "state": "idle",
    "stage": "",
    "detail": "",
    "project": None,
    "prompt_id": None,
    "started_at": None,
    "error": None,
}
_ACTIVE_SERVER: ThreadingHTTPServer | None = None


def server_fingerprint() -> str:
    """Hash of the studio server, backend modules, and frontend entrypoints."""
    digest = hashlib.sha256()
    studio_dir = Path(__file__).resolve().parent
    tracked = [
        studio_dir / "serve.py",
        studio_dir / "orchestrator.py",
        studio_dir / "intent.py",
        studio_dir / "slicer.py",
        studio_dir / "assessment.py",
        studio_dir / "toolpaths.py",
        studio_dir / "planner.py",
        studio_dir / "layout.py",
        studio_dir / "manufacturing.py",
        studio_dir / "printability.py",
        studio_dir / "printer_intelligence.py",
        studio_dir / "candidates.py",
        studio_dir / "meshops.py",
        studio_dir / "repair.py",
        studio_dir / "generate.py",
        studio_dir / "image_gen.py",
        studio_dir / "manifest.py",
        studio_dir / "bambu.py",
        static_dir() / "viewer.js",
        static_dir() / "index.html",
        static_dir() / "viewer.css",
        static_dir() / "experience" / "experience.js",
        static_dir() / "experience" / "experience.css",
    ]
    for path in tracked:
        if path.is_file():
            digest.update(path.name.encode("utf-8"))
            digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


_STARTUP_FINGERPRINT = server_fingerprint()
_STARTUP_TIME = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _persist_job(job: dict[str, Any]) -> None:
    proj_name = job.get("project")
    job_id = job.get("job_id")
    if not proj_name or not job_id:
        return
    try:
        jdir = resolve_project(str(proj_name)) / ".cache" / "jobs"
        jdir.mkdir(parents=True, exist_ok=True)
        (jdir / f"{job_id}.json").write_text(json.dumps(job, indent=2), encoding="utf-8")
    except Exception:
        pass


def _set_job(
    state: str,
    stage: str = "",
    detail: str = "",
    project: str | None = None,
    prompt_id: str | None = None,
    error: str | None = None,
    *,
    job_id: str | None = None,
    extra: dict[str, Any] | None = None,
) -> None:
    global _ACTIVE_JOB_ID
    with _JOB_LOCK:
        target_id = job_id if job_id is not None else _CURRENT_JOB.get("job_id")
        if state == "idle":
            target_id = None
            _ACTIVE_JOB_ID = None
        elif job_id is not None and _ACTIVE_JOB_ID is not None and job_id != _ACTIVE_JOB_ID:
            return
        _CURRENT_JOB.update(
            {
                "job_id": target_id,
                "state": state,
                "stage": stage,
                "detail": detail,
                "project": project,
                "prompt_id": prompt_id if prompt_id is not None else (_CURRENT_JOB.get("prompt_id") if target_id else None),
                "error": error,
            }
        )
        if extra:
            _CURRENT_JOB.update(extra)
        if target_id:
            snap = dict(_CURRENT_JOB)
            _JOBS[target_id] = snap
            _persist_job(snap)


def _plain_status(manifest: dict[str, Any], live: dict[str, Any] | None = None) -> tuple[str, str]:
    readiness = manifest.get("published_readiness") or manifest.get("latest_readiness") or "DRAFT"
    fid = manifest.get("design_fidelity_status") or manifest.get("latest_design_fidelity_status")
    if fid == "REVIEW_REQUIRED":
        return "Some details changed during repair — review recommended", "warn"
    if fid == "UNACCEPTABLE_RECONSTRUCTION" or readiness == "VALIDATION_FAILED":
        return "Needs repair or attention before printing", "fail"
    if (live and live.get("slice_verified_live")) or (live is None and readiness == "SLICE_VERIFIED"):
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


def _list_revisions(project: Path) -> list[dict[str, Any]]:
    archive = project / "archive"
    if not archive.is_dir():
        return []
    items: list[dict[str, Any]] = []
    for entry in sorted(archive.iterdir(), key=lambda p: p.name, reverse=True):
        if not entry.is_dir() or entry.name in {"failed", "review"}:
            continue
        summary_file = entry / "summary.txt"
        summary = summary_file.read_text(encoding="utf-8").strip() if summary_file.is_file() else ""
        items.append(
            {
                "revision": entry.name,
                "summary": summary,
                "has_overrides": (entry / "parameter_overrides.json").is_file(),
            }
        )
    return items[:25]


def _parameter_payload(project: Path) -> dict[str, Any] | None:
    if not (project / "src" / "design.py").is_file():
        return None
    try:
        from studio.parameters import read_override_values
        from studio.pipeline import load_parameters

        params = load_parameters(project)
        stored = read_override_values(project)
        effective = params.with_overrides(stored) if stored else params
        return {
            "has_parameters": True,
            "schema": params.schema(),
            "defaults": params.as_dict(),
            "overrides": stored,
            "values": effective.as_dict(),
            "errors": effective.validation_errors(),
        }
    except Exception as exc:
        return {"has_parameters": False, "error": str(exc)}


def _optimization_summary(project: Path) -> dict[str, Any] | None:
    from studio.optimizer.journal import journal_path

    path = journal_path(project)
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"status": "corrupt"}
    budget = raw.get("budget") or {}
    return {
        "algorithm": raw.get("algorithm"),
        "stopping_reason": raw.get("stopping_reason"),
        "trials": budget.get("new_trials"),
        "budget": budget,
        "frontier_count": len(raw.get("frontier") or []),
    }


def _project_state(project: Path) -> dict[str, Any]:
    from studio.manifest import live_status
    from studio.outcomes import list_print_outcomes
    from studio.slicer import manufacturing_status_summary

    pjson = project / "project.json"
    manifest = json.loads(pjson.read_text(encoding="utf-8")) if pjson.is_file() else {}
    live = live_status(project, manifest) if manifest else {}
    label, tone = _plain_status(manifest, live)
    mfg_status = manufacturing_status_summary(manifest, live) if manifest else {"status": "draft", "label": "Draft", "tone": "muted"}
    slice_path = project / "reports" / "slice_report.json"
    slice_report = json.loads(slice_path.read_text(encoding="utf-8")) if slice_path.is_file() else None
    vis_path = project / "reports" / "visual_review.json"
    visual_review = json.loads(vis_path.read_text(encoding="utf-8")) if vis_path.is_file() else None
    corr_path = project / "reports" / "correction_history.json"
    correction_history = json.loads(corr_path.read_text(encoding="utf-8")) if corr_path.is_file() else None
    candidates: list[dict[str, Any]] = []
    croot = project / "candidates"
    if croot.is_dir():
        for cj in sorted(croot.glob("*/candidate.json")):
            try:
                rec = json.loads(cj.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            from studio.candidates import publication_block_reason, visual_requirement_state

            rec["visual_requirement_state"] = visual_requirement_state(rec)
            rec["publication_block_reason"] = publication_block_reason(rec)
            candidates.append(rec)
    printability = None
    printability_file = project / "reports" / "printability.json"
    if printability_file.is_file():
        try:
            printability = json.loads(printability_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
    manual_review_pending = None
    mr_file = project / "reports" / "manual_review_pending.json"
    if mr_file.is_file():
        try:
            manual_review_pending = json.loads(mr_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
    man_file = project / "project.json"
    man_data: dict[str, Any] = {}
    if man_file.is_file():
        try:
            man_data = json.loads(man_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
    artifact_stages = {
        "design_geometry": {
            "present": (project / "src" / "design.py").is_file() or any((project / "exports" / "step").glob("*.step")),
            "source_file": "src/design.py" if (project / "src" / "design.py").is_file() else None,
        },
        "manufacturing_geometry": {
            "present": bool(man_data.get("manufacturing_artifact")) or any((project / "exports" / "stl").glob("*.stl")),
            "artifact": man_data.get("manufacturing_artifact"),
            "readiness": live.get("published_readiness"),
        },
        "prepared_slice": {
            "verified": bool(live.get("slice_verified_live")),
            "sliced_3mf": (slice_report or {}).get("sliced_3mf") if isinstance(slice_report, dict) else None,
        },
    }
    return {
        "active": True,
        "name": project.name,
        "path": project.relative_to(projects_dir()).as_posix() if _is_inside(project, projects_dir()) else project.name,
        "plain_status": label,
        "tone": tone,
        "live_status": live,
        "manufacturing_status": mfg_status,
        "artifact_stages": artifact_stages,
        "manifest": manifest,
        "slice": slice_report if live.get("slice_verified_live") else None,
        "printability": printability,
        "visual_review": visual_review,
        "manual_review_pending": manual_review_pending,
        "parameters": _parameter_payload(project),
        "revisions": _list_revisions(project),
        "correction_history": correction_history,
        "print_outcomes": list_print_outcomes(project),
        "optimization": _optimization_summary(project),
        "candidates": candidates,
        "has_contact_sheet": (project / "previews" / "contact_sheet.png").is_file(),
        "has_reference": (project / "references" / "latest_reference.png").is_file(),
        "has_preview": (project / "previews" / "manifest.json").is_file(),
        "stamp": (project / "previews" / "stamp.txt").read_text(encoding="utf-8").strip() if (project / "previews" / "stamp.txt").is_file() else None,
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
        if length <= 0 or length > 25_000_000:
            if length > 25_000_000:
                raise ValueError("Request body exceeds 25 MB limit.")
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/api/health":
            with _JOB_LOCK:
                job_state = _CURRENT_JOB["state"]
                active_slices = _ACTIVE_SLICES
            self._send_json(
                {
                    "ok": True,
                    "service": SERVER_SERVICE_ID,
                    "api_version": SERVER_API_VERSION,
                    "fingerprint": _STARTUP_FINGERPRINT,
                    "startup_time": _STARTUP_TIME,
                    "pid": os.getpid(),
                    "workspace": str(workspace_root().resolve()),
                    "capabilities": CAPABILITIES,
                    "job_state": job_state,
                    "active_slices": active_slices,
                }
            )
            return
        if path == "/api/projects":
            self._send_json({"projects": _list_projects()})
            return
        if path == "/api/manufacturing/capabilities":
            from studio.optimizer.flags import engine_capabilities

            self._send_json(engine_capabilities())
            return
        if path == "/api/job-status":
            with _JOB_LOCK:
                snap = dict(_CURRENT_JOB)
            if snap.get("started_at") and snap.get("state") in {"running", "cancelling", "committing"}:
                snap["elapsed_s"] = round(time.time() - float(snap["started_at"]), 1)
            self._send_json(snap)
            return
        if path.startswith("/api/observe"):
            from studio.observation.http import handle_get as handle_observe_get

            handle_observe_get(self)
            return
        if path.startswith("/api/experience"):
            from studio.experience.http import handle_get

            handle_get(self)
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
        if path == "/api/parameters":
            self._send_json(_parameter_payload(project) or {"has_parameters": False})
            return
        if path == "/api/revisions":
            self._send_json({"revisions": _list_revisions(project)})
            return
        if path == "/api/print-outcomes":
            from studio.outcomes import list_print_outcomes

            self._send_json({"outcomes": list_print_outcomes(project)})
            return
        if path == "/api/optimization":
            from studio.optimizer.journal import journal_path

            path_journal = journal_path(project)
            journal = None
            if path_journal.is_file():
                try:
                    raw = json.loads(path_journal.read_text(encoding="utf-8"))
                    journal = {key: raw.get(key) for key in ("algorithm", "stopping_reason", "budget", "frontier", "context_fingerprint")}
                except (OSError, json.JSONDecodeError):
                    journal = {"status": "corrupt"}
            from studio.optimizer.flags import PRODUCTION_ENGINE
            self._send_json({"journal": journal, "engine_default": PRODUCTION_ENGINE})
            return
        if path == "/api/knowledge":
            from studio.knowledge import knowledge_status

            self._send_json(knowledge_status())
            return
        if path == "/api/printer":
            from studio.printer_intelligence import load_printer_config

            self._send_json({"printer": load_printer_config()})
            return

        preview = project / "previews"
        refs = project / "references"
        stl_root = project / "exports" / "stl"
        preview_stl_root = project / ".cache" / "parameter_preview" / "exports" / "stl"
        if path == "/manifest.json":
            target = preview / "manifest.json"
        elif path == "/stamp.txt":
            target = preview / "stamp.txt"
        elif path.startswith("/models/"):
            target = (stl_root / path[len("/models/") :]).resolve()
        elif path.startswith("/preview-models/"):
            target = (preview_stl_root / path[len("/preview-models/") :]).resolve()
            self._serve_file(target, preview_stl_root)
            return
        elif path.startswith("/previews/"):
            target = (preview / path[len("/previews/") :]).resolve()
        elif path.startswith("/references/"):
            target = (refs / path[len("/references/") :]).resolve()
        elif path == "/api/candidate-preview":
            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            cid = (qs.get("candidate_id") or [""])[0]
            cdir = (project / "candidates" / cid).resolve()
            cands_root = (project / "candidates").resolve()
            if not cid or cdir.parent != cands_root or not (cdir / "candidate.stl").is_file():
                self.send_error(404, "Candidate STL not found")
                return
            self._serve_file(cdir / "candidate.stl", cands_root)
            return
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

    def _check_localhost_origin(self) -> bool:
        host = (self.headers.get("Host") or "").split(":")[0].lower()
        if host and host not in {"127.0.0.1", "localhost", "[::1]"}:
            return False
        origin = self.headers.get("Origin")
        if origin:
            parsed = urllib.parse.urlsplit(origin)
            if (parsed.hostname or "").lower() not in {"127.0.0.1", "localhost", "::1"}:
                return False
        return True

    def do_POST(self) -> None:  # noqa: N802
        global _ACTIVE_JOB_ID, _ACTIVE_SLICES
        if not self._check_localhost_origin():
            self._send_json({"error": "Forbidden: cross-origin or non-localhost request rejected."}, status=403)
            return
        path = self.path.split("?", 1)[0]
        try:
            body = self._read_json_body()
            if path.startswith("/api/observe"):
                from studio.observation.http import handle_post as handle_observe_post

                handle_observe_post(self, body)
                return
            if path.startswith("/api/experience"):
                from studio.experience.http import handle_post

                handle_post(self, body)
                return
            if path == "/api/shutdown":
                force = bool(body.get("force", False))
                with _JOB_LOCK:
                    busy = _CURRENT_JOB["state"] in {"running", "cancelling"} or _ACTIVE_SLICES > 0
                if busy and not force:
                    self._send_json({"error": "A generation or slicing job is currently running."}, status=409)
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

            if path == "/api/upload-reference":
                import base64
                import io
                from PIL import Image

                raw_name = str(body.get("project") or "custom-design").strip()
                name = _slugify_project(raw_name)
                b64 = str(body.get("data_base64") or "")
                if "," in b64:
                    b64 = b64.split(",", 1)[1]
                if not b64:
                    self._send_json({"error": "No image data provided."}, status=400)
                    return
                raw_bytes = base64.b64decode(b64, validate=True)
                if len(raw_bytes) > 15_000_000:
                    self._send_json({"error": "Uploaded reference exceeds 15 MB limit."}, status=400)
                    return
                img = Image.open(io.BytesIO(raw_bytes))
                img.verify()
                img = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
                if img.width < 32 or img.height < 32:
                    self._send_json({"error": "Reference image must be at least 32x32 pixels."}, status=400)
                    return

                proj_dir = (projects_dir() / name).resolve()
                if proj_dir.parent != projects_dir().resolve():
                    self._send_json({"error": "Invalid project path."}, status=400)
                    return
                ref_dir = proj_dir / "references"
                ref_dir.mkdir(parents=True, exist_ok=True)
                uid = uuid.uuid4().hex[:8]
                raw_name = Path(str(body.get("filename") or "reference.png")).name
                stem = "".join(ch if ch.isalnum() or ch in {"-", "_"} else "_" for ch in Path(raw_name).stem)[:40] or "reference"
                dest = ref_dir / f"uploaded_{uid}_{stem}.png"
                img.save(dest, format="PNG")
                img.save(ref_dir / "latest_reference.png", format="PNG")
                self._send_json(
                    {
                        "uploaded": True,
                        "project": name,
                        "path": str(dest),
                        "relative": dest.relative_to(proj_dir).as_posix(),
                        "sha256": file_sha256(dest),
                        "width": img.width,
                        "height": img.height,
                    }
                )
                return

            if path == "/api/generate":
                raw_name = str(body.get("project") or "custom-design").strip()
                name = _slugify_project(raw_name)
                desc = str(body.get("description") or "").strip()
                size_mm = float(body.get("size_mm") or body.get("height_mm") or 180.0)
                dim_axis = str(body.get("dimension_axis") or "height").lower()
                if dim_axis not in {"height", "length"}:
                    dim_axis = "height"
                mode = str(body.get("quality_mode") or "standard").lower()
                refs_in = [str(r) for r in (body.get("references") or []) if str(r).strip()]
                if not desc:
                    self._send_json({"error": "Please enter a design description."}, status=400)
                    return
                if size_mm < 5.0 or size_mm > 350.0:
                    self._send_json({"error": "Size must be between 5 and 350 mm."}, status=400)
                    return
                from studio.intent import normalize_manufacturing_objective, normalize_support_policy

                try:
                    objective = normalize_manufacturing_objective(body.get("manufacturing_objective"))
                    support_policy = normalize_support_policy(body.get("support_policy"), str(body.get("description", "")))
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, status=400)
                    return
                slice_after = bool(body.get("slice_after", True))
                manufacturing_text = str(body.get("manufacturing_objectives") or "")

                with _JOB_LOCK:
                    if _CURRENT_JOB["state"] in {"running", "cancelling", "committing", "publishing"}:
                        self._send_json({"error": "A generation job is already running or cancelling."}, status=409)
                        return
                    from studio.jobs import JobToken

                    job_id = uuid.uuid4().hex[:12]
                    token = JobToken(job_id)
                    _JOB_TOKENS[job_id] = token
                    _ACTIVE_JOB_ID = job_id
                    started_at = time.time()
                    _CURRENT_JOB.update(
                        {
                            "job_id": job_id,
                            "state": "running",
                            "stage": "Preparing design",
                            "detail": f"Starting {mode} workflow for {name}...",
                            "project": name,
                            "prompt_id": None,
                            "started_at": started_at,
                            "error": None,
                            "needs_cad_agent": False,
                            "routing": None,
                        }
                    )
                    _JOBS[job_id] = dict(_CURRENT_JOB)
                    _persist_job(_JOBS[job_id])

                def _bg() -> None:
                    try:
                        from studio.intent import DesignRequest, quality_mode_config
                        from studio.orchestrator import execute_design_request

                        cfg = quality_mode_config(mode)

                        def _on_stage(st: str, det: str) -> None:
                            if token.is_set():
                                _set_job("cancelling", "Cancelling", det, name, None, None, job_id=job_id)
                            else:
                                _set_job("running", st, det, name, None, None, job_id=job_id)

                        def _on_pid(pid: str) -> None:
                            with _JOB_LOCK:
                                if _ACTIVE_JOB_ID == job_id and _CURRENT_JOB.get("job_id") == job_id:
                                    _CURRENT_JOB["prompt_id"] = pid
                                if job_id in _JOBS:
                                    _JOBS[job_id]["prompt_id"] = pid

                        req = DesignRequest(
                            project_name=name,
                            description=desc,
                            quality_mode=mode,
                            size_mm=size_mm,
                            dimension_axis=dim_axis,
                            quality=cfg["gen_quality"],
                            references=refs_in,
                            reference_views=list(body.get("reference_views") or []),
                            slice_after=bool(body.get("slice_after", True)),
                            manufacturing_objective=objective,
                            manufacturing_objectives=str(body.get("manufacturing_objectives") or ""),
                            intended_use=str(body.get("intended_use") or ""),
                            purpose_kind=str(body.get("purpose_kind") or "auto"),
                            expected_loads=str(body.get("expected_loads") or ""),
                            load_direction=str(body.get("load_direction") or ""),
                            material=str(body.get("material") or "pla"),
                            nozzle_mm=float(body.get("nozzle_mm") or .4),
                            operating_temp_c=float(body["operating_temp_c"]) if body.get("operating_temp_c") is not None else None,
                            outdoor_exposure=bool(body.get("outdoor_exposure")),
                            impact_resistance=str(body.get("impact_resistance") or "standard"),
                            required_flexibility=str(body.get("required_flexibility") or "rigid"),
                            dimensional_accuracy=str(body.get("dimensional_accuracy") or "standard"),
                            surface_appearance=str(body.get("surface_appearance") or "standard"),
                            expected_lifespan=str(body.get("expected_lifespan") or "medium"),
                            fit_critical_measurements=dict(body.get("fit_critical_measurements") or {}),
                            functional_requirements=list(body.get("functional_requirements") or []),
                            material_preferences=list(body.get("material_preferences") or []),
                            color_preferences=list(body.get("color_preferences") or []),
                            use_loaded_only=bool(body.get("use_loaded_only")),
                            hardware_changes_acceptable=bool(body.get("hardware_changes_acceptable")),
                            support_policy=support_policy,
                            time_constraint_hours=float(body["time_constraint_hours"]) if body.get("time_constraint_hours") not in (None, "") else None,
                            material_limit_grams=float(body["material_limit_grams"]) if body.get("material_limit_grams") not in (None, "") else None,
                            known_dimensions_mm=dict(body.get("known_dimensions_mm") or {}),
                        )
                        res = execute_design_request(
                            req,
                            cancel_event=token,
                            on_stage=_on_stage,
                            on_prompt_id=_on_pid,
                        )
                        if token.state in {"cancelling", "cancelled"}:
                            token.mark_cancelled()
                            _set_job("cancelled", "Cancelled", "Generation was cancelled.", name, None, None, job_id=job_id)
                            return
                        if res.get("status") == "manufacturing_updated":
                            _set_job("completed", "Preparation updated", res.get("message", ""), name, None, None, job_id=job_id)
                            return
                        if res.get("status") == "manual_review_required":
                            if res.get("project"):
                                _pointer().write_text(str(Path(res["project"]).resolve()), encoding="utf-8")
                            note = ((res.get("generation") or {}).get("mesh") or {}).get("note") or "Visual inference is unavailable. Approve the geometry checksum to publish it."
                            _set_job(
                                "manual_review_required",
                                "Manual review required",
                                note,
                                name,
                                None,
                                None,
                                job_id=job_id,
                                extra={"manual_review": res.get("manual_review"), "manual_review_candidates": res.get("manual_review_candidates")},
                            )
                            return
                        if res.get("status") in {"manufacturing_failed", "constraints_unmet"}:
                            note = ((res.get("generation") or {}).get("mesh") or {}).get("note") or res.get("note") or "Manufacturing publication did not satisfy the requested constraints."
                            _set_job("failed", "Manufacturing not published", note, name, None, note, job_id=job_id)
                            return
                        if res.get("status") == "needs_cad_agent":
                            _set_job(
                                "needs_cad_agent",
                                "CAD design required",
                                res.get("message", "Use the Cursor agent to build this parametric CAD design."),
                                name,
                                None,
                                None,
                                job_id=job_id,
                                extra={"needs_cad_agent": True, "routing": res.get("routing")},
                            )
                            return
                        if res.get("status") in {"failed", "unsupported", "invalid", "needs_clarification"}:
                            gen = res.get("generation") or {}
                            mesh_info = gen.get("mesh") or {}
                            reason = mesh_info.get("note") or res.get("message") or "Validation or fidelity failed."
                            _set_job("failed", "Validation failed", reason, name, gen.get("prompt_id"), reason, job_id=job_id)
                            return
                        gen = res.get("generation") or {}
                        mesh_info = gen.get("mesh") or {}
                        if gen.get("readiness") == "VALIDATION_FAILED" or (
                            (res.get("routing") or {}).get("method") != "parametric_cad" and not mesh_info.get("published")
                        ):
                            reason = mesh_info.get("note") or gen.get("readiness_meaning") or "Validation or fidelity failed."
                            _set_job("failed", "Validation failed", reason, name, gen.get("prompt_id"), reason, job_id=job_id)
                            return
                        _pointer().parent.mkdir(parents=True, exist_ok=True)
                        _pointer().write_text(str(Path(res["project"]).resolve()), encoding="utf-8")
                        method_used = (res.get("routing") or {}).get("method", "design")
                        _set_job(
                            "completed",
                            "Design ready",
                            f"Created {name} ({method_used}).",
                            name,
                            gen.get("prompt_id"),
                            None,
                            job_id=job_id,
                            extra={"routing": res.get("routing")},
                        )
                    except Exception as exc:
                        if token.state in {"cancelling", "cancelled"} or token.is_set():
                            token.mark_cancelled()
                            _set_job("cancelled", "Cancelled", "Generation was cancelled.", name, None, None, job_id=job_id)
                        else:
                            token.mark_failed()
                            _set_job("failed", "Generation failed", str(exc), name, None, str(exc), job_id=job_id)

                threading.Thread(target=_bg, daemon=True).start()
                self._send_json(
                    {"started": True, "job_id": job_id, "project": name, "quality_mode": mode, "dimension_axis": dim_axis}
                )
                return

            if path == "/api/cancel":
                with _JOB_LOCK:
                    jid = _CURRENT_JOB.get("job_id")
                    tok = _JOB_TOKENS.get(jid) if jid else None
                    pid = _CURRENT_JOB.get("prompt_id")
                    proj = _CURRENT_JOB.get("project")
                    was_running = _CURRENT_JOB.get("state") in {"running", "cancelling"}
                    cancel_res = tok.cancel() if tok is not None else {"accepted": True, "state": "idle"}
                if not cancel_res.get("accepted", True):
                    self._send_json(
                        {
                            "cancelled": False,
                            "cancelling": False,
                            "interrupted_comfy": False,
                            "job_id": jid,
                            "state": cancel_res.get("state"),
                            "reason": cancel_res.get("reason"),
                        }
                    )
                    return
                interrupted = False
                if pid:
                    try:
                        from studio.comfy_client import ComfyClient

                        interrupted = ComfyClient().interrupt_if_current(pid)
                    except Exception:
                        pass
                if was_running:
                    _set_job(
                        "cancelling",
                        "Cancelling",
                        "Cancellation requested; waiting for active step to stop cleanly...",
                        proj,
                        pid,
                        None,
                        job_id=jid,
                    )
                self._send_json({"cancelled": True, "cancelling": was_running, "interrupted_comfy": interrupted, "job_id": jid})
                return

            project = active_project()
            if path == "/api/open-bambu":
                from studio.bambu import open_project
                from studio.manufacturing import open_prepared_with_recheck

                mode = str(body.get("mode") or "auto").lower()
                if mode not in {"auto", "geometry", "sliced"}:
                    mode = "auto"
                if mode == "geometry":
                    opened = open_project(project, mode=mode)
                    self._send_json({"opened": str(opened), "mode": mode, "note": "Bambu Studio opened. No print job was started."})
                    return
                checked = open_prepared_with_recheck(project, lambda item: open_project(item, mode=mode))
                self._send_json(checked, status=200 if checked.get("opened") else 409)
                return
            if path == "/api/slice":
                from studio.manufacturing import prepare_project, project_brief

                with _JOB_LOCK:
                    _ACTIVE_SLICES += 1
                try:
                    from studio.intent import normalize_manufacturing_objective

                    material = body.get("material")
                    brief = project_brief(project, material=material, nozzle_mm=body.get("nozzle_mm"),
                                          material_preferences=[material] if material else None,
                                          support_policy=body.get("support_policy"),
                                          use_loaded_only=body.get("use_loaded_only"))
                    if body.get("manufacturing_objective"):
                        brief.manufacturing_objective = normalize_manufacturing_objective(body["manufacturing_objective"])
                    if body.get("print_quantity") is not None:
                        qty = max(1, int(body["print_quantity"]))
                        brief.print_quantity = qty
                        brief.expected_production_quantity = qty
                        brief.expected_repeat_jobs = qty
                    if body.get("preparation_urgency"):
                        brief.preparation_urgency = str(body["preparation_urgency"])
                    if body.get("filament_cost_per_kg") is not None:
                        brief.filament_cost_per_kg = float(body["filament_cost_per_kg"])
                    rep = prepare_project(project, brief, layer_height_mm=body.get("layer_height"),
                                          nozzle_mm=body.get("nozzle_mm"), supports=body.get("supports"),
                                          manufacturing_engine=body.get("manufacturing_engine"),
                                          manufacturing_effort=body.get("manufacturing_effort"),
                                          max_trials=body.get("max_trials"), max_seconds=body.get("max_seconds"))
                    self._send_json(rep)
                finally:
                    with _JOB_LOCK:
                        _ACTIVE_SLICES = max(0, _ACTIVE_SLICES - 1)
                return
            if path == "/api/select-candidate":
                from studio.candidates import publish_candidate

                cid = str(body.get("candidate_id", ""))
                from studio.manufacturing import prepare_project, project_brief
                from studio.slicer import _publish_slice_result

                root = (project / "candidates").resolve()
                folder = (root / cid).resolve()
                if not cid or folder.parent != root:
                    raise ValueError("Invalid candidate.")
                rec = json.loads((folder / "candidate.json").read_text(encoding="utf8"))
                source = (folder / "candidate.stl").resolve()
                if source.parent != folder or file_sha256(source) != body.get("approved_sha256"):
                    raise ValueError("Candidate cannot be published without approval of its current geometry checksum.")
                brief = project_brief(project)
                trial = prepare_project(project, brief, artifact_path=source) if rec.get("slice_after", True) else None
                res = publish_candidate(
                    project,
                    cid,
                    allow_review=bool(body.get("allow_review", False)),
                    approved_sha256=body.get("approved_sha256"),
                    manual_visual_sha=body.get("manual_visual_sha"),
                    manual_requirements_sha=body.get("manual_requirements_sha"),
                    approved_dimension_revision=bool(body.get("approved_dimension_revision", False)),
                    dimension_revision_reason=body.get("dimension_revision_reason"),
                )
                if trial:
                    res["slice"] = _publish_slice_result(
                        project, Path(trial["sliced_3mf"]), trial, artifact_sha=trial["artifact_sha256"],
                        settings_fp=trial["settings_fingerprint"], check_published_sha=True)
                self._send_json(res)
                return
            if path == "/api/revise":
                from studio.intent import parse_revision_instruction
                from studio.manifest import read_manifest
                from studio.meshops import import_and_prepare
                from studio.orchestrator import apply_cad_parameter_revision

                with _JOB_LOCK:
                    if _CURRENT_JOB["state"] in {"running", "cancelling", "committing", "publishing"}:
                        self._send_json({"error": "Cannot apply a revision while a generation or publication job is active."}, status=409)
                        return

                instruction = str(body.get("instruction") or "").strip()
                if not instruction:
                    self._send_json({"error": "Please enter a revision instruction."}, status=400)
                    return
                man = read_manifest(project)
                ptype = str(man.get("project_type") or ("cad" if (project / "src" / "design.py").is_file() else "generative"))
                current_dims = man.get("published_dimensions_mm") or {}
                default_axis = str(man.get("dimension_axis") or "height")
                parsed = parse_revision_instruction(
                    instruction,
                    current_dims=current_dims,
                    default_axis=default_axis,
                    project_type=ptype,
                )
                cls = parsed["classification"]
                if parsed.get("needs_clarification"):
                    self._send_json(
                        {
                            "status": "needs_clarification",
                            "classification": cls,
                            "parsed": parsed,
                            "interpretation": parsed.get("interpretation"),
                            "message": parsed.get("clarification_question"),
                        }
                    )
                    return
                if not parsed.get("valid", True):
                    self._send_json({"error": parsed.get("validation_error") or "Invalid revision dimension."}, status=400)
                    return

                if cls["kind"] == "manufacturing_change":
                    from studio.manufacturing import project_brief, prepare_project
                    from studio.intent import normalize_support_policy
                    brief = project_brief(project)
                    brief.revision_instructions = instruction
                    low = instruction.lower()
                    if "support" in low:
                        brief.support_policy = normalize_support_policy(None, low)
                    for mat in ("pla", "petg", "abs", "asa"):
                        if re.search(rf"\b{mat}\b", low):
                            brief.material = mat
                            brief.material_preferences = [mat]
                    self._send_json({"status":"manufacturing_updated", "geometry_regenerated":False,
                                     "slice":prepare_project(project, brief)})
                    return
                if ptype in {"generative", "mesh"} and parsed.get("is_whole_object_scale") and parsed.get("target_mm") is not None:
                    src_rel = man.get("published_input") or man.get("manufacturing_artifact")
                    if src_rel and (project / src_rel).is_file():
                        axis = "length" if parsed.get("axis") == "length" else str(man.get("dimension_axis") or "height")
                        from studio.manufacturing import prepare_project
                        prep = import_and_prepare(
                            (project / src_rel).resolve(),
                            project,
                            height_mm=float(parsed["target_mm"]),
                            dimension_axis=axis,
                            allow_review_publish=False,
                        )
                        self._send_json(
                            {
                                "status": "completed",
                                "classification": cls,
                                "parsed": parsed,
                                "interpretation": parsed.get("interpretation"),
                                "result": prep,
                                "slice": prepare_project(project) if prep.get("published") else None,
                            }
                        )
                        return

                if ptype in {"cad","parametric"} and parsed.get("is_whole_object_scale") and parsed.get("target_mm") is not None:
                    cad_res = apply_cad_parameter_revision(project, instruction)
                    if cad_res.get("published"):
                        from studio.manufacturing import prepare_project
                        cad_res["slice"] = prepare_project(project)
                    cad_res["classification"] = cls
                    cad_res["interpretation"] = parsed.get("interpretation")
                    self._send_json(cad_res)
                    return

                self._send_json(
                    {
                        "status": "needs_cad_agent",
                        "classification": cls,
                        "parsed": parsed,
                        "interpretation": parsed.get("interpretation"),
                        "message": f"Revision classified as '{cls['kind']}' ({cls['reason']}). Ask the Cursor agent to apply this change while preserving unchanged features.",
                    }
                )
                return

            if path == "/api/parameters/preview":
                from studio.parameters import preview_parameter_overrides

                updates = body.get("updates") if isinstance(body.get("updates"), dict) else {}
                reset = body.get("reset") if isinstance(body.get("reset"), list) else ()
                quality = str(body.get("quality") or "draft")
                res = preview_parameter_overrides(project, updates, reset=reset, quality=quality)
                if res.get("status") != "preview":
                    res.setdefault("error", res.get("message") or "Parameter preview failed.")
                    self._send_json(res, status=400)
                    return
                stamp = int(time.time() * 1000)
                res["preview_models"] = [
                    {"name": name, "stl": f"/preview-models/{Path(p).name}?t={stamp}"}
                    for name, p in (res.get("stl") or {}).items()
                ]
                self._send_json(res)
                return

            if path == "/api/parameters/apply":
                from studio.parameters import commit_parameter_overrides

                updates = body.get("updates") if isinstance(body.get("updates"), dict) else {}
                reset = body.get("reset") if isinstance(body.get("reset"), list) else ()
                quality = str(body.get("quality") or "draft")
                replace = bool(body.get("replace"))
                res = commit_parameter_overrides(
                    project,
                    updates,
                    reset=reset,
                    quality=quality,
                    replace=replace,
                )
                if res.get("status") != "completed":
                    res.setdefault("error", res.get("message") or "Parameter apply failed.")
                    self._send_json(res, status=400)
                    return
                if quality in {"balanced", "final", "maximum"}:
                    from studio.manufacturing import prepare_project
                    res["slice"] = prepare_project(project)
                res["state"] = _project_state(project)
                self._send_json(res)
                return

            if path == "/api/restore-revision":
                from studio.revisions import restore_revision

                rev = str(body.get("revision") or "").strip()
                if not rev:
                    self._send_json({"error": "revision is required."}, status=400)
                    return
                restored_from = restore_revision(project, rev)
                self._send_json({"restored": True, "revision": rev, "from": str(restored_from), "state": _project_state(project)})
                return

            if path == "/api/print-outcome":
                from studio.outcomes import record_print_outcome

                rec = record_print_outcome(
                    project,
                    actual_duration_min=float(body["actual_duration_min"]) if body.get("actual_duration_min") is not None else None,
                    surface_quality=body.get("surface_quality") or None,
                    fragile_features=body.get("fragile_features") or None,
                    support_removal=body.get("support_removal") or None,
                    fit_accuracy=body.get("fit_accuracy") or None,
                    assembly_difficulty=body.get("assembly_difficulty") or None,
                    material_behavior=body.get("material_behavior") or None,
                    unexpected_failures=body.get("unexpected_failures") or None,
                    notes=str(body.get("notes") or ""),
                    material=body.get("material") or None,
                    nozzle_mm=body.get("nozzle_mm"),
                    filament_variant=body.get("filament_variant") or None,
                    geometry_revision=body.get("geometry_revision") or None,
                    geometry_checksum=body.get("geometry_checksum") or None,
                    slice_artifact_checksum=body.get("slice_artifact_checksum") or None,
                    configuration_fingerprint=body.get("configuration_fingerprint") or None,
                    status=body.get("status") or None,
                )
                self._send_json({"recorded": True, "outcome": rec})
                return

            if path == "/api/printer/config":
                from studio.printer_intelligence import load_printer_config, save_printer_config

                cfg = load_printer_config()
                if "build_plate" in body and body["build_plate"]:
                    cfg["build_plate"] = {
                        "selected": str(body["build_plate"]),
                        "reported": (cfg.get("build_plate") or {}).get("reported"),
                        "provenance": "manually_configured",
                        "requires_user_selection": False,
                    }
                if "preferences" in body and isinstance(body["preferences"], dict):
                    prefs = dict(cfg.get("preferences") or {})
                    prefs.update(body["preferences"])
                    cfg["preferences"] = prefs
                if "nozzles" in body and isinstance(body["nozzles"], dict):
                    nozzles = dict(cfg.get("nozzles") or {})
                    for side in ("left", "right"):
                        if isinstance(body["nozzles"].get(side), dict):
                            entry = dict(nozzles.get(side) or {})
                            entry.update(body["nozzles"][side])
                            entry["provenance"] = "manually_configured"
                            nozzles[side] = entry
                    cfg["nozzles"] = nozzles
                saved = save_printer_config(cfg)
                self._send_json({"saved": True, "printer": saved})
                return

            if path == "/api/printer/sync":
                from studio.printer_intelligence import fetch_printer_telemetry, load_printer_config, normalize_h2d_telemetry, save_printer_config

                current = load_printer_config()
                if body.get("source") in {"direct_mqtt", "home_assistant", "fixture", "manual"}:
                    current["telemetry_source"] = body["source"]
                if body.get("fixture_path"):
                    current["fixture_path"] = str(body["fixture_path"])
                if body.get("telemetry") or (isinstance(body.get("print"), dict)):
                    payload = body.get("telemetry") if isinstance(body.get("telemetry"), dict) else body
                    cfg = normalize_h2d_telemetry(payload, manual_config=current)
                    cfg["connection_class"] = "submitted"
                    cfg["connection_verified"] = False
                else:
                    cfg = fetch_printer_telemetry(current)
                saved = save_printer_config(cfg)
                public = {key: value for key, value in saved.items() if "access_code" not in key and "token" not in key and "password" not in key}
                self._send_json({"synced": True, "printer": public, "connection_verified": bool(public.get("connection_verified"))})
                return

            if path == "/api/optimization/cancel":
                from studio.optimizer.journal import request_cancel

                self._send_json({"cancelled": True, "path": str(request_cancel(project))})
                return

            if path == "/api/printer/plan":
                from studio.manufacturing import project_brief
                from studio.intent import DesignBrief

                changes = {k:v for k,v in body.items() if k in DesignBrief.__dataclass_fields__}
                brief = project_brief(project, **changes)
                brief.manufacturing_objective = body.get("objective") or brief.manufacturing_objective
                from studio.manufacturing import prepare_design_manufacturing
                from studio.planner import optimize_slicing_configurations
                plan = prepare_design_manufacturing(brief, project, persist=False)
                slicing = optimize_slicing_configurations(project, brief, plan=plan)
                self._send_json({"plan": plan, "slicing": slicing})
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
