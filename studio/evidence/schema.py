"""Typed execution receipt schemas and status enums for Track 8C evidence integrity."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any

from studio.evidence.predicates import is_strict_int, is_strict_str, parse_utc_timestamp

SCHEMA_VERSION = 1
SCHEMA_VERSION_V2 = 2
SUPPORTED_SCHEMA_VERSIONS = (1, 2)

EXECUTION_CLASSES = (
    "UNIT_TEST",
    "INTEGRATION_TEST",
    "SYNTHETIC",
    "REPLAY",
    "LIVE_TELEMETRY",
    "LIVE_CAMERA",
    "LOCAL_MODEL_INFERENCE",
    "REAL_SLICER",
    "PHYSICAL_MANUFACTURING",
    "HUMAN_FEEDBACK",
)

EXECUTION_STATUSES = ("SUCCEEDED", "FAILED", "BLOCKED", "ABORTED")

REQUIREMENT_STATUSES = (
    "NOT_STARTED",
    "IN_PROGRESS",
    "IMPLEMENTED_UNVERIFIED",
    "SYNTHETIC_VERIFIED",
    "REPLAY_VERIFIED",
    "LIVE_HARDWARE_VERIFIED",
    "REAL_SLICER_VERIFIED",
    "PHYSICAL_OUTCOME_VERIFIED",
    "PARTIAL",
    "BLOCKED_DEPENDENCY",
    "FAILED_VALIDATION",
    "INVALID_EVIDENCE",
)

GATE_STATUSES = (
    "PASS",
    "PASS_WITH_LIMITATIONS",
    "PARTIAL",
    "FAIL",
    "BLOCKED_DEPENDENCY",
    "PENDING_REAL_PHYSICAL_PRINT",
    "INVALID_EVIDENCE",
)

EXIT_CODES = {
    "PASS": 0,
    "VALIDATION_FAILED": 1,
    "DEPENDENCY_UNAVAILABLE": 2,
    "EVIDENCE_MISSING_OR_INCOMPATIBLE": 3,
    "POPULATION_INCOMPLETE": 4,
    "INTERNAL_ERROR": 5,
}

REQUIRED_RECEIPT_FIELDS = (
    "schema_version",
    "execution_id",
    "campaign_id",
    "capability",
    "execution_kind",
    "started_at_utc",
    "finished_at_utc",
    "source_revision",
    "source_fingerprint",
    "configuration_fingerprint",
    "input_fingerprint",
    "environment_fingerprint",
    "backend_fingerprint",
    "execution_status",
    "observations",
    "artifacts",
    "validation_results",
    "failure_reason",
    "limitations",
)

REQUIRED_RECEIPT_FIELDS_V2 = (
    "schema_version",
    "execution_id",
    "campaign_id",
    "capability",
    "execution_kind",
    "producer",
    "source_revision",
    "source_fingerprint",
    "configuration_fingerprint",
    "input_fingerprint",
    "environment_fingerprint",
    "backend_fingerprint",
    "started_at_utc",
    "finished_at_utc",
    "execution_status",
    "observations",
    "artifact_references",
    "parent_execution_ids",
    "limitations",
    "failure_details",
)


@dataclass
class ExecutionReceipt:
    execution_id: str
    campaign_id: str
    capability: str
    execution_kind: str
    started_at_utc: str
    finished_at_utc: str
    source_revision: str
    source_fingerprint: str
    configuration_fingerprint: str
    input_fingerprint: str
    environment_fingerprint: str
    backend_fingerprint: str
    execution_status: str  # SUCCEEDED | FAILED | BLOCKED | ABORTED
    observations: dict[str, Any] = field(default_factory=dict)
    artifacts: list[dict[str, Any]] = field(default_factory=list)
    validation_results: list[dict[str, Any]] = field(default_factory=list)
    failure_reason: str | None = None
    limitations: list[str] = field(default_factory=list)
    schema_version: int = SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ExecutionReceipt":
        known = {k: data[k] for k in REQUIRED_RECEIPT_FIELDS if k in data}
        return cls(**known)


@dataclass
class ExecutionReceiptV2:
    """Schema v2 receipt with explicit producer and lineage metadata.

    The schema validates what is present; it never invents or backfills metadata
    absent from historical v1 receipts.
    """

    execution_id: str
    campaign_id: str
    capability: str
    execution_kind: str
    producer: dict[str, Any]
    source_revision: str
    source_fingerprint: str
    configuration_fingerprint: str
    input_fingerprint: str
    environment_fingerprint: str
    backend_fingerprint: str
    started_at_utc: str
    finished_at_utc: str
    execution_status: str
    observations: dict[str, Any] = field(default_factory=dict)
    artifact_references: list[dict[str, Any]] = field(default_factory=list)
    parent_execution_ids: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    failure_details: dict[str, Any] | None = None
    schema_version: int = SCHEMA_VERSION_V2

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ExecutionReceiptV2":
        known = {k: data[k] for k in REQUIRED_RECEIPT_FIELDS_V2 if k in data}
        return cls(**known)


def _valid_sha256_text(value: Any) -> bool:
    return is_strict_str(value) and len(value) == 64 and all(c in "0123456789abcdefABCDEF" for c in value)


def _require_nonempty_string(data: dict[str, Any], key: str, errors: list[str]) -> None:
    if not is_strict_str(data.get(key)) or not data.get(key).strip():
        errors.append(f"invalid_nonempty_string:{key}")


def _validate_timestamps(data: dict[str, Any], errors: list[str]) -> None:
    start = parse_utc_timestamp(data.get("started_at_utc"))
    finish = parse_utc_timestamp(data.get("finished_at_utc"))
    if start is None:
        errors.append("invalid_timestamp:started_at_utc")
    if finish is None:
        errors.append("invalid_timestamp:finished_at_utc")
    if start is not None and finish is not None and start > finish:
        errors.append("invalid_timestamp_order:started_after_finished")


def _validate_identity_and_enums(data: dict[str, Any], errors: list[str]) -> None:
    for key in (
        "execution_id", "campaign_id", "capability", "execution_kind", "source_revision",
        "source_fingerprint", "configuration_fingerprint", "input_fingerprint",
        "environment_fingerprint", "backend_fingerprint", "execution_status",
    ):
        value = data.get(key)
        if not isinstance(value, str) or not value.strip():
            errors.append(f"invalid_nonempty_string:{key}")
    if data.get("execution_kind") not in EXECUTION_CLASSES:
        errors.append(f"invalid_execution_kind:{data.get('execution_kind')}")
    if data.get("execution_status") not in EXECUTION_STATUSES:
        errors.append(f"invalid_execution_status:{data.get('execution_status')}")


def _validate_artifact_entries(entries: Any, field_name: str, errors: list[str]) -> None:
    if not isinstance(entries, list) or isinstance(entries, (str, bytes, bytearray)):
        errors.append(f"{field_name}_not_list")
        return
    for i, art in enumerate(entries):
        if not isinstance(art, dict):
            errors.append(f"{field_name}_{i}_not_object")
            continue
        path = art.get("path") or art.get("artifact_path")
        if not is_strict_str(path) or not path.strip():
            errors.append(f"{field_name}_{i}_missing_path")
        if not _valid_sha256_text(art.get("sha256")):
            errors.append(f"{field_name}_{i}_missing_or_invalid_sha256")
        _validate_json_compatible(art, f"{field_name}_{i}", errors)


def _validate_string_list(value: Any, field_name: str, errors: list[str], *, allow_empty_items: bool = False) -> None:
    if not isinstance(value, list) or isinstance(value, (str, bytes, bytearray)):
        errors.append(f"{field_name}_not_list")
        return
    for i, item in enumerate(value):
        if not is_strict_str(item) or (not allow_empty_items and not item.strip()):
            errors.append(f"{field_name}_{i}_not_nonempty_string")


def _validate_json_compatible(value: Any, field_name: str, errors: list[str], *, _depth: int = 0) -> None:
    """Reject non-JSON evidence values, including bytes, tuples, NaN, and infinity."""
    stack: list[tuple[Any, str, int]] = [(value, field_name, _depth)]
    while stack:
        current, name, depth = stack.pop()
        if depth > 100:
            errors.append(f"{name}_too_deep")
            continue
        if current is None or isinstance(current, bool) or (isinstance(current, int) and not isinstance(current, bool)) or isinstance(current, str):
            continue
        if isinstance(current, float):
            if not math.isfinite(current):
                errors.append(f"{name}_non_finite_number")
            continue
        if isinstance(current, list):
            for index in range(len(current) - 1, -1, -1):
                stack.append((current[index], f"{name}_{index}", depth + 1))
            continue
        if isinstance(current, dict):
            items = list(current.items())
            for key, item in reversed(items):
                if not isinstance(key, str):
                    errors.append(f"{name}_non_string_dict_key")
                    continue
                stack.append((item, f"{name}.{key}", depth + 1))
            continue
        errors.append(f"{name}_non_json_type:{type(current).__name__}")


def _validate_v1(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    for key in REQUIRED_RECEIPT_FIELDS:
        if key not in data:
            errors.append(f"missing_field:{key}")
    if data.get("schema_version") != SCHEMA_VERSION or not is_strict_int(data.get("schema_version")):
        errors.append("unsupported_schema_version")
    _validate_identity_and_enums(data, errors)
    _validate_timestamps(data, errors)
    if not isinstance(data.get("observations"), dict) or isinstance(data.get("observations"), (str, bytes, bytearray)):
        errors.append("observations_not_dict")
    else:
        _validate_json_compatible(data.get("observations"), "observations", errors)
    _validate_artifact_entries(data.get("artifacts"), "artifacts", errors)
    if not isinstance(data.get("validation_results"), list):
        errors.append("validation_results_not_list")
    elif any(not isinstance(item, dict) for item in data.get("validation_results", [])):
        errors.append("validation_results_items_not_dict")
    else:
        _validate_json_compatible(data.get("validation_results"), "validation_results", errors)
    if data.get("failure_reason") is not None and not is_strict_str(data.get("failure_reason")):
        errors.append("failure_reason_not_string_or_null")
    _validate_string_list(data.get("limitations"), "limitations", errors)
    return errors


def _validate_v2(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    for key in REQUIRED_RECEIPT_FIELDS_V2:
        if key not in data:
            errors.append(f"missing_field:{key}")
    if data.get("schema_version") != SCHEMA_VERSION_V2 or not is_strict_int(data.get("schema_version")):
        errors.append("unsupported_schema_version")
    _validate_identity_and_enums(data, errors)
    _validate_timestamps(data, errors)
    if not isinstance(data.get("producer"), dict) or not data.get("producer"):
        errors.append("producer_not_nonempty_dict")
    else:
        _validate_json_compatible(data.get("producer"), "producer", errors)
        name = data["producer"].get("name")
        version = data["producer"].get("version")
        if not is_strict_str(name) or not name.strip():
            errors.append("producer_missing_nonempty_name")
        if not is_strict_str(version) or not version.strip():
            errors.append("producer_missing_nonempty_version")
    if not isinstance(data.get("observations"), dict):
        errors.append("observations_not_dict")
    else:
        _validate_json_compatible(data.get("observations"), "observations", errors)
    _validate_artifact_entries(data.get("artifact_references"), "artifact_references", errors)
    _validate_string_list(data.get("parent_execution_ids"), "parent_execution_ids", errors)
    _validate_string_list(data.get("limitations"), "limitations", errors)
    if data.get("failure_details") is not None and not isinstance(data.get("failure_details"), dict):
        errors.append("failure_details_not_dict_or_null")
    elif data.get("failure_details") is not None:
        _validate_json_compatible(data.get("failure_details"), "failure_details", errors)
    return errors


def validate_receipt_v2(data: Any) -> tuple[bool, list[str]]:
    """Strictly validate either supported receipt schema without mutation/backfill."""
    if not isinstance(data, dict):
        return False, ["receipt_not_object"]
    version = data.get("schema_version")
    if version == SCHEMA_VERSION:
        errors = _validate_v1(data)
    elif version == SCHEMA_VERSION_V2:
        errors = _validate_v2(data)
    else:
        errors = [f"unsupported_schema_version:{version!r}"]
    return not errors, errors


def validate_receipt(data: Any) -> tuple[bool, list[str]]:
    """Backwards-compatible validator dispatching on schema_version (v1 or v2)."""
    return validate_receipt_v2(data)
