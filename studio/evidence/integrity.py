"""Artifact identity, disk integrity, and duplicate-population analysis."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypedDict

from studio.evidence.findings import Finding, VERIFICATION_LEVELS
from studio.evidence.predicates import is_strict_int, is_strict_str, parse_utc_timestamp
from studio.evidence.provenance import sha256_file

PRIVACY_CLASSIFICATIONS = ("public", "sanitized", "local_private")
AVAILABILITY_CLASSIFICATIONS = ("on_disk", "local_only_unavailable_in_cloud", "missing")


class DuplicateReport(TypedDict):
    has_conflicts: bool
    identical_duplicate_ids: list[str]
    conflicting_duplicate_ids: list[str]
    duplicate_logical_jobs: list[dict[str, Any]]
    conflicting_logical_jobs: list[dict[str, Any]]
    duplicate_artifacts: list[dict[str, Any]]
    duplicate_benchmark_populations: list[dict[str, Any]]
    deduplicated_receipts: list[dict[str, Any]]
    findings: list[Finding]


@dataclass(frozen=True)
class ArtifactRecord:
    artifact_id: str
    artifact_type: str
    logical_location: str
    content_fingerprint: str
    byte_size: int
    created_at_utc: str
    producing_execution_id: str
    privacy_classification: str
    availability_classification: str


def _finding(code: str, message: str, *, severity: str = "ERROR", field: str | None = None,
             expected: Any = None, actual: Any = None, execution_id: str | None = None) -> Finding:
    return Finding(code=code, severity=severity, message=message, field=field,
                   expected=expected, actual=actual, execution_id=execution_id)


def _valid_sha256(value: Any) -> bool:
    return is_strict_str(value) and len(value) == 64 and all(c in "0123456789abcdefABCDEF" for c in value)


def verify_artifact_record(
    record: ArtifactRecord,
    *,
    base_dir: Path | None = None,
    verification_level: str = "FULL_LOCAL_VERIFICATION",
) -> tuple[bool, Finding | None]:
    """Verify artifact bytes independently whenever the verification level permits it."""
    if verification_level not in VERIFICATION_LEVELS:
        return False, _finding(
            "VERIFICATION_LEVEL_INVALID", "Unknown artifact verification level", field="verification_level",
            expected=list(VERIFICATION_LEVELS), actual=verification_level,
        )

    for field_name, value in (
        ("artifact_id", record.artifact_id), ("artifact_type", record.artifact_type),
        ("logical_location", record.logical_location), ("producing_execution_id", record.producing_execution_id),
    ):
        if not is_strict_str(value) or not value.strip():
            return False, _finding("ARTIFACT_RECORD_INVALID", f"Artifact {field_name} is empty or not a string", field=field_name, actual=value)
    if record.privacy_classification not in PRIVACY_CLASSIFICATIONS:
        return False, _finding("ARTIFACT_RECORD_INVALID", "Unknown privacy classification", field="privacy_classification", expected=list(PRIVACY_CLASSIFICATIONS), actual=record.privacy_classification)
    if record.availability_classification not in AVAILABILITY_CLASSIFICATIONS:
        return False, _finding("ARTIFACT_RECORD_INVALID", "Unknown availability classification", field="availability_classification", expected=list(AVAILABILITY_CLASSIFICATIONS), actual=record.availability_classification)
    if not _valid_sha256(record.content_fingerprint):
        return False, _finding("ARTIFACT_RECORD_INVALID", "Content fingerprint is not a 64-character SHA-256 hex string", field="content_fingerprint", actual=record.content_fingerprint)
    if not is_strict_int(record.byte_size) or record.byte_size < 0:
        return False, _finding("ARTIFACT_RECORD_INVALID", "Byte size is not a nonnegative strict integer", field="byte_size", actual=record.byte_size)
    if parse_utc_timestamp(record.created_at_utc) is None:
        return False, _finding("ARTIFACT_RECORD_INVALID", "Creation timestamp is not timezone-aware ISO-8601", field="created_at_utc", actual=record.created_at_utc)

    target = Path(record.logical_location)
    if not target.is_absolute() and base_dir is not None:
        target = base_dir / target
    exists = target.is_file()

    if exists and record.availability_classification == "missing":
        return False, _finding(
            "ARTIFACT_AVAILABILITY_CONTRADICTED",
            "Artifact record declares the artifact missing although bytes exist at the logical location",
            field="availability_classification", expected="missing", actual=record.logical_location,
            execution_id=record.producing_execution_id,
        )

    if not exists:
        if verification_level == "SANITIZED_INDEPENDENT_REVIEW" and record.privacy_classification == "local_private":
            return False, _finding(
                "LOCAL_PRIVATE_ARTIFACT_UNAVAILABLE",
                "Local-private artifact is unavailable to a sanitized independent reviewer; this is distinct from corruption or absence after promised upload",
                field="logical_location", actual=record.logical_location, execution_id=record.producing_execution_id,
            )
        return False, _finding(
            "ARTIFACT_MISSING",
            "Artifact content is not available on disk",
            field="logical_location", actual=record.logical_location, execution_id=record.producing_execution_id,
        )

    if verification_level == "SUMMARY_ONLY":
        return True, Finding(
            code="ARTIFACT_DISK_VERIFICATION_NOT_PERFORMED",
            severity="WARNING",
            message="Artifact exists but content checksum and byte size were not independently recomputed at SUMMARY_ONLY level",
            field="logical_location", actual=record.logical_location, execution_id=record.producing_execution_id,
        )

    observed_sha = sha256_file(target)
    if observed_sha is None or observed_sha.lower() != record.content_fingerprint.lower():
        return False, _finding("ARTIFACT_CHECKSUM_MISMATCH", "Artifact SHA-256 recomputed from disk differs from the record", field="content_fingerprint", expected=record.content_fingerprint, actual=observed_sha, execution_id=record.producing_execution_id)
    observed_size = target.stat().st_size
    if observed_size != record.byte_size:
        return False, _finding("ARTIFACT_SIZE_MISMATCH", "Artifact byte size observed on disk differs from the record", field="byte_size", expected=record.byte_size, actual=observed_size, execution_id=record.producing_execution_id)
    return True, None


def _canonical_value(value: Any) -> Any:
    if isinstance(value, dict):
        return ["__dict__", [[repr(k), _canonical_value(v)] for k, v in sorted(value.items(), key=lambda item: repr(item[0]))]]
    if isinstance(value, list):
        return ["__list__", [_canonical_value(v) for v in value]]
    if isinstance(value, tuple):
        return ["__tuple__", [_canonical_value(v) for v in value]]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return {"type": type(value).__name__, "repr": repr(value)}


def _canonical(obj: Any) -> str:
    return json.dumps(_canonical_value(obj), sort_keys=True, separators=(",", ":"), default=str)


def _observations(receipt: dict[str, Any]) -> dict[str, Any]:
    return receipt.get("observations") if isinstance(receipt.get("observations"), dict) else {}


def _lookup(receipt: dict[str, Any], *names: str) -> Any:
    obs = _observations(receipt)
    for name in names:
        if name in obs:
            return obs[name]
        if name in receipt:
            return receipt[name]
    return None


def _artifact_entries(receipt: dict[str, Any]) -> list[dict[str, Any]]:
    entries = receipt.get("artifact_references") if receipt.get("schema_version") == 2 else receipt.get("artifacts")
    return [x for x in entries or [] if isinstance(x, dict)] if isinstance(entries, list) else []


def _logical_result_signature(receipt: dict[str, Any]) -> str:
    """Compare durable logical outcomes rather than retry-local timing metadata."""
    volatile_exact = {
        "attempt", "attempt_index", "attempt_number", "duration_s", "runtime_s",
        "started_at_utc", "finished_at_utc", "timestamp_utc", "execution_id",
    }
    durable_observations = {
        key: value for key, value in _observations(receipt).items()
        if str(key).lower() not in volatile_exact and not str(key).lower().endswith("_at_utc")
    }
    return _canonical({
        "status": receipt.get("execution_status"),
        "observations": durable_observations,
        "failure": receipt.get("failure_reason", receipt.get("failure_details")),
    })


def _population_signature(receipt: dict[str, Any]) -> tuple[Any, ...] | None:
    obs = _observations(receipt)
    direct = obs.get("benchmark_population_signature") or obs.get("population_signature")
    if direct:
        return (receipt.get("capability"), _canonical(direct))
    values = []
    for key in ("input_signature", "input_fingerprint", "seed", "family", "family_id", "problem_family"):
        value = obs.get(key, receipt.get(key))
        if value is not None:
            values.append((key, _canonical(value)))
    if len(values) >= 3:
        return (receipt.get("capability"), tuple(values))
    return None


def detect_duplicates(receipts: list[dict[str, Any]]) -> DuplicateReport:
    """Detect duplicate executions, logical jobs, artifacts, and benchmark populations."""
    findings: list[Finding] = []
    rows = [r for r in receipts if isinstance(r, dict)]

    by_execution: dict[str, list[dict[str, Any]]] = {}
    for receipt in rows:
        execution_id = receipt.get("execution_id")
        if is_strict_str(execution_id) and execution_id:
            by_execution.setdefault(execution_id, []).append(receipt)

    identical_duplicate_ids: list[str] = []
    conflicting_duplicate_ids: list[str] = []
    deduped: list[dict[str, Any]] = []
    for execution_id, copies in by_execution.items():
        canonical = {_canonical(copy) for copy in copies}
        if len(copies) == 1:
            deduped.append(copies[0])
        elif len(canonical) == 1:
            identical_duplicate_ids.append(execution_id)
            deduped.append(copies[0])
            findings.append(_finding("DUPLICATE_EXECUTION_ID_DEDUPLICATED", "Identical execution receipt copies were deduplicated", severity="INFO", execution_id=execution_id, actual=len(copies)))
        else:
            conflicting_duplicate_ids.append(execution_id)
            findings.append(_finding("CONFLICTING_DUPLICATE_EXECUTION_ID", "Conflicting receipts share one execution_id", execution_id=execution_id, actual=len(copies)))
    deduped.extend(r for r in rows if not (is_strict_str(r.get("execution_id")) and r.get("execution_id")))

    artifact_uses: list[dict[str, Any]] = []
    artifact_identity_index: dict[tuple[str, str], list[int]] = {}
    for receipt in deduped:
        for artifact in _artifact_entries(receipt):
            use = {"receipt": receipt, "artifact": artifact}
            index = len(artifact_uses)
            identity_keys = []
            artifact_id = artifact.get("artifact_id")
            location = artifact.get("path") or artifact.get("logical_location")
            if is_strict_str(artifact_id) and artifact_id:
                identity_keys.append(("artifact_id", artifact_id))
            if is_strict_str(location) and location:
                identity_keys.append(("location", location))
            if not identity_keys:
                continue
            artifact_uses.append(use)
            for key in identity_keys:
                artifact_identity_index.setdefault(key, []).append(index)

    # Union uses that share either an artifact_id or a logical location. This catches
    # both renamed copies of one artifact and conflicting IDs attached to one path.
    parent = list(range(len(artifact_uses)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for indexes in artifact_identity_index.values():
        for other in indexes[1:]:
            union(indexes[0], other)

    artifact_groups: dict[int, list[dict[str, Any]]] = {}
    for index, use in enumerate(artifact_uses):
        artifact_groups.setdefault(find(index), []).append(use)

    duplicate_artifacts: list[dict[str, Any]] = []
    for uses in artifact_groups.values():
        if len(uses) < 2:
            continue
        first = uses[0]["artifact"]
        key = first.get("artifact_id") or first.get("path") or first.get("logical_location") or "<unknown>"
        fingerprints = {str(use["artifact"].get("sha256") or use["artifact"].get("content_fingerprint") or "") for use in uses}
        execution_ids = sorted({str(use["receipt"].get("execution_id")) for use in uses})
        entry = {"artifact_key": key, "execution_ids": execution_ids, "conflicting_fingerprints": len(fingerprints) > 1}
        duplicate_artifacts.append(entry)
        findings.append(_finding(
            "CONFLICTING_DUPLICATE_ARTIFACT" if len(fingerprints) > 1 else "DUPLICATE_ARTIFACT_REFERENCE",
            "Artifact reference is duplicated" + (" with conflicting content fingerprints" if len(fingerprints) > 1 else ""),
            severity="ERROR" if len(fingerprints) > 1 else "WARNING",
            field="artifact_references", actual=entry,
        ))

    logical_seen: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for receipt in rows:
        logical = _lookup(receipt, "logical_job_id", "trial_id", "logical_trial_id")
        if is_strict_str(logical) and logical:
            logical_seen.setdefault((str(receipt.get("capability")), logical), []).append(receipt)
    duplicate_logical_jobs: list[dict[str, Any]] = []
    conflicting_logical_jobs: list[dict[str, Any]] = []
    for (capability, logical_id), copies in logical_seen.items():
        if len(copies) < 2:
            continue
        result_signatures = {_logical_result_signature(r) for r in copies}
        entry = {"capability": capability, "logical_job_id": logical_id, "execution_ids": [str(r.get("execution_id")) for r in copies]}
        duplicate_logical_jobs.append(entry)
        if len(result_signatures) > 1:
            conflicting_logical_jobs.append(entry)
            findings.append(_finding("CONFLICTING_LOGICAL_JOB", "Multiple attempts for one logical job report conflicting results", field="logical_job_id", actual=entry))
        else:
            findings.append(_finding("DUPLICATE_LOGICAL_JOB", "Multiple execution attempts share one logical job; attempts must not inflate qualified job count", severity="WARNING", field="logical_job_id", actual=entry))

    populations: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for receipt in deduped:
        sig = _population_signature(receipt)
        if sig is not None:
            populations.setdefault(sig, []).append(receipt)
    duplicate_benchmark_populations: list[dict[str, Any]] = []
    for sig, copies in populations.items():
        if len(copies) > 1:
            entry = {"signature": sig, "execution_ids": [str(r.get("execution_id")) for r in copies]}
            duplicate_benchmark_populations.append(entry)
            findings.append(_finding("DUPLICATE_BENCHMARK_POPULATION", "Identical input/seed/family population signature appears multiple times", severity="WARNING", actual=entry))

    has_conflicts = bool(conflicting_duplicate_ids or conflicting_logical_jobs or any(a.get("conflicting_fingerprints") for a in duplicate_artifacts))
    return {
        "has_conflicts": has_conflicts,
        "identical_duplicate_ids": sorted(identical_duplicate_ids),
        "conflicting_duplicate_ids": sorted(conflicting_duplicate_ids),
        "duplicate_logical_jobs": duplicate_logical_jobs,
        "conflicting_logical_jobs": conflicting_logical_jobs,
        "duplicate_artifacts": duplicate_artifacts,
        "duplicate_benchmark_populations": duplicate_benchmark_populations,
        "deduplicated_receipts": deduped,
        "findings": findings,
    }
