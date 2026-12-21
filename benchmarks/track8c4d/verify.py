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


def verify_real_job(job: dict[str, Any], spec: dict[str, Any], *, live: bool = True) -> dict[str, Any]:
    findings: list[str] = []
    artifact = job.get("artifact")
    if not artifact or not Path(artifact).is_file():
        return {"passed": False, "findings": ["missing_artifact"], "read_only": True, "live_credit": False}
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
    if job.get("filament_g") is None:
        findings.append("missing_grams")
    elif inspection.get("filament_g") is not None and abs(float(job["filament_g"]) - float(inspection["filament_g"])) > 0.05:
        findings.append("filament_grams_mismatch")
    if job.get("duration_s") is None:
        findings.append("missing_duration")
    elif inspection.get("duration_s") is not None and float(job["duration_s"]) != float(inspection["duration_s"]):
        findings.append("duration_mismatch")
    content_findings = list(findings)
    live_findings: list[str] = []
    if live:
        execution = spec.get("execution") if isinstance(spec.get("execution"), dict) else None
        execution_id = job.get("execution_id")
        if spec.get("allow_legacy_receipt"):
            live_findings.append("legacy_receipt_not_live")
        if not execution_id:
            live_findings.append("missing_execution_record")
        elif not execution or execution.get("execution_id") != execution_id:
            live_findings.append("unverified_execution")
        elif execution.get("evidence_class") != "REAL_SLICER" or execution.get("backend") != "REAL_BAMBU_STUDIO":
            live_findings.append("untyped_execution")
        elif not spec.get("execution_receipt_path") or not Path(str(spec.get("execution_receipt_path"))).is_file():
            live_findings.append("missing_independent_receipt")
        else:
            try:
                receipt = json.loads(Path(str(spec.get("execution_receipt_path"))).read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                receipt = None
            if not isinstance(receipt, dict) or not receipt:
                live_findings.append("empty_or_malformed_receipt")
            elif receipt.get("execution_id") != execution_id or receipt.get("evidence_class") != "REAL_SLICER":
                live_findings.append("receipt_binding_mismatch")
            elif receipt.get("artifact_sha256") != digest or receipt.get("run_id") != execution.get("run_id"):
                live_findings.append("receipt_binding_mismatch")
            elif not execution.get("run_id") or not execution.get("configuration_fingerprint") or execution.get("toolpath_verified") is not True:
                live_findings.append("incomplete_execution_binding")
            else:
                if digest and execution.get("artifact_sha256") != digest:
                    live_findings.append("execution_artifact_mismatch")
                profile = str(spec.get("profile") or "")
                if profile and profile not in str(execution.get("profile") or "") and profile not in filament:
                    live_findings.append("execution_profile_mismatch")
                if execution.get("filament_g") is None or execution.get("duration_s") is None:
                    live_findings.append("execution_measurement_missing")
                elif job.get("filament_g") is not None and abs(float(execution["filament_g"]) - float(job["filament_g"])) > 0.05:
                    live_findings.append("execution_grams_mismatch")
                elif job.get("duration_s") is not None and float(execution["duration_s"]) != float(job["duration_s"]):
                    live_findings.append("execution_duration_mismatch")
        findings.extend(live_findings)
    return {
        "passed": not findings,
        "findings": findings,
        "content_passed": not content_findings,
        "live_credit": bool(live and not content_findings and not live_findings),
        "inspection": inspection,
        "read_only": True,
        "evidence_class": "REAL_SLICER" if live and not findings else "SYNTHETIC",
    }


def _finite(value: Any) -> bool:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    return number == number and number not in {float("inf"), float("-inf")}


def verify_pilot_audit(pilot: dict[str, Any], plan: dict[str, Any] | None, *, expected_arms: tuple[str, ...] = ("gyroid", "cubic", "grid")) -> dict[str, Any]:
    """Reject status-only audits. Content checks do not grant live slicer credit."""
    findings: list[str] = []
    plan = plan or {}
    cases = list(pilot.get("cases") or [])
    if not plan.get("frozen"):
        findings.append("plan_not_frozen")
    if not plan.get("run_id"):
        findings.append("missing_plan_run_id")
    if not pilot.get("run_id"):
        findings.append("missing_pilot_run_id")
    if plan.get("run_id") and pilot.get("run_id") and plan.get("run_id") != pilot.get("run_id"):
        findings.append("run_id_mismatch")
    if pilot.get("backend") != "REAL_BAMBU_STUDIO":
        findings.append("backend_mismatch")
    if not cases:
        findings.append("empty_cases")
    families = list(plan.get("families") or [])
    materials = list(plan.get("materials") or [])
    expected_ids = [f"{family}:{material}:pilot" for family in families for material in materials]
    seen = [str(row.get("case_id") or "") for row in cases]
    if expected_ids and seen != expected_ids:
        findings.append("scheduled_case_mismatch")
    if len(seen) != len(set(seen)):
        findings.append("duplicate_cases")
    recomputed_saved = 0.0
    measured = 0
    for row in cases:
        decision = row.get("three_candidate") or {}
        evaluations = list(decision.get("evaluations") or [])
        patterns = [str(item.get("pattern") or "") for item in evaluations]
        if patterns != list(expected_arms):
            findings.append(f"arm_coverage:{row.get('case_id')}")
        if not evaluations:
            findings.append(f"empty_evaluations:{row.get('case_id')}")
        if not row.get("geometry_sha256"):
            findings.append(f"missing_geometry_fingerprint:{row.get('case_id')}")
        selected = decision.get("selected")
        if decision.get("selection_status") == "ABSTAINED":
            if selected:
                findings.append(f"abstention_has_selection:{row.get('case_id')}")
            continue
        if not selected:
            findings.append(f"missing_selection:{row.get('case_id')}")
            continue
        matched = next((item for item in evaluations if item.get("pattern") == selected.get("pattern")), None)
        if matched is None:
            findings.append(f"selection_not_evaluated:{row.get('case_id')}")
        elif selected.get("fingerprint") and matched.get("fingerprint") and selected.get("fingerprint") != matched.get("fingerprint"):
            findings.append(f"selection_fingerprint_mismatch:{row.get('case_id')}")
        elif selected.get("duration_s") is not None and matched.get("duration_s") is not None and float(selected["duration_s"]) != float(matched["duration_s"]):
            findings.append(f"selection_time_mismatch:{row.get('case_id')}")
        if selected.get("vetoed") or selected.get("status") != "SUCCEEDED":
            findings.append(f"ineligible_selection:{row.get('case_id')}")
        if not selected.get("fingerprint"):
            findings.append(f"missing_compiled_fingerprint:{row.get('case_id')}")
        if not _finite(selected.get("duration_s")) or not _finite(row.get("baseline_duration_s")):
            findings.append(f"nonfinite_measurement:{row.get('case_id')}")
            continue
        receipt = selected.get("receipt") if isinstance(selected.get("receipt"), dict) else None
        if (
            not receipt
            or not selected.get("execution_id")
            or receipt.get("execution_id") != selected.get("execution_id")
            or not receipt.get("artifact_sha256")
        ):
            findings.append(f"unlinked_receipt:{row.get('case_id')}")
        saved = float(row["baseline_duration_s"]) - float(selected["duration_s"])
        if row.get("gross_seconds_saved") is not None and abs(float(row["gross_seconds_saved"]) - saved) > 1e-6:
            findings.append(f"timing_contradiction:{row.get('case_id')}")
        recomputed_saved += saved
        measured += 1
    return {
        "passed": not findings,
        "findings": list(dict.fromkeys(findings)),
        "cases": len(cases),
        "measured_cases": measured,
        "recomputed_gross_seconds_saved": recomputed_saved,
        "live_credit": False,
        "physical_evidence": False,
        "read_only": True,
    }


def write_audit(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")
