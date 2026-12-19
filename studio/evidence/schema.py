"""Typed execution receipt schema and status enums for Track 8C.1 evidence integrity."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

SCHEMA_VERSION = 1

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


def validate_receipt(data: Any) -> tuple[bool, list[str]]:
    errors: list[str] = []
    if not isinstance(data, dict):
        return False, ["receipt_not_object"]
    for key in REQUIRED_RECEIPT_FIELDS:
        if key not in data:
            errors.append(f"missing_field:{key}")
    if data.get("schema_version") != SCHEMA_VERSION:
        errors.append("unsupported_schema_version")
    if data.get("execution_kind") not in EXECUTION_CLASSES:
        errors.append(f"invalid_execution_kind:{data.get('execution_kind')}")
    if data.get("execution_status") not in {"SUCCEEDED", "FAILED", "BLOCKED", "ABORTED"}:
        errors.append(f"invalid_execution_status:{data.get('execution_status')}")
    if not isinstance(data.get("observations"), dict):
        errors.append("observations_not_dict")
    if not isinstance(data.get("artifacts"), list):
        errors.append("artifacts_not_list")
    else:
        for i, art in enumerate(data["artifacts"]):
            if not isinstance(art, dict) or not art.get("sha256"):
                errors.append(f"artifact_{i}_missing_sha256")
    if not isinstance(data.get("validation_results"), list):
        errors.append("validation_results_not_list")
    if not isinstance(data.get("limitations"), list):
        errors.append("limitations_not_list")
    return not errors, errors
