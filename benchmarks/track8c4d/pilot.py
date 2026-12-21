"""Small real-slicer pilot on newly generated geometry. Never starts a print."""
from __future__ import annotations

import hashlib
import time
from pathlib import Path
from typing import Any

import numpy as np
import trimesh

from benchmarks.track8c4b.campaign import SliceCache, baseline_config, brief_for
from benchmarks.track8c4d.policy import execute_three_candidate
from studio.optimizer.compiler import compile_configuration
from studio.slicer import slice_artifact

ROOT = Path(__file__).resolve().parents[2]


def _write_box(path: Path, extents: tuple[float, float, float]) -> str:
    mesh = trimesh.creation.box(extents=extents)
    path.parent.mkdir(parents=True, exist_ok=True)
    mesh.export(path)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def execute_pilot(run_id: str, *, work: Path) -> dict[str, Any]:
    geom_dir = work / "geometry"
    families = {
        "pilot_box_short": (30.0, 20.0, 8.0),
        "pilot_box_long": (40.0, 24.0, 60.0),
        "pilot_bracket": (36.0, 18.0, 22.0),
        "pilot_overhang_control": (28.0, 16.0, 14.0),
        "pilot_plaque": (50.0, 30.0, 4.0),
        "pilot_cylinder": (22.0, 22.0, 35.0),
    }
    cache = SliceCache(work / "cache")
    cases = []
    t0 = time.perf_counter()
    for name, extents in families.items():
        stl = geom_dir / f"{name}.stl"
        digest = _write_box(stl, extents)
        for material in ("pla", "petg"):
            case = {
                "id": f"{name}:{material}:pilot",
                "fixture": name,
                "material": material,
                "profile": "Bambu PLA Basic" if material == "pla" else "Generic PETG",
                "policy": "automatic",
                "geometry_reference": str(stl),
                "geometry_sha256": digest,
            }
            observations = {}
            for pattern in ("gyroid", "cubic", "grid"):
                compiled = compile_configuration(baseline_config(case), {"infill_pattern": pattern, "layer_height_mm": 0.20, "wall_loops": 3, "infill_density_pct": 15})
                compiled["filament_variant"] = case["profile"]
                observed = cache.evaluate(case, compiled)
                observations[pattern] = {
                    "status": observed.get("status"),
                    "duration_s": observed.get("duration_s"),
                    "elapsed_s": observed.get("elapsed_s"),
                    "cache_hit": observed.get("cache_hit"),
                    "fingerprint": compiled.get("configuration_fingerprint"),
                }
            decision = execute_three_candidate(observations)
            baseline = observations["gyroid"]
            selected = decision.get("selected") or {}
            cases.append({
                "case_id": case["id"],
                "geometry_sha256": digest,
                "material": material,
                "baseline_duration_s": baseline.get("duration_s"),
                "three_candidate": decision,
                "gross_seconds_saved": None if baseline.get("duration_s") is None or selected.get("duration_s") is None else float(baseline["duration_s"]) - float(selected["duration_s"]),
                "fourth_option_used": False,
            })
    return {
        "run_id": run_id,
        "status": "COMPLETED",
        "backend": "REAL_BAMBU_STUDIO",
        "cases": cases,
        "wall_s": time.perf_counter() - t0,
        "print_job_started": False,
        "physical_evidence": False,
        "production_engine": "track6c",
        "fourth_option_default": False,
    }
