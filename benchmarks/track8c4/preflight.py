"""Track 8C.4 preflight. Real mode never silently falls back to simulation."""
from __future__ import annotations

import hashlib
import shutil
import subprocess
from pathlib import Path
from typing import Any

from studio.bambu import discover_studio, studio_executable
from studio.optimizer.flags import HISTORICAL_INFLUENCE_DEFAULT, PRODUCTION_ENGINE
from studio.slicer import bbl_system_dir, resolve_filament_preset

ROOT = Path(__file__).resolve().parents[2]
HISTORICAL_REVISION = "7f9213402ca1c98dddb3d78a9ceb285eb34ec211"
REQUIRED_PROFILES = (
    ("machine", "Bambu Lab H2D 0.4 nozzle.json"),
    ("filament", "Bambu PLA Basic @BBL H2D.json"),
    ("filament", "Generic PETG @BBL H2D.json"),
    ("filament", "Bambu PETG HF @BBL H2D 0.4 nozzle.json"),
    ("process", "0.20mm Standard @BBL H2D.json"),
    ("process", "0.24mm Standard @BBL H2D.json"),
    ("process", "0.16mm Balanced Quality @BBL H2D.json"),
)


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


def _sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inspect_workstation() -> dict[str, Any]:
    system = bbl_system_dir()
    profiles = []
    missing = []
    for subdir, name in REQUIRED_PROFILES:
        path = system / subdir / name
        row = {"subdir": subdir, "name": name, "present": path.is_file(), "sha256": _sha256(path)}
        profiles.append(row)
        if not path.is_file():
            missing.append(name)
    variants = {
        "pla": resolve_filament_preset("pla"),
        "generic_petg": resolve_filament_preset("petg", filament_variant="Generic PETG"),
        "petg_hf": resolve_filament_preset("petg_hf", filament_variant="Bambu PETG HF"),
        "missing_variant": resolve_filament_preset(
            "petg", filament_variant="Track 7E negative missing PETG variant"
        ),
    }
    revision = subprocess.run(
        ["git", "cat-file", "-t", HISTORICAL_REVISION],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    usage = shutil.disk_usage(ROOT)
    geometries = []
    missing_geometry = []
    hash_mismatch = []
    try:
        from benchmarks.track8c4.manifest import qualification_manifest
        manifest = qualification_manifest()
        seen = set()
        for population in ("smoke", "historical_engine_jobs", "f1_rejection_cases", "handle_regression_cases"):
            for case in manifest[population]["cases"]:
                ref = case.get("geometry_reference")
                if not ref or ref in seen:
                    continue
                seen.add(ref)
                path = ROOT / ref
                actual = _sha256(path)
                expected = case.get("geometry_sha256")
                geometries.append({"path": ref, "present": path.is_file(), "sha256": actual, "expected": expected})
                if not path.is_file():
                    missing_geometry.append(ref)
                elif expected and actual != expected:
                    hash_mismatch.append(ref)
    except Exception as exc:
        geometries.append({"error": f"{type(exc).__name__}: {exc}"})
    return {
        "profiles": profiles,
        "missing_profiles": missing,
        "filament_resolution": variants,
        "historical_revision": HISTORICAL_REVISION,
        "historical_revision_present": revision.returncode == 0 and revision.stdout.strip() == "commit",
        "disk_free_gb": round(usage.free / (1024 ** 3), 2),
        "geometry_count": len([row for row in geometries if row.get("path")]),
        "missing_geometry": missing_geometry,
        "geometry_hash_mismatch": hash_mismatch,
        "geometries": geometries,
    }


def run_preflight(backend: str) -> dict[str, Any]:
    deps = classify_backend(backend)
    workstation = inspect_workstation()
    status = deps["classification"]
    blockers = []
    if backend.upper() in {"REAL", "REAL_BAMBU_STUDIO"}:
        if workstation["missing_profiles"]:
            blockers.append("missing_h2d_profiles")
        if not workstation["historical_revision_present"]:
            blockers.append("historical_revision_missing")
        if workstation["missing_geometry"]:
            blockers.append("missing_geometry")
        if workstation["geometry_hash_mismatch"]:
            blockers.append("geometry_hash_mismatch")
        if workstation["disk_free_gb"] < 5:
            blockers.append("insufficient_disk")
        if blockers and status == "READY":
            status = "BLOCKED_DEPENDENCY"
    return {
        "mode": "Preflight",
        "backend": deps["backend"],
        "dependencies": deps,
        "workstation": workstation,
        "blockers": blockers,
        "production_engine": PRODUCTION_ENGINE,
        "historical_influence": HISTORICAL_INFLUENCE_DEFAULT,
        "print_job_started": False,
        "status": status,
    }
