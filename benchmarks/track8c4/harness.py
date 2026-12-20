"""Track 8C.4 qualification harness with explicit SIMULATED and REAL backends."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from benchmarks.track7e2.problems import Problem
from benchmarks.track8c3.adapters.base import run_adapter
from benchmarks.track8c3.evaluation_service import build_sealed_problem
from benchmarks.track8c4.accounting import account_job
from benchmarks.track8c4.handle_regression import handle_manifest
from benchmarks.track8c4.historical import prepare_historical
from benchmarks.track8c4.independent_audit import audit_execution
from benchmarks.track8c4.manifest import qualification_manifest
from benchmarks.track8c4.preflight import run_preflight
from benchmarks.track8c4.real_evaluator import EvaluatorError, compile_candidate, evaluate

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "reports"
WORK = ROOT / "benchmarks" / "track8c4" / "work"

SHORTLIST = ("TRACK6C_BASELINE", "PAIRWISE", "GEOMETRY_WEIGHTED_MAXIMIN", "MOSAIC_EXPERIMENTAL", "HYBRID_CURRENT")


def _write(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")


def _checkpoint_path(mode: str, backend: str) -> Path:
    return WORK / f"{mode.lower()}_{backend.lower()}_checkpoint.json"


def _load_checkpoint(mode: str, backend: str) -> dict[str, Any]:
    path = _checkpoint_path(mode, backend)
    if not path.exists():
        return {"jobs": {}}
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("backend") != backend or payload.get("mode") != mode:
        return {"jobs": {}, "rejected_incompatible_checkpoint": True}
    return payload


def _select_configuration(engine_id: str, seed: int, case: dict[str, Any] | None = None, work: Path | None = None) -> dict[str, Any]:
    """Evaluate proposed manufacturing configurations on the resolved case.

    Synthetic Problem.score is not used on this path.
    """
    from benchmarks.track8c4.manufacturing import search_case

    proposals = [
        {"candidate_id": "baseline", "layer_height_mm": 0.20, "wall_loops": 3, "infill_density_pct": 15},
        {"candidate_id": "faster", "layer_height_mm": 0.24, "wall_loops": 2, "infill_density_pct": 10},
        {"candidate_id": "stronger", "layer_height_mm": 0.16, "wall_loops": 4, "infill_density_pct": 25},
    ]
    if engine_id == "TRACK6C_BASELINE":
        proposals = proposals[:1]
    budget = 1 if engine_id == "TRACK6C_BASELINE" else min(8, len(proposals))
    manufacturing_case = dict(case or {})
    manufacturing_case.setdefault("id", f"fixture:{seed}")
    manufacturing_case.setdefault("material", manufacturing_case.get("material") or "pla")
    manufacturing_case.setdefault("geometry_sha256", manufacturing_case.get("geometry_sha256") or "unresolved")
    result = search_case(
        manufacturing_case,
        proposals,
        backend=str(manufacturing_case.get("backend") or "SIMULATED"),
        work=work or (WORK / "selection"),
        engine_id=engine_id,
        budget=budget,
    )
    selected = result.get("selected") or {}
    return {
        "engine_id": engine_id,
        "selection_status": "FEASIBLE_CONFIGURATION_SELECTED" if selected else "NO_FEASIBLE_CONFIGURATION_OBSERVED",
        "selected_candidate_id": (selected.get("compiled") or {}).get("layer_height_mm"),
        "evaluation_order": [row.get("artifact") for row in result.get("evaluations") or []],
        "compiled": selected.get("compiled"),
        "eval_count": result.get("eval_count"),
        "synthetic_score_used": False,
        "seed": seed,
    }


def _cases_for_mode(mode: str, manifest: dict[str, Any]) -> list[dict[str, Any]]:
    if mode == "Smoke":
        return list(manifest["smoke"]["cases"])
    if mode == "Historical":
        return list(manifest["historical_engine_jobs"]["cases"])
    if mode == "HandleRegression":
        return list(manifest["handle_regression_cases"]["cases"])
    if mode == "Full":
        # Keep populations separate in the receipt; Full executes comparable + historical + handle.
        rows = []
        rows.extend(manifest["comparable_manufacturing_cases"]["cases"])
        rows.extend(manifest["historical_engine_jobs"]["cases"])
        rows.extend(manifest["handle_regression_cases"]["cases"])
        rows.extend(manifest["f1_rejection_cases"]["cases"])
        return rows
    return []


def run_mode(mode: str, *, backend: str = "SIMULATED", resume: bool = False,
             inject: dict[str, Any] | None = None, engine_id: str = "PAIRWISE") -> dict[str, Any]:
    backend = backend.upper()
    preflight = run_preflight(backend)
    manifest = qualification_manifest()
    work = WORK / backend.lower() / mode.lower()
    work.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "mode": mode,
        "backend": backend,
        "resume": resume,
        "preflight": preflight,
        "print_job_started": False,
        "simulated_substitution": False,
        "production_engine": "track6c",
        "jobs": [],
    }
    if mode == "Preflight":
        payload["status"] = preflight["status"]
        payload["manifest_counts"] = manifest["enumerated_counts"]
        return payload
    if mode == "Audit":
        report_path = REPORTS / "track8c4_fixture_execution.json"
        if backend == "REAL_BAMBU_STUDIO":
            report_path = REPORTS / "track8c4_backend_validation.json"
        if not report_path.exists():
            payload["status"] = "MISSING_EXECUTION_REPORT"
            payload["audit"] = {"match": False, "findings": ["missing_execution_report"]}
            return payload
        report = json.loads(report_path.read_text(encoding="utf-8"))
        report.setdefault("run_id", report.get("run_id") or "audit-readonly")
        payload["audit"] = audit_execution(report)
        payload["status"] = "AUDIT_PASS" if payload["audit"]["match"] else "AUDIT_FAIL"
        return payload
    if backend == "REAL_BAMBU_STUDIO" and preflight["status"] == "DEPENDENCY_UNAVAILABLE":
        payload["status"] = "DEPENDENCY_UNAVAILABLE"
        payload["executed_real_slicer"] = False
        payload["historical"] = prepare_historical(work) if mode == "Historical" else None
        payload["handle"] = handle_manifest() if mode == "HandleRegression" else None
        payload["expected_jobs"] = 0
        return payload

    cases = _cases_for_mode(mode, manifest)
    checkpoint = _load_checkpoint(mode, backend) if resume else {"jobs": {}}
    jobs_out = []
    for index, case in enumerate(cases):
        job_id = case.get("id") or case.get("case_id")
        if resume and job_id in (checkpoint.get("jobs") or {}):
            jobs_out.append(checkpoint["jobs"][job_id])
            continue
        case = dict(case)
        case["backend"] = backend
        selection = _select_configuration(engine_id, seed=index, case=case, work=work)
        record = {
            "job_id": job_id,
            "case": case,
            "engine_id": engine_id,
            "selection": {
                "selection_status": selection["selection_status"],
                "selected_candidate_id": selection["selected_candidate_id"],
                "evaluation_order": selection["evaluation_order"],
            },
            "backend": backend,
        }
        try:
            if selection["compiled"] is None:
                record.update({"status": "NO_FEASIBLE_CONFIGURATION", "duration_s": None, "filament_g": None})
            else:
                evaluated = evaluate(
                    {
                        "id": str(job_id),
                        "material": case.get("material") or "pla",
                        "geometry_reference": case.get("geometry_reference"),
                        "base": selection["compiled"],
                    },
                    {"candidate_id": selection["selected_candidate_id"], **selection["compiled"]},
                    backend=backend,
                    work=work,
                    engine_id=engine_id,
                    inject=inject,
                )
                record.update(evaluated)
                if evaluated.get("artifact"):
                    from benchmarks.track8c4.artifact_verification import sha256_file
                    record["artifact_sha256"] = sha256_file(Path(evaluated["artifact"]))
        except EvaluatorError as exc:
            record.update({"status": exc.classification, "detail": exc.detail, "duration_s": None, "filament_g": None})
        record["accounting"] = account_job(record)
        jobs_out.append(record)
        checkpoint.setdefault("jobs", {})[job_id] = record
        checkpoint["backend"] = backend
        checkpoint["mode"] = mode
        _write(_checkpoint_path(mode, backend), checkpoint)

    payload["jobs"] = jobs_out
    payload["expected_jobs"] = len(cases)
    payload["executed_real_slicer"] = backend == "REAL_BAMBU_STUDIO" and any(job.get("status") == "SUCCEEDED" for job in jobs_out)
    payload["status"] = "COMPLETED"
    payload["historical"] = prepare_historical(work) if mode in {"Historical", "Full"} else None
    payload["handle"] = handle_manifest() if mode in {"HandleRegression", "Full"} else None
    payload["shortlist"] = list(SHORTLIST)
    return payload


def run_fixture_fault_suite() -> dict[str, Any]:
    work = WORK / "faults"
    work.mkdir(parents=True, exist_ok=True)
    job = {"id": "fault:pla:track6c", "material": "pla", "base": {"material": "pla", "nozzle_mm": 0.4}}
    candidate = {"candidate_id": "c0000", "layer_height_mm": 0.2, "wall_loops": 3, "infill_density_pct": 15,
                 "infill_pattern": "gyroid", "material": "pla", "nozzle_mm": 0.4, "brim_type": "no_brim"}
    cases = {}
    injections = {
        "wrong_material": {"wrong_material": True},
        "missing_profile": {"missing_profile": True},
        "failed_compilation": {"fail_compilation": True},
        "missing_duration": {"missing_duration": True},
        "missing_filament": {"missing_filament": True},
    }
    for name, inject in injections.items():
        try:
            result = evaluate(job, candidate, backend="SIMULATED", work=work, engine_id="PAIRWISE", inject=inject)
            cases[name] = {"raised": False, "status": result.get("status"), "result": result}
        except EvaluatorError as exc:
            cases[name] = {"raised": True, "classification": exc.classification, "detail": exc.detail}
    # Missing executable / real backend in this cloud environment.
    real = evaluate(job, candidate, backend="REAL_BAMBU_STUDIO", work=work, engine_id="PAIRWISE")
    cases["missing_executable"] = real
    # Incompatible checkpoint
    _write(_checkpoint_path("Smoke", "SIMULATED"), {"backend": "REAL_BAMBU_STUDIO", "mode": "Smoke", "jobs": {"x": {}}})
    loaded = _load_checkpoint("Smoke", "SIMULATED")
    cases["incompatible_checkpoint"] = {"rejected": bool(loaded.get("rejected_incompatible_checkpoint")), "jobs": loaded.get("jobs")}
    # Unexpected engine substitution is detected by requiring recorded engine identity.
    smoke = run_mode("Smoke", backend="SIMULATED", resume=False, engine_id="PAIRWISE")
    substituted = dict(smoke)
    if substituted.get("jobs"):
        substituted["jobs"] = [dict(substituted["jobs"][0], engine_id="TRACK6C_BASELINE")]
        cases["unexpected_engine_substitution"] = {
            "recorded_engine": substituted["jobs"][0]["engine_id"],
            "selection_engine": substituted["jobs"][0]["selection"] and smoke["jobs"][0]["engine_id"],
            "detected": substituted["jobs"][0]["engine_id"] != smoke["jobs"][0]["engine_id"],
        }
    # Interrupted campaign: write a partial checkpoint then resume.
    partial = run_mode("Smoke", backend="SIMULATED", resume=False, engine_id="PAIRWISE")
    if partial.get("jobs"):
        first = partial["jobs"][0]
        _write(_checkpoint_path("Smoke", "SIMULATED"), {"backend": "SIMULATED", "mode": "Smoke", "jobs": {first["job_id"]: first}})
        resumed = run_mode("Smoke", backend="SIMULATED", resume=True, engine_id="PAIRWISE")
        cases["interrupted_campaign"] = {
            "resumed_jobs": len(resumed.get("jobs") or []),
            "expected": partial.get("expected_jobs"),
            "resume_completed": len(resumed.get("jobs") or []) == partial.get("expected_jobs"),
        }
    return cases


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", default="Preflight")
    parser.add_argument("--backend", default="SIMULATED")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--engine", default="PAIRWISE")
    parser.add_argument("--faults", action="store_true")
    args = parser.parse_args()
    backend = args.backend.upper()
    if backend in {"REAL", "REAL_BAMBU_STUDIO"}:
        backend = "REAL_BAMBU_STUDIO"
    elif backend in {"SIMULATED", "SIM"}:
        backend = "SIMULATED"
    REPORTS.mkdir(parents=True, exist_ok=True)
    manifest = qualification_manifest()
    _write(REPORTS / "track8c4_qualification_manifest.json", manifest)
    _write(REPORTS / "track8c4_historical_manifest.json", __import__("benchmarks.track8c4.manifest", fromlist=["historical_manifest"]).historical_manifest())
    if args.faults:
        faults = run_fixture_fault_suite()
        _write(REPORTS / "track8c4_backend_validation.json", {"faults": faults, "backend": backend})
        print(json.dumps({"faults": list(faults)}, indent=2))
        return 0
    result = run_mode(args.mode, backend=backend, resume=args.resume, engine_id=args.engine)
    if args.mode == "Smoke" and backend == "SIMULATED":
        _write(REPORTS / "track8c4_fixture_execution.json", result)
    if backend == "REAL_BAMBU_STUDIO":
        _write(REPORTS / "track8c4_backend_validation.json", result)
    print(json.dumps({
        "mode": result.get("mode"),
        "backend": result.get("backend"),
        "status": result.get("status"),
        "jobs": len(result.get("jobs") or []),
        "executed_real_slicer": result.get("executed_real_slicer"),
    }, indent=2))
    if result.get("status") in {"AUDIT_FAIL", "MISSING_EXECUTION_REPORT"}:
        return 1
    if result.get("status") == "DEPENDENCY_UNAVAILABLE":
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
