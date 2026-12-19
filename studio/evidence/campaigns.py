"""Campaign manifests and cross-campaign compatibility validation."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from studio.evidence.findings import Finding
from studio.evidence.predicates import is_strict_str, parse_utc_timestamp


@dataclass(frozen=True)
class CampaignManifest:
    campaign_id: str
    protocol_id: str
    protocol_frozen_at_utc: str
    dataset_id: str
    configuration_fingerprint: str
    backend_fingerprint: str
    algorithm_revision: str
    hardware_class: str
    execution_class: str
    scheduled_logical_jobs: list[str] = field(default_factory=list)
    allowed_reuse_campaigns: list[dict[str, Any]] = field(default_factory=list)


def _finding(code: str, message: str, *, severity: str = "ERROR", receipt: dict[str, Any] | None = None,
             field: str | None = None, expected: Any = None, actual: Any = None) -> Finding:
    return Finding(code=code, severity=severity, message=message, field=field, expected=expected,
                   actual=actual, execution_id=(receipt or {}).get("execution_id"))


def _obs(receipt: dict[str, Any]) -> dict[str, Any]:
    return receipt.get("observations") if isinstance(receipt.get("observations"), dict) else {}


def _value(receipt: dict[str, Any], key: str) -> Any:
    obs = _obs(receipt)
    if key in obs:
        return obs[key]
    if key in receipt:
        return receipt[key]
    producer = receipt.get("producer")
    if isinstance(producer, dict) and key in producer:
        return producer[key]
    return None


def _dimension_values(receipt: dict[str, Any], key: str) -> list[Any]:
    value = _value(receipt, key)
    if value is not None:
        return [value]
    # Common naming aliases in provenance records.
    aliases = {
        "protocol_id": ("protocol",),
        "dataset_id": ("dataset", "dataset_version"),
        "algorithm_revision": ("algorithm_version", "algorithm_commit"),
        "hardware_class": ("hardware", "machine_class"),
        "execution_class": ("execution_kind",),
    }.get(key, ())
    for alias in aliases:
        value = _value(receipt, alias)
        if value is not None:
            return [value]
    return []


def _compatible_dimension(receipt: dict[str, Any], key: str, expected: Any, reuse: dict[str, Any] | None) -> tuple[bool, Any]:
    values = _dimension_values(receipt, key)
    if not values:
        # A reuse record may explicitly carry the dimension when old receipts could not.
        if reuse and key in reuse and reuse.get(key) == expected:
            return True, reuse.get(key)
        return False, None
    return any(value == expected for value in values), values[0]


def _reuse_record(manifest: CampaignManifest, campaign_id: str) -> dict[str, Any] | None:
    for record in manifest.allowed_reuse_campaigns:
        if isinstance(record, dict) and record.get("campaign_id") == campaign_id:
            return record
    return None


def validate_campaign_compatibility(
    receipts: list[dict[str, Any]],
    manifest: CampaignManifest,
) -> tuple[bool, list[Finding]]:
    """Validate that receipts belong to one compatible campaign population.

    Retries are lineage attempts, not additional qualified logical jobs. Cross-campaign
    evidence is admissible only through an explicit reuse record whose supplied
    compatibility dimensions match the target manifest.
    """
    findings: list[Finding] = []
    frozen = parse_utc_timestamp(manifest.protocol_frozen_at_utc)
    if frozen is None:
        findings.append(Finding(code="CAMPAIGN_MANIFEST_INVALID", severity="ERROR", message="Manifest protocol freeze timestamp is invalid", field="protocol_frozen_at_utc", actual=manifest.protocol_frozen_at_utc))
        return False, findings

    logical_attempts: dict[str, list[dict[str, Any]]] = {}
    logical_outcomes: dict[str, set[str]] = {}
    expected_dimensions = {
        "protocol_id": manifest.protocol_id,
        "dataset_id": manifest.dataset_id,
        "configuration_fingerprint": manifest.configuration_fingerprint,
        "backend_fingerprint": manifest.backend_fingerprint,
        "algorithm_revision": manifest.algorithm_revision,
        "hardware_class": manifest.hardware_class,
        "execution_class": manifest.execution_class,
    }

    for receipt in [r for r in receipts if isinstance(r, dict)]:
        campaign_id = receipt.get("campaign_id")
        reuse = None
        if campaign_id != manifest.campaign_id:
            reuse = _reuse_record(manifest, str(campaign_id))
            if reuse is None:
                findings.append(_finding("CAMPAIGN_MISMATCH", "Receipt belongs to a different campaign and no explicit compatible reuse record exists", receipt=receipt, field="campaign_id", expected=manifest.campaign_id, actual=campaign_id))
                continue
            if reuse.get("compatible") is False:
                findings.append(_finding("CAMPAIGN_REUSE_INCOMPATIBLE", "Explicit reuse record is marked incompatible", receipt=receipt, field="campaign_id", actual=reuse))
                continue

        receipt_incompatible = False
        for key, expected in expected_dimensions.items():
            compatible, actual = _compatible_dimension(receipt, key, expected, reuse)
            if not compatible:
                receipt_incompatible = True
                findings.append(_finding(
                    "CAMPAIGN_DIMENSION_MISMATCH",
                    f"Receipt does not match campaign {key}",
                    receipt=receipt, field=key, expected=expected, actual=actual,
                ))
        if receipt_incompatible:
            continue

        started = parse_utc_timestamp(receipt.get("started_at_utc"))
        confirmation = "confirmation" in str(receipt.get("capability", "")).lower() or _obs(receipt).get("confirmation") is True
        if confirmation and (started is None or started < frozen):
            findings.append(_finding(
                "PROTOCOL_NOT_FROZEN_BEFORE_EXECUTION",
                "Confirmation execution started before the protocol freeze timestamp",
                receipt=receipt, field="started_at_utc", expected=f">= {manifest.protocol_frozen_at_utc}", actual=receipt.get("started_at_utc"),
            ))

        logical_id = _value(receipt, "logical_job_id") or _value(receipt, "trial_id") or _value(receipt, "logical_trial_id")
        if is_strict_str(logical_id) and logical_id:
            logical_attempts.setdefault(logical_id, []).append(receipt)
            outcome = str(receipt.get("execution_status")) + ":" + str(_value(receipt, "result") or "")
            logical_outcomes.setdefault(logical_id, set()).add(outcome)

    if manifest.scheduled_logical_jobs:
        scheduled = set(manifest.scheduled_logical_jobs)
        unscheduled = sorted(set(logical_attempts) - scheduled)
        missing = sorted(scheduled - set(logical_attempts))
        for logical_id in unscheduled:
            findings.append(Finding(code="LOGICAL_JOB_UNSCHEDULED", severity="ERROR", message="Receipt refers to a logical job outside the campaign schedule", field="logical_job_id", expected=sorted(scheduled), actual=logical_id))
        for logical_id in missing:
            findings.append(Finding(code="LOGICAL_JOB_MISSING", severity="ERROR", message="Scheduled logical job has no compatible execution attempt", field="logical_job_id", actual=logical_id))

    for logical_id, outcomes in logical_outcomes.items():
        if len(outcomes) > 1:
            findings.append(Finding(code="LOGICAL_JOB_CONFLICTING_ATTEMPTS", severity="ERROR", message="Retries for one logical job report conflicting outcomes", field="logical_job_id", actual={"attempts": len(logical_attempts[logical_id]), "outcomes": sorted(outcomes)}))

    for receipt in [r for r in receipts if isinstance(r, dict)]:
        claimed = _value(receipt, "qualified_job_count") or _value(receipt, "unique_qualified_jobs")
        if isinstance(claimed, int) and not isinstance(claimed, bool) and logical_attempts and claimed > len(logical_attempts):
            findings.append(_finding(
                "LOGICAL_JOB_COUNT_INFLATED",
                "Claimed qualified job count exceeds unique logical jobs after retry deduplication",
                receipt=receipt, field="qualified_job_count", expected=len(logical_attempts), actual=claimed,
            ))

    return not findings, findings
