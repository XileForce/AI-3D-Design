"""Independent smoke audit against the frozen qualification manifest."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.track8c4.inspect_3mf import inspect_sliced_3mf
from benchmarks.track8c4.manifest import qualification_manifest
from benchmarks.track8c4b.campaign import expected_smoke_outcome

ROOT = Path(__file__).resolve().parents[2]


def audit_smoke_report(smoke: dict[str, Any], *, manifest: dict[str, Any] | None = None) -> dict[str, Any]:
    manifest = manifest or qualification_manifest()
    expected = [row["id"] for row in manifest["smoke"]["cases"]]
    jobs = list(smoke.get("jobs") or [])
    findings: list[str] = []
    seen = []
    by_id = {row["id"]: row for row in manifest["smoke"]["cases"]}
    for job in jobs:
        case = job.get("case") or {}
        job_id = case.get("id") or (job.get("verdict") or {}).get("job_id")
        seen.append(job_id)
        if job_id not in by_id:
            findings.append(f"unknown_smoke_id:{job_id}")
            continue
        recomputed = expected_smoke_outcome(by_id[job_id], job.get("result") or {})
        declared = job.get("verdict") or {}
        if bool(declared.get("passed")) != bool(recomputed.get("passed")):
            findings.append(f"verdict_mismatch:{job_id}")
        if not recomputed.get("passed"):
            findings.append(f"smoke_failed:{job_id}")
        result = job.get("result") or {}
        if result.get("status") == "SUCCEEDED":
            artifact = result.get("artifact")
            if not artifact or not Path(artifact).is_file():
                findings.append(f"missing_3mf:{job_id}")
            else:
                inspection = inspect_sliced_3mf(Path(artifact))
                if not inspection.get("ok"):
                    findings.append(f"independent_inspect_failed:{job_id}")
                if result.get("artifact_sha256") and inspection.get("sha256") != result.get("artifact_sha256"):
                    findings.append(f"checksum_mismatch:{job_id}")
        elif str(job_id).startswith("smoke_variant_mismatch") or str(job_id).startswith("smoke_strict"):
            if result.get("status") != "REJECTED":
                findings.append(f"expected_rejection_missing:{job_id}")
    if seen != expected:
        if sorted(seen) != sorted(expected):
            findings.append("smoke_id_set_mismatch")
        if len(seen) != len(set(seen)):
            findings.append("duplicate_smoke_id")
        if seen != expected and sorted(seen) == sorted(expected):
            findings.append("smoke_id_order_mismatch")
    if len(jobs) != len(expected):
        findings.append("smoke_denominator")
    return {
        "findings": list(dict.fromkeys(findings)),
        "passed": not findings,
        "expected_ids": expected,
        "observed_ids": seen,
        "consistency": not findings,
        "coverage": len(jobs) == len(expected) and sorted(seen) == sorted(expected),
    }


def main() -> int:
    smoke = json.loads((ROOT / "reports" / "track8c4b_smoke.json").read_text(encoding="utf-8"))
    payload = audit_smoke_report(smoke)
    print(json.dumps(payload, indent=2))
    return 0 if payload["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
