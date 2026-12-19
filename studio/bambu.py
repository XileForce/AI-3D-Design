"""Find Bambu Studio and open a model. This never sends a print."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from studio.paths import printer_dir, workspace_root
from studio.readiness import OPENABLE, meaning

HOST_NOTE = "Bambu Studio is launched on this computer only. No print job is sent."


def _registry_candidates() -> list[tuple[Path, str]]:
    found: list[tuple[Path, str]] = []
    if sys.platform != "win32":
        return found
    try:
        import winreg
    except ImportError:
        return found
    roots = (
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
    )
    for hive, path in roots:
        try:
            root = winreg.OpenKey(hive, path)
        except OSError:
            continue
        try:
            count = winreg.QueryInfoKey(root)[0]
            for index in range(count):
                try:
                    sub = winreg.OpenKey(root, winreg.EnumKey(root, index))
                    name, _ = winreg.QueryValueEx(sub, "DisplayName")
                except OSError:
                    continue
                if "Bambu Studio" not in str(name):
                    continue
                try:
                    location, _ = winreg.QueryValueEx(sub, "InstallLocation")
                except OSError:
                    location = ""
                try:
                    version, _ = winreg.QueryValueEx(sub, "DisplayVersion")
                except OSError:
                    version = ""
                if location:
                    exe = Path(location) / "bambu-studio.exe"
                    found.append((exe, str(version)))
        finally:
            winreg.CloseKey(root)
    return found


def _configured_path() -> Path | None:
    override = os.environ.get("BAMBU_STUDIO_EXE")
    if override:
        return Path(override)
    local = printer_dir() / "local.json"
    if local.is_file():
        try:
            data = json.loads(local.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None
        raw = data.get("bambu_studio")
        if raw:
            return Path(raw)
    return None


def discover_studio(*, allow_fallback: bool | None = None) -> dict[str, str | None]:
    """Locate the installed Bambu Studio executable and its version string.

    An explicitly configured executable (``BAMBU_STUDIO_EXE`` or
    ``printer/local.json``) is authoritative: when it is missing the search
    does not silently fall back to another installation, because the executable
    identity is part of qualification evidence. Fallback to default install
    locations and registry discovery applies only when nothing was configured.
    ``allow_fallback=False`` (or env ``BAMBU_STUDIO_DISABLE_FALLBACK``) is an
    explicit isolation policy that disables default/registry discovery even
    when nothing is configured.
    """
    if allow_fallback is None:
        allow_fallback = os.environ.get("BAMBU_STUDIO_DISABLE_FALLBACK", "").strip().lower() not in {"1", "true", "yes", "on"}
    candidates: list[Path] = []
    configured = _configured_path()
    version = ""
    if configured is not None:
        candidates.append(configured)
    elif allow_fallback:
        candidates.append(Path(r"C:\Program Files\Bambu Studio\bambu-studio.exe"))
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            candidates.append(Path(local_app) / "Programs" / "Bambu Studio" / "bambu-studio.exe")
        for exe, registry_version in _registry_candidates():
            candidates.append(exe)
            if registry_version and not version:
                version = registry_version
    seen: set[str] = set()
    for candidate in candidates:
        key = str(candidate).lower()
        if key in seen:
            continue
        seen.add(key)
        if candidate.is_file():
            file_version = _file_version(candidate)
            return {
                "executable": str(candidate),
                "version": file_version or version or None,
                "source": "configured" if configured and candidate == configured else "discovered",
            }
    return {"executable": None, "version": version or None, "source": None}


def _file_version(path: Path) -> str | None:
    version_file = path.parent / "version.txt"
    if version_file.is_file():
        text = version_file.read_text(encoding="utf-8", errors="replace").strip()
        if text:
            return text.splitlines()[0]
    # The Windows file-version resource. Avoid interpolating the path into a shell string.
    try:
        completed = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "(Get-Item -LiteralPath $env:STUDIO_EXE_CHECK).VersionInfo.FileVersion",
            ],
            env={**os.environ, "STUDIO_EXE_CHECK": str(path)},
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    text = completed.stdout.strip()
    return text or None


def studio_executable() -> Path | None:
    found = discover_studio().get("executable")
    if found:
        return Path(found)
    return None


def _published_state(project: Path) -> tuple[str | None, bool]:
    manifest_path = project / "project.json"
    if not manifest_path.is_file():
        report = project / "reports" / "validation.json"
        if not report.is_file():
            return None, True
        data = json.loads(report.read_text(encoding="utf-8"))
        return data.get("readiness"), False
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    return data.get("published_readiness"), bool(data.get("stale"))


def open_model(path: Path) -> Path:
    """Launch Bambu Studio on one file. Does not slice and does not print."""
    exe = studio_executable()
    if exe is None:
        raise FileNotFoundError(
            "Bambu Studio was not found. Install it, or set BAMBU_STUDIO_EXE, "
            "or set bambu_studio in printer/local.json."
        )
    model = path.resolve()
    if not model.is_file():
        raise FileNotFoundError(f"Model file does not exist: {model}")
    if model.suffix.lower() not in {".3mf", ".stl", ".step", ".stp"}:
        raise ValueError(f"Bambu Studio open expects 3MF, STL, or STEP. Got {model.suffix}.")
    workspace = workspace_root().resolve()
    try:
        model.relative_to(workspace)
    except ValueError as exc:
        raise ValueError(f"Refusing to open a file outside the workspace: {model}") from exc
    subprocess.Popen([str(exe), str(model)])
    return model


def open_project(project: Path, *, diagnostic: bool = False, mode: str = "auto") -> Path:
    """Open the manufacturing file named by the current manifest.

    Readiness and staleness are recomputed. A saved stale flag is not trusted.
    A diagnostic open names the exact file and still does not print.
    """
    from studio.manifest import open_decision

    decision = open_decision(project, mode=mode)
    path = decision["path"]
    if path is None or not path.is_file():
        raise FileNotFoundError(
            "No manufacturing file is recorded for this project. Build or import one first."
        )
    if not decision["allowed"] and not diagnostic:
        raise PermissionError(
            f"Not opening Bambu Studio. File {decision['relative']} is {decision['published_readiness'] or 'unpublished'}. "
            f"{decision['detail']} Rebuild, or pass --diagnostic to inspect this file. Nothing is sent to the printer."
        )
    if diagnostic and not decision["allowed"]:
        print(
            f"DIAGNOSTIC OPEN of {decision['relative']}. "
            f"Latest attempt {decision['latest_revision'] or 'unknown'} is {decision['latest_readiness'] or 'unknown'}. "
            f"Published revision {decision['published_revision'] or 'none'}. {decision['detail']} "
            "Bambu Studio will show this file for inspection. No print will be started."
        )
        print(HOST_NOTE)
    return open_model(path)
