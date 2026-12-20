"""Track 8C.4 preflight. Real mode never silently falls back to simulation."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from studio.bambu import discover_studio, studio_executable
from studio.optimizer.flags import HISTORICAL_INFLUENCE_DEFAULT, PRODUCTION_ENGINE

ROOT = Path(__file__).resolve().parents[2]


def classify_backend(backend: str) -> dict[str, Any]:
    backend = str(backend or "SIMULATED").upper()
    if backend not in {"SIMULATED", "REAL_BAMBU_STUDIO"}:
        raise ValueError(f"unknown backend: {backend}")
    discovered = discover_studio()
    exe = studio_executable()
    present = bool(exe and Path(exe).is_file())
    _ = discovered
    if backend == "REAL_BAMBU_STUDIO" and not present:
        return {
            "backend": backend,
            "bambu_studio_present": False,
            "executable": None,
            "classification": "DEPENDENCY_UNAVAILABLE",
            "real_slicing_available": False,
            "simulated_substitution": False,
            "physical_printer_required": False,
        }
    return {
        "backend": backend,
        "bambu_studio_present": present,
        "executable": None if exe is None else str(exe),
        "discovery": discovered,
        "classification": "READY" if (backend == "SIMULATED" or present) else "DEPENDENCY_UNAVAILABLE",
        "real_slicing_available": bool(backend == "REAL_BAMBU_STUDIO" and present),
        "simulated_substitution": False,
        "physical_printer_required": False,
        "production_engine": PRODUCTION_ENGINE,
        "historical_influence_default": HISTORICAL_INFLUENCE_DEFAULT,
    }


def run_preflight(backend: str) -> dict[str, Any]:
    deps = classify_backend(backend)
    return {
        "mode": "Preflight",
        "backend": deps["backend"],
        "dependencies": deps,
        "production_engine": PRODUCTION_ENGINE,
        "historical_influence": HISTORICAL_INFLUENCE_DEFAULT,
        "print_job_started": False,
        "status": deps["classification"],
    }
