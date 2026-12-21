"""Independent audit of Track 8C.4 harness receipts.

A consistent blocked run is not a qualification. Real credit requires a reopened
artifact whose digest, identity, and measurements match the receipt.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.track8c4.artifact_verification import inspect_artifact, sha256_file
from studio.slicer import normalize_sliced_candidate


def _stats_from_receipt(job: dict[str, Any]) -> dict[str, Any]:
    raw = job.get("slicer_report") or job.get("raw") or {}
    if isinstance(raw, dict) and ("stats" in raw or "prediction_seconds" in raw or "filament_grams" in raw):
        return normalize_sliced_candidate({"candidate_id": job.get("candidate_id")}, raw)
    return {}


def audit_execution(report: dict[str, Any]) -> dict[str, Any]:
    findings: list[str] = []
    jobs = report.get("jobs") or []
    backend = report.get("backend")
    run_id = report.get("run_id")
    if not run_id:
        findings.append("missing_run_id")
    if backend not in {"SIMULATED", "REAL_BAMBU_STUDIO"}:
        findings.append("unknown_backend")
    if report.get("backend") == "REAL_BAMBU_STUDIO" and report.get("simulated_substitution"):
        findings.append("silent_simulated_substitution")
    if report.get("print_job_started"):
        findings.append("print_job_started")
    if not jobs:
        findings.append("zero_jobs")
    succeeded = 0
    failed = 0
    blocked = 0
    reconstructed = []
    seen_ids = []
    from benchmarks.track8c4.inspect_3mf import inspect_sliced_3mf
    for job in jobs:
        job_id = job.get("job_id")
        seen_ids.append(job_id)
        status = job.get("status")
        if status == "SUCCEEDED":
            succeeded += 1
            artifact = job.get("artifact")
            if not artifact:
                findings.append(f"missing_artifact:{job_id}")
                continue
            path = Path(artifact)
            if backend == "REAL_BAMBU_STUDIO":
                if path.suffix.lower() != ".3mf":
                    findings.append(f"real_artifact_not_3mf:{job_id}")
                    continue
                if job.get("backend") != "REAL_BAMBU_STUDIO":
                    findings.append(f"backend_mismatch:{job_id}")
                if job.get("material") and report.get("expected_material") and job.get("material") != report.get("expected_material"):
                    findings.append(f"material_mismatch:{job_id}")
                if job.get("engine_id") and job.get("expected_engine_id") and job.get("engine_id") != job.get("expected_engine_id"):
                    findings.append(f"engine_mismatch:{job_id}")
                if not path.exists():
                    findings.append(f"missing_artifact:{job_id}")
                    continue
                inspection = inspect_sliced_3mf(path)
                if not inspection.get("ok"):
                    findings.append(f"artifact_inspection_failed:{job_id}:{inspection.get('reason')}")
                if job.get("artifact_sha256") and inspection.get("sha256") != job.get("artifact_sha256"):
                    findings.append(f"checksum_mismatch:{job_id}")
                if job.get("duration_s") is not None and inspection.get("duration_s") != job.get("duration_s"):
                    findings.append(f"duration_mismatch:{job_id}")
                reconstructed.append(inspection)
            else:
                inspection = inspect_artifact(path)
                if not inspection["ok"]:
                    findings.append(f"artifact_inspection_failed:{job_id}")
                if job.get("artifact_sha256") and inspection.get("sha256") != job.get("artifact_sha256"):
                    findings.append(f"checksum_mismatch:{job_id}")
                if inspection.get("duration_s") != job.get("duration_s"):
                    findings.append(f"duration_mismatch:{job_id}")
                if inspection.get("filament_g") != job.get("filament_g"):
                    findings.append(f"filament_mismatch:{job_id}")
                reconstructed.append(inspection)
        elif status in {"DEPENDENCY_UNAVAILABLE", "BLOCKED"}:
            blocked += 1
        elif status in {None, ""}:
            findings.append(f"missing_status:{job_id}")
        else:
            failed += 1
    if len(seen_ids) != len(set(seen_ids)):
        findings.append("duplicate_job_id")
    expected = report.get("expected_jobs")
    if expected is not None and len(jobs) != expected:
        findings.append("job_denominator_mismatch")
    consistent = not findings
    coverage_complete = bool(jobs) and failed == 0 and blocked == 0 and succeeded == len(jobs)
    qualification = (
        consistent
        and coverage_complete
        and backend == "REAL_BAMBU_STUDIO"
        and report.get("dependencies", {}).get("classification") != "DEPENDENCY_UNAVAILABLE"
    )
    if backend == "REAL_BAMBU_STUDIO" and not qualification:
        findings.append("qualification_denied")
    return {
        "findings": list(dict.fromkeys(findings)),
        "match": consistent and "qualification_denied" not in findings,
        "evidence_consistent": consistent,
        "execution_coverage_complete": coverage_complete,
        "qualification": qualification,
        "succeeded": succeeded,
        "failed": failed,
        "blocked": blocked,
        "jobs": len(jobs),
        "reconstructed_artifacts": len(reconstructed),
        "backend": backend,
        "run_id": run_id,
    }


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", required=True)
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    report = json.loads(Path(args.report).read_text(encoding="utf-8"))
    if report.get("run_id") and report.get("run_id") != args.run_id:
        print(json.dumps({"match": False, "findings": ["run_id_mismatch"]}, indent=2))
        return 2
    report["run_id"] = args.run_id
    payload = audit_execution(report)
    print(json.dumps(payload, indent=2))
    if payload["qualification"]:
        return 0
    if payload["evidence_consistent"] and payload["blocked"]:
        return 3
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
