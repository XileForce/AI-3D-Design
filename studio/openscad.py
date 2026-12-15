"""Optional OpenSCAD runner.

build123d is the primary modeler. OpenSCAD is available when a design is a
simple constructive-solid script and the OpenSCAD executable is installed.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


def find_openscad() -> Path | None:
    found = shutil.which("openscad")
    if found:
        return Path(found)
    candidates = [
        Path(r"C:\Program Files\OpenSCAD\openscad.exe"),
        Path(r"C:\Program Files\OpenSCAD (Nightly)\openscad.exe"),
        Path.home() / "scoop" / "apps" / "openscad" / "current" / "openscad.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def export_stl(source: Path, destination: Path) -> None:
    executable = find_openscad()
    if executable is None:
        raise FileNotFoundError(
            "OpenSCAD is not installed. The workspace still models with build123d. "
            "Install OpenSCAD from https://openscad.org/ if you want this secondary engine."
        )
    destination.parent.mkdir(parents=True, exist_ok=True)
    completed = subprocess.run(
        [str(executable), "-o", str(destination), "--export-format", "binstl", str(source)],
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0 or not destination.is_file():
        detail = (completed.stderr or completed.stdout or "").strip()
        raise RuntimeError(f"OpenSCAD failed for {source.name}. {detail}")
