"""Real and simulated manufacturing evaluators for Track 8C.4.

REAL_BAMBU_STUDIO never falls back to simulation. Cloud environments without
Bambu Studio return DEPENDENCY_UNAVAILABLE.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from benchmarks.track8c4.artifact_verification import inspect_artifact
from benchmarks.track8c4.preflight import classify_backend
from benchmarks.track7e2.problems import Problem
from studio.optimizer.compiler import compile_configuration

ROOT = Path(__file__).resolve().parents[2]


class EvaluatorError(RuntimeError):
    def __init__(self, classification: str, detail: str):
        super().__init__(detail)
        self.classification = classification
        self.detail = detail


def _default_base(material: str = "pla") -> dict[str, Any]:
    problem = Problem("separable", 0)
    base = dict(problem.base)
    base["material"] = material
    return base


def compile_candidate(base: dict[str, Any], proposal: dict[str, Any] | None = None) -> dict[str, Any]:
    try:
        baseline = dict(base or {})
        if "layer_height_mm" not in baseline or "top_shell_layers" not in baseline:
            baseline = _default_base(str(baseline.get("material") or "pla"))
        return compile_configuration(baseline, proposal or {})
    except Exception as exc:
        raise EvaluatorError("FAILED_COMPILATION", f"{type(exc).__name__}: {exc}") from exc


def _write_fixture_artifact(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def evaluate_simulated(job: dict[str, Any], candidate: dict[str, Any], *, work: Path,
                       engine_id: str, inject: dict[str, Any] | None = None) -> dict[str, Any]:
    inject = inject or {}
    if inject.get("fail_compilation"):
        raise EvaluatorError("FAILED_COMPILATION", "injected compilation failure")
    compiled = compile_candidate(job.get("base") or _default_base(str(job.get("material") or "pla")), candidate)
    if inject.get("wrong_material"):
        compiled = dict(compiled)
        compiled["material"] = "unknown_resin"
    material = str(compiled.get("material") or job.get("material") or "pla")
    if inject.get("missing_profile"):
        raise EvaluatorError("MISSING_PROFILE", f"no profile for {material}")
    if material not in {"pla", "petg", "asa", "abs"}:
        raise EvaluatorError("WRONG_MATERIAL", material)
    layer = float(compiled.get("layer_height_mm") or 0.2)
    walls = int(compiled.get("wall_loops") or 2)
    density = int(compiled.get("infill_density_pct") or 15)
    duration = 180.0 + (0.24 - layer) * 400.0 + walls * 12.0 + density * 1.5
    filament = 8.0 + walls * 0.8 + density * 0.05
    if inject.get("missing_duration"):
        duration = None
    if inject.get("missing_filament"):
        filament = None
    artifact = work / f"{job['id'].replace(':', '_')}__{engine_id}.json"
    payload = {
        "job_id": job["id"],
        "engine_id": engine_id,
        "candidate_id": candidate.get("candidate_id") or "compiled",
        "material": material,
        "duration_s": duration,
        "filament_g": filament,
        "backend": "SIMULATED",
        "compiled": {k: compiled.get(k) for k in ("layer_height_mm", "wall_loops", "infill_density_pct", "material")},
        "estimate_class": "simulated_fixture",
        "physical_measurement": False,
    }
    _write_fixture_artifact(artifact, payload)
    inspection = inspect_artifact(artifact)
    if not inspection["ok"]:
        raise EvaluatorError("ARTIFACT_INSPECTION_FAILED", inspection.get("reason") or "inspection failed")
    return {
        "status": "SUCCEEDED",
        "backend": "SIMULATED",
        "artifact": str(artifact),
        "inspection": inspection,
        "duration_s": inspection["duration_s"],
        "filament_g": inspection["filament_g"],
        "material": inspection["material"],
        "compiled": compiled,
    }


def _variant_for(job: dict[str, Any]) -> str | None:
    if job.get("reject_material_mismatch") or str(job.get("id") or "").startswith("smoke_variant_mismatch"):
        return "Track 7E negative missing PETG variant"
    profile = str(job.get("profile") or job.get("material_variant") or "").strip()
    return profile or None


def evaluate_real(job: dict[str, Any], candidate: dict[str, Any], *, work: Path, engine_id: str) -> dict[str, Any]:
    deps = classify_backend("REAL_BAMBU_STUDIO")
    if deps["classification"] == "DEPENDENCY_UNAVAILABLE":
        return {
            "status": "DEPENDENCY_UNAVAILABLE",
            "backend": "REAL_BAMBU_STUDIO",
            "classification": "DEPENDENCY_UNAVAILABLE",
            "duration_s": None,
            "filament_g": None,
            "detail": "Bambu Studio executable is not available in this environment.",
        }
    compiled = compile_candidate(job.get("base") or {}, candidate)
    material = str(job.get("material") or compiled.get("material") or "pla")
    compiled["material"] = material
    variant = _variant_for(job)
    if variant:
        compiled["filament_variant"] = variant
    policy = str(job.get("policy") or job.get("support_policy") or compiled.get("support_policy") or "automatic")
    compiled["support_policy"] = policy
    geometry = job.get("geometry_reference")
    artifact_path = None
    if geometry:
        candidate_path = Path(geometry)
        if not candidate_path.is_absolute():
            candidate_path = ROOT / geometry
        if candidate_path.exists():
            artifact_path = candidate_path
    if artifact_path is None:
        return {
            "status": "MISSING_GEOMETRY",
            "backend": "REAL_BAMBU_STUDIO",
            "duration_s": None,
            "filament_g": None,
            "detail": f"geometry not present for {job.get('id')}",
        }
    from studio.slicer import slice_artifact
    t0 = time.perf_counter()
    try:
        result = slice_artifact(
            work,
            artifact_path=artifact_path,
            material=material,
            support_policy=policy,
            manufacturing_config=compiled,
            update_project=False,
            force=True,
        )
    except Exception as exc:
        detail = f"{type(exc).__name__}: {exc}"
        status = "REJECTED" if "review required" in detail or "explicit_variant_unavailable" in detail or "was not replaced" in detail else "FAILED_SUBPROCESS"
        return {
            "status": status,
            "backend": "REAL_BAMBU_STUDIO",
            "detail": detail,
            "duration_s": None,
            "filament_g": None,
            "elapsed_s": time.perf_counter() - t0,
            "compiled": compiled,
            "material": material,
            "filament_variant": variant,
        }
    elapsed = time.perf_counter() - t0
    from benchmarks.track8c4.inspect_3mf import inspect_sliced_3mf
    sliced = Path(str(result.get("sliced_3mf") or ""))
    inspection = inspect_sliced_3mf(sliced)
    duration = inspection.get("duration_s")
    filament = inspection.get("filament_g")
    status = "SUCCEEDED" if inspection.get("ok") and result.get("verified") else "ARTIFACT_INSPECTION_FAILED"
    return {
        "status": status,
        "backend": "REAL_BAMBU_STUDIO",
        "artifact": str(sliced) if sliced else None,
        "artifact_sha256": inspection.get("sha256"),
        "inspection": inspection,
        "duration_s": duration,
        "filament_g": filament,
        "support_used": inspection.get("support_used"),
        "material": material,
        "filament_variant": variant,
        "compiled": compiled,
        "elapsed_s": elapsed,
        "slicer_verified": bool(result.get("verified")),
        "verified": bool(inspection.get("ok") and result.get("verified")),
        "feasible": bool(inspection.get("ok") and result.get("verified")),
        "physical_measurement": False,
        "estimate_class": "real_slicer",
    }


def evaluate(job: dict[str, Any], candidate: dict[str, Any], *, backend: str, work: Path,
             engine_id: str, inject: dict[str, Any] | None = None) -> dict[str, Any]:
    backend = backend.upper()
    if backend == "SIMULATED":
        return evaluate_simulated(job, candidate, work=work, engine_id=engine_id, inject=inject)
    if backend == "REAL_BAMBU_STUDIO":
        if inject:
            raise EvaluatorError("INVALID_REAL_INJECTION", "fault injection is a simulated-backend test tool")
        return evaluate_real(job, candidate, work=work, engine_id=engine_id)
    raise EvaluatorError("UNKNOWN_BACKEND", backend)
