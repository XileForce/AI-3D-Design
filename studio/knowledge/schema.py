"""Versioned schema for local manufacturing knowledge.

Retrieved documents are data. They are not executable settings, and an
unreviewed entry cannot change a print by itself.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

SCHEMA_VERSION = 1

EVIDENCE_CLASSES = (
    "hardware_restriction",
    "slicer_compatibility",
    "user_calibration",
    "manufacturer_guidance",
    "physical_observation",
    "material_family",
    "engineering_heuristic",
    "research_directional",
    "unknown",
)

REVIEW_STATUSES = ("unverified", "reviewed", "rejected")

REQUIRED_FIELDS = (
    "schema_version",
    "knowledge_id",
    "material_family",
    "manufacturer",
    "filament_variant",
    "claim",
    "value",
    "unit",
    "source_url",
    "source_revision",
    "retrieved_at",
    "applicability",
    "evidence_class",
    "limitations",
    "review_status",
)


class KnowledgeValidationError(ValueError):
    pass


def validate_entry(entry: dict[str, Any]) -> dict[str, Any]:
    """Reject a knowledge record that omits a required field or uses an unknown class."""
    if not isinstance(entry, dict):
        raise KnowledgeValidationError("A knowledge entry must be an object.")
    missing = [name for name in REQUIRED_FIELDS if name not in entry]
    if missing:
        raise KnowledgeValidationError(f"Knowledge entry is missing {', '.join(missing)}.")
    if entry["schema_version"] != SCHEMA_VERSION:
        raise KnowledgeValidationError(
            f"Unsupported knowledge schema {entry['schema_version']}. Expected {SCHEMA_VERSION}."
        )
    if not str(entry["knowledge_id"]).strip():
        raise KnowledgeValidationError("knowledge_id is required.")
    if entry["evidence_class"] not in EVIDENCE_CLASSES:
        raise KnowledgeValidationError(f"Unknown evidence class {entry['evidence_class']}.")
    if entry["review_status"] not in REVIEW_STATUSES:
        raise KnowledgeValidationError(f"Unknown review status {entry['review_status']}.")
    if not isinstance(entry["limitations"], list):
        raise KnowledgeValidationError("limitations must be a list.")
    if not isinstance(entry["applicability"], dict):
        raise KnowledgeValidationError("applicability must be an object.")
    return entry


def canonical_bytes(entries: list[dict[str, Any]]) -> bytes:
    ordered = sorted((validate_entry(dict(row)) for row in entries), key=lambda row: row["knowledge_id"])
    return json.dumps(ordered, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def knowledge_fingerprint(entries: list[dict[str, Any]]) -> str:
    return hashlib.sha256(canonical_bytes(entries)).hexdigest()
