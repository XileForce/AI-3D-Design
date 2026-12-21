"""Independent read-only verification for Track 8C.4D.

Campaign and CLI share this path. Producer verdicts are ignored.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.track8c4.inspect_3mf import inspect_sliced_3mf, sha256_file
from benchmarks.track8c4.manifest import qualification_manifest

ROOT = Path(__file__).resolve().parents[2]


def _filament_ok(job_id: str, inspection: dict[str, Any]) -> bool:
    filament = str(inspection.get("filament_settings_id") or "")
    if job_id.startswith("smoke_generic_petg"):
        return "Generic PETG" in filament and "PETG HF" not in filament
    if job_id.startswith("smoke_pla") or job_id.startswith("smoke_ironing") or job_id.startswith("smoke_brim") or job_id.startswith("smoke_support"):
        return "PLA" in filament
    return bool(filament)


def verify_smoke(smoke: dict[str, Any], *, manifest: dict[str, Any] | None = None) -> dict[str, Any]:
    manifest = manifest or qualification_manifest()
    expected = [row["id"] for row in manifest["smoke"]["cases"]]
    by_id = {row["id"]: row for row in manifest["smoke"]["cases"]}
    jobs = list(smoke.get("jobs") or [])
    findings: list[str] = []
    seen: list[str] = []
    hashes: dict[str, str] = {}
    for job in jobs:
        case = job.get("case") or {}
        job_id = str(case.get("id") or "")
        seen.append(job_id)
        spec = by_id.get(job_id)
        if spec is None:
            findings.append(f"unknown_smoke_id:{job_id}")
            continue
        result = job.get("result") or {}
        if job_id.startswith("smoke_variant_mismatch"):
            detail = str(result.get("detail") or "")
            if result.get("status") != "REJECTED" or "was not replaced" not in detail:
                findings.append(f"expected_rejection:{job_id}")
            continue
        if job_id.startswith("smoke_strict"):
            detail = str(result.get("detail") or "")
            if result.get("status") != "REJECTED" or "strict_support_free" not in detail:
                findings.append(f"expected_rejection:{job_id}")
            continue
        if result.get("status") != "SUCCEEDED":
            findings.append(f"expected_success:{job_id}")
            continue
        artifact = result.get("artifact")
        if not artifact or not Path(artifact).is_file():
            findings.append(f"missing_3mf:{job_id}")
            continue
        inspection = inspect_sliced_3mf(Path(artifact))
        digest = inspection.get("sha256") or sha256_file(Path(artifact))
        if not inspection.get("ok"):
            findings.append(f"artifact_inspection_failed:{job_id}")
        if result.get("artifact_sha256") and result.get("artifact_sha256") != digest:
            findings.append(f"checksum_mismatch:{job_id}")
        if not result.get("artifact_sha256"):
            findings.append(f"missing_checksum:{job_id}")
        if not _filament_ok(job_id, inspection):
            findings.append(f"filament_mismatch:{job_id}")
        if spec.get("require_ironing") and str(inspection.get("ironing_type") or "no ironing") == "no ironing":
            findings.append(f"missing_ironing:{job_id}")
        if spec.get("require_brim") and str(inspection.get("brim_type") or "no_brim") in {"no_brim", "none", ""}:
            findings.append(f"missing_brim:{job_id}")
        if spec.get("require_support") and not inspection.get("support_used"):
            findings.append(f"support_mismatch:{job_id}")
        if digest in hashes and hashes[digest] != job_id:
            findings.append(f"cross_job_reuse:{hashes[digest]}:{job_id}")
        hashes[digest] = job_id
    if seen != expected:
        findings.append("smoke_id_sequence_mismatch")
    if len(seen) != len(set(seen)):
        findings.append("duplicate_smoke_id")
    if len(jobs) != 7:
        findings.append("smoke_denominator")
    return {
        "findings": list(dict.fromkeys(findings)),
        "passed": not findings,
        "expected_ids": expected,
        "observed_ids": seen,
        "read_only": True,
    }


def verify_real_job(job: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any]:
    findings: list[str] = []
    artifact = job.get("artifact")
    if not artifact or not Path(artifact).is_file():
        return {"passed": False, "findings": ["missing_artifact"], "read_only": True}
    path = Path(artifact)
    if path.suffix.lower() != ".3mf":
        findings.append("real_artifact_not_3mf")
    inspection = inspect_sliced_3mf(path)
    if not inspection.get("ok"):
        findings.append(f"artifact_inspection_failed:{inspection.get('reason')}")
    digest = inspection.get("sha256")
    if not job.get("artifact_sha256"):
        findings.append("missing_checksum")
    elif digest and job.get("artifact_sha256") != digest:
        findings.append("checksum_mismatch")
    expected_material = str(spec.get("material") or "")
    filament = str(inspection.get("filament_settings_id") or "")
    if expected_material == "pla" and "PLA" not in filament:
        findings.append("filament_mismatch")
    if expected_material == "petg" and "PETG" not in filament:
        findings.append("filament_mismatch")
    if expected_material == "petg" and spec.get("profile") == "Generic PETG" and "PETG HF" in filament:
        findings.append("filament_mismatch")
    if job.get("filament_g") is not None and inspection.get("filament_g") is not None:
        if abs(float(job["filament_g"]) - float(inspection["filament_g"])) > 0.05:
            findings.append("filament_grams_mismatch")
    if job.get("duration_s") is not None and inspection.get("duration_s") is not None:
        if float(job["duration_s"]) != float(inspection["duration_s"]):
            findings.append("duration_mismatch")
    if not job.get("execution_id") and not spec.get("allow_legacy_receipt"):
        findings.append("missing_execution_record")
    return {"passed": not findings, "findings": findings, "inspection": inspection, "read_only": True}


def write_audit(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")
