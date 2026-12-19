"""Track 8C typed execution receipts, contracts, and independent evidence validation."""

from studio.evidence.campaigns import CampaignManifest, validate_campaign_compatibility
from studio.evidence.compatibility import (
    DEFAULT_CAPABILITY_SOURCES,
    SourceDependencyManifest,
    check_source_compatibility,
    compute_scoped_source_fingerprint,
)
from studio.evidence.contracts import CapabilityContract, ContractRegistry, CrossFieldRule, FieldRule
from studio.evidence.findings import (
    EXIT_CODES as EXIT_CODES_V2,
    GATE_STATUSES_V2,
    STATUS_DEFINITIONS,
    VERIFICATION_LEVELS,
    Finding,
    GateEvaluation,
    resolve_exit_code,
)
from studio.evidence.predicates import (
    Predicate,
    PredicateKind,
    evaluate_predicate,
    is_strict_bool,
    is_strict_int,
    is_strict_number,
    is_strict_str,
    parse_utc_timestamp,
)
from studio.evidence.integrity import ArtifactRecord, DuplicateReport, detect_duplicates, verify_artifact_record
from studio.evidence.lineage import check_event_chronology, validate_lineage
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
from studio.evidence.receipts import make_receipt, make_receipt_v2
from studio.evidence.redaction import redact, redact_string
from studio.evidence.schema import (
    EXECUTION_CLASSES,
    EXIT_CODES,
    GATE_STATUSES,
    REQUIREMENT_STATUSES,
    SCHEMA_VERSION,
    SCHEMA_VERSION_V2,
    SUPPORTED_SCHEMA_VERSIONS,
    ExecutionReceipt,
    ExecutionReceiptV2,
    validate_receipt,
    validate_receipt_v2,
)
from studio.evidence.storage import append_receipt, load_receipts, verify_artifact_checksum, write_receipt
from studio.evidence.validation import GateSpec, evaluate_gate
from studio.evidence.validators import evaluate_contract, evaluate_contracts
from studio.evidence.capabilities import (
    ALL_CONTRACTS,
    GATE_A_TO_Z_CONTRACTS,
    SUBGATE_CONTRACTS,
    build_default_contract_registry,
)

__all__ = [
    "EXECUTION_CLASSES",
    "EXIT_CODES",
    "EXIT_CODES_V2",
    "GATE_STATUSES",
    "GATE_STATUSES_V2",
    "STATUS_DEFINITIONS",
    "VERIFICATION_LEVELS",
    "GateSpec",
    "REQUIREMENT_STATUSES",
    "SCHEMA_VERSION",
    "SCHEMA_VERSION_V2",
    "SUPPORTED_SCHEMA_VERSIONS",
    "ALL_CONTRACTS",
    "ArtifactRecord",
    "CampaignManifest",
    "CapabilityContract",
    "ContractRegistry",
    "CrossFieldRule",
    "ExecutionReceipt",
    "DuplicateReport",
    "DEFAULT_CAPABILITY_SOURCES",
    "ExecutionReceiptV2",
    "FieldRule",
    "Finding",
    "GATE_A_TO_Z_CONTRACTS",
    "GateEvaluation",
    "Predicate",
    "PredicateKind",
    "append_receipt",
    "SUBGATE_CONTRACTS",
    "SourceDependencyManifest",
    "backend_fingerprint",
    "build_default_contract_registry",
    "check_event_chronology",
    "check_source_compatibility",
    "compute_scoped_source_fingerprint",
    "detect_duplicates",
    "environment_fingerprint",
    "evaluate_contract",
    "evaluate_contracts",
    "evaluate_gate",
    "evaluate_predicate",
    "fingerprint_sources",
    "git_dirty_files",
    "git_revision",
    "is_strict_bool",
    "is_strict_int",
    "is_strict_number",
    "is_strict_str",
    "load_receipts",
    "make_receipt",
    "make_receipt_v2",
    "parse_utc_timestamp",
    "redact",
    "redact_string",
    "resolve_exit_code",
    "sha256_bytes",
    "sha256_file",
    "sha256_json",
    "validate_campaign_compatibility",
    "validate_lineage",
    "validate_receipt",
    "validate_receipt_v2",
    "verify_artifact_checksum",
    "verify_artifact_record",
    "write_receipt",
]
