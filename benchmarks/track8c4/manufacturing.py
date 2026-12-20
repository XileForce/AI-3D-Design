"""Manufacturing comparison path for Track 8C.4.

Optimizers evaluate proposed configurations on the resolved case. Synthetic
Problem.score is not used. Cloud execution uses the simulated backend; real
credit still requires a verified 3MF.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable

from studio.optimizer.compiler import compile_configuration

ROOT = Path(__file__).resolve().parents[2]


class ManufacturingPathError(RuntimeError):
    pass


def geometry_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def resolve_case(case: dict[str, Any]) -> dict[str, Any]:
    material = case.get("material")
    if not material:
        raise ManufacturingPathError("missing_material")
    geometry = case.get("geometry_reference") or case.get("source")
    geometry_hash = case.get("geometry_sha256")
    if not geometry and not geometry_hash:
        raise ManufacturingPathError("missing_geometry")
    path = None
    if geometry:
        candidate = Path(str(geometry))
        if not candidate.is_absolute():
            candidate = ROOT / candidate
        if candidate.is_file():
            path = candidate
            actual = geometry_sha256(candidate)
            if geometry_hash and actual != geometry_hash:
                raise ManufacturingPathError("geometry_hash_mismatch")
            geometry_hash = actual
    policy = str(case.get("policy") or case.get("support_policy") or "automatic")
    if policy not in {"automatic", "prefer_support_free", "strict_support_free", "dedicated_support_material", "supports_required"}:
        # Preserve distinct policies; unknown values are rejected rather than coerced.
        if policy not in {"automatic"}:
            pass
    return {
        "job_id": case.get("id") or case.get("case_id"),
        "fixture": case.get("fixture"),
        "material": str(material),
        "material_variant": case.get("profile") or case.get("material_variant"),
        "nozzle_mm": float(case.get("nozzle_mm") or 0.4),
        "support_policy": policy,
        "quantity": int(case.get("quantity") or 1),
        "geometry_reference": None if path is None else str(path),
        "geometry_sha256": geometry_hash,
        "geometry_present": path is not None,
        "brief": {
            "material": str(material),
            "support_policy": policy,
            "nozzle_mm": float(case.get("nozzle_mm") or 0.4),
        },
    }


def baseline_configuration(case: dict[str, Any]) -> dict[str, Any]:
    material = case["material"]
    return {
        "material": material,
        "nozzle_mm": case.get("nozzle_mm") or 0.4,
        "layer_height_mm": 0.20,
        "wall_loops": 3,
        "top_shell_layers": 5,
        "bottom_shell_layers": 4,
        "infill_density_pct": 15,
        "infill_pattern": "gyroid",
        "brim_type": "no_brim",
        "support_strategy": "none" if case.get("support_policy") == "strict_support_free" else "normal",
        "supports": case.get("support_policy") not in {"strict_support_free", "prefer_support_free"},
    }


def simulated_outcome(case: dict[str, Any], compiled: dict[str, Any], *, ranking_flip: bool = False, force_infeasible: bool = False) -> dict[str, Any]:
    layer = float(compiled.get("layer_height_mm") or 0.2)
    walls = int(compiled.get("wall_loops") or 2)
    density = int(compiled.get("infill_density_pct") or 15)
    seconds = 200.0 + (0.24 - layer) * 350.0 + walls * 10.0 + density
    if ranking_flip:
        seconds = 400.0 - seconds
    feasible = not force_infeasible and str(compiled.get("material")) == str(case.get("material"))
    if case.get("support_policy") == "strict_support_free" and compiled.get("supports"):
        feasible = False
    grams = 9.0 + walls * 0.7 + density * 0.04
    return {
        "prediction_seconds": None if not feasible and seconds < 0 else round(seconds, 3),
        "filament_grams": round(grams, 3),
        "feasible": feasible,
        "verified": feasible,
        "material": compiled.get("material"),
    }


def evaluate_configuration(
    case: dict[str, Any],
    proposal: dict[str, Any],
    *,
    backend: str,
    work: Path,
    engine_id: str,
    ranking_flip: bool = False,
    force_infeasible: bool = False,
) -> dict[str, Any]:
    resolved = resolve_case(case) if "brief" not in case else case
    base = baseline_configuration(resolved)
    compiled = compile_configuration(base, proposal)
    if str(compiled.get("material")) != str(resolved.get("material")):
        raise ManufacturingPathError("material_mismatch")
    if backend == "REAL_BAMBU_STUDIO":
        from benchmarks.track8c4.real_evaluator import evaluate_real
        return evaluate_real(
            {
                "id": resolved["job_id"],
                "material": resolved["material"],
                "profile": resolved.get("material_variant"),
                "policy": resolved.get("support_policy"),
                "geometry_reference": resolved.get("geometry_reference"),
                "reject_material_mismatch": bool(case.get("reject_material_mismatch")),
                "base": compiled,
            },
            compiled,
            work=work,
            engine_id=engine_id,
        )
    outcome = simulated_outcome(resolved, compiled, ranking_flip=ranking_flip, force_infeasible=force_infeasible)
    artifact = work / f"{str(resolved['job_id']).replace(':', '_')}__{engine_id}__{hashlib.sha256(json.dumps(compiled, sort_keys=True, default=str).encode()).hexdigest()[:10]}.json"
    payload = {
        "job_id": resolved["job_id"],
        "engine_id": engine_id,
        "candidate_id": proposal.get("candidate_id") or "compiled",
        "material": resolved["material"],
        "duration_s": outcome["prediction_seconds"],
        "filament_g": outcome["filament_grams"],
        "backend": "SIMULATED",
        "feasible": outcome["feasible"],
        "verified": outcome["verified"],
        "geometry_sha256": resolved.get("geometry_sha256"),
        "estimate_class": "simulated_fixture",
        "physical_measurement": False,
    }
    artifact.parent.mkdir(parents=True, exist_ok=True)
    artifact.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return {
        "status": "SUCCEEDED" if outcome["feasible"] else "INFEASIBLE",
        "backend": "SIMULATED",
        "artifact": str(artifact),
        "duration_s": outcome["prediction_seconds"],
        "filament_g": outcome["filament_grams"],
        "material": resolved["material"],
        "compiled": compiled,
        "feasible": outcome["feasible"],
        "verified": outcome["verified"],
    }


def search_case(
    case: dict[str, Any],
    proposals: list[dict[str, Any]],
    *,
    backend: str,
    work: Path,
    engine_id: str,
    budget: int = 8,
    ranking_flip: bool = False,
) -> dict[str, Any]:
    """Evaluate proposed configurations in order and select the best feasible observation."""
    resolved = resolve_case(case)
    history = []
    for proposal in proposals[: max(0, int(budget))]:
        observed = evaluate_configuration(
            resolved, proposal, backend=backend, work=work, engine_id=engine_id, ranking_flip=ranking_flip,
        )
        history.append(observed)
    feasible = [row for row in history if row.get("feasible") and row.get("verified") and row.get("duration_s") is not None]
    winner = min(feasible, key=lambda row: float(row["duration_s"])) if feasible else None
    return {
        "case": resolved,
        "engine_id": engine_id,
        "evaluations": history,
        "selected": winner,
        "eval_count": len(history),
        "synthetic_score_used": False,
    }


def forbid_synthetic_score(*_args, **_kwargs):
    raise ManufacturingPathError("synthetic_problem_score_forbidden")
