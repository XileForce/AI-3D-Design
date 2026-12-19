"""Track 8C.1 typed execution receipts and independent evidence validation."""

from studio.evidence.provenance import (
    backend_fingerprint,
    environment_fingerprint,
    fingerprint_sources,
    git_dirty_files,
    git_revision,
    sha256_bytes,
    sha256_file,
    sha256_json,
)
from studio.evidence.redaction import redact, redact_string
from studio.evidence.schema import (
    EXECUTION_CLASSES,
    EXIT_CODES,
    GATE_STATUSES,
    REQUIREMENT_STATUSES,
    SCHEMA_VERSION,
    ExecutionReceipt,
    validate_receipt,
)
from studio.evidence.storage import append_receipt, load_receipts, verify_artifact_checksum, write_receipt
from studio.evidence.validation import GateSpec, evaluate_gate

__all__ = [
    "EXECUTION_CLASSES",
    "EXIT_CODES",
    "GATE_STATUSES",
    "GateSpec",
    "REQUIREMENT_STATUSES",
    "SCHEMA_VERSION",
    "ExecutionReceipt",
    "append_receipt",
    "backend_fingerprint",
    "environment_fingerprint",
    "evaluate_gate",
    "fingerprint_sources",
    "git_dirty_files",
    "git_revision",
    "load_receipts",
    "redact",
    "redact_string",
    "sha256_bytes",
    "sha256_file",
    "sha256_json",
    "validate_receipt",
    "verify_artifact_checksum",
    "write_receipt",
]
