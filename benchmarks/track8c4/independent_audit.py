"""Independent audit of Track 8C.4 harness receipts."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.track8c4.artifact_verification import inspect_artifact, sha256_file


def audit_execution(report: dict[str, Any]) -> dict[str, Any]:
    findings = []
    jobs = report.get("jobs") or []
    if report.get("backend") == "REAL_BAMBU_STUDIO" and report.get("simulated_substitution"):
        findings.append("silent_simulated_substitution")
    if report.get("print_job_started"):
        findings.append("print_job_started")
    reconstructed = []
    for job in jobs:
        artifact = job.get("artifact")
        if job.get("status") == "SUCCEEDED":
            if not artifact:
                findings.append(f"missing_artifact:{job.get('job_id')}")
                continue
            inspection = inspect_artifact(Path(artifact))
            if not inspection["ok"]:
                findings.append(f"artifact_inspection_failed:{job.get('job_id')}")
            if job.get("artifact_sha256") and inspection.get("sha256") != job.get("artifact_sha256"):
                findings.append(f"checksum_mismatch:{job.get('job_id')}")
            if inspection.get("duration_s") != job.get("duration_s"):
                findings.append(f"duration_mismatch:{job.get('job_id')}")
            if inspection.get("filament_g") != job.get("filament_g"):
                findings.append(f"filament_mismatch:{job.get('job_id')}")
            reconstructed.append(inspection)
        elif job.get("status") in {None, ""}:
            findings.append(f"missing_status:{job.get('job_id')}")
    expected = report.get("expected_jobs")
    if expected is not None and len(jobs) != expected:
        findings.append("job_denominator_mismatch")
    return {
        "findings": findings,
        "match": not findings,
        "jobs": len(jobs),
        "reconstructed_artifacts": len(reconstructed),
        "backend": report.get("backend"),
    }


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", required=True)
    args = parser.parse_args()
    report = json.loads(Path(args.report).read_text(encoding="utf-8"))
    payload = audit_execution(report)
    print(json.dumps(payload, indent=2))
    return 0 if payload["match"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
