"""Source, environment, and backend fingerprinting including dirty working trees."""

from __future__ import annotations

import hashlib
import json
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_json(obj: Any) -> str:
    return sha256_bytes(json.dumps(obj, sort_keys=True, default=str).encode("utf-8"))


def git_revision(repo_root: Path | None = None) -> str:
    cwd = str(repo_root or Path.cwd())
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=cwd, capture_output=True, text=True, timeout=5, check=False
        )
        return out.stdout.strip() if out.returncode == 0 else "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def git_dirty_files(repo_root: Path | None = None) -> list[str]:
    cwd = str(repo_root or Path.cwd())
    try:
        out = subprocess.run(
            ["git", "status", "--porcelain"], cwd=cwd, capture_output=True, text=True, timeout=5, check=False
        )
        if out.returncode != 0:
            return []
        return [line[3:].strip() for line in out.stdout.splitlines() if len(line) > 3]
    except (OSError, subprocess.SubprocessError):
        return []


def fingerprint_sources(paths: list[Path], *, repo_root: Path | None = None) -> str:
    """Compute a reproducible hash over executable source files + dirty status."""
    h = hashlib.sha256()
    rev = git_revision(repo_root)
    h.update(f"rev:{rev}\n".encode("utf-8"))
    for p in sorted(paths, key=lambda x: str(x)):
        if p.is_file():
            digest = sha256_file(p)
            h.update(f"file:{p.name}:{digest}\n".encode("utf-8"))
        elif p.is_dir():
            for child in sorted(p.rglob("*.py")):
                digest = sha256_file(child)
                h.update(f"file:{child.relative_to(p)}:{digest}\n".encode("utf-8"))
    return h.hexdigest()


def environment_fingerprint() -> str:
    return sha256_json({
        "python": sys.version,
        "platform": platform.platform(),
        "executable": sys.executable,
    })


def backend_fingerprint(exe_path: Path | None = None, *, version: str | None = None) -> str:
    info: dict[str, Any] = {"version": version or "none", "exe_sha256": None}
    if exe_path and exe_path.is_file():
        st = exe_path.stat()
        info["exe_size"] = st.st_size
        info["exe_mtime"] = int(st.st_mtime)
        # Hashing the full 200MB Bambu Studio exe is slow; size+mtime+version+first 1MB is fast & deterministic
        h = hashlib.sha256()
        with exe_path.open("rb") as fh:
            h.update(fh.read(1 << 20))
        info["exe_head_sha256"] = h.hexdigest()
    return sha256_json(info)
