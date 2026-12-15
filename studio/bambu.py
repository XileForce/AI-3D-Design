"""Open a finished model in Bambu Studio. This never sends a print."""

from __future__ import annotations

import subprocess
from pathlib import Path


BAMBU_STUDIO = Path(r"C:\Program Files\Bambu Studio\bambu-studio.exe")


def studio_executable() -> Path | None:
    if BAMBU_STUDIO.is_file():
        return BAMBU_STUDIO
    return None


def open_model(path: Path) -> Path:
    exe = studio_executable()
    if exe is None:
        raise FileNotFoundError(
            "Bambu Studio was not found at C:\\Program Files\\Bambu Studio\\bambu-studio.exe."
        )
    model = path.resolve()
    if not model.is_file():
        raise FileNotFoundError(f"Model file does not exist: {model}")
    if model.suffix.lower() not in {".3mf", ".stl", ".step", ".stp"}:
        raise ValueError(f"Bambu Studio open expects 3MF, STL, or STEP. Got {model.suffix}.")
    subprocess.Popen([str(exe), str(model)])
    return model
