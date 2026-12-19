"""Shared immutable-receipt helpers for contract evaluator tests."""

from __future__ import annotations

import copy
import hashlib
from pathlib import Path
from typing import Any


def artifact_file(base_dir: Path, name: str = "artifact.bin", content: bytes = b"artifact") -> dict[str, Any]:
    path = base_dir / name
    path.write_bytes(content)
    return {"path": name, "sha256": hashlib.sha256(content).hexdigest()}


def receipt_for(contract, observations: dict[str, Any], *, execution_id: str = "exec-1", kind: str | None = None,
                artifacts: list[dict[str, Any]] | None = None, limitations: list[str] | None = None,
                status: str = "SUCCEEDED", campaign_id: str = "campaign-1") -> dict[str, Any]:
    return {
        "schema_version": 2,
        "execution_id": execution_id,
        "campaign_id": campaign_id,
        "capability": contract.capability,
        "execution_kind": kind or contract.required_kinds[0],
        "producer": {"name": "pytest-producer", "version": "1.0"},
        "source_revision": "rev",
        "source_fingerprint": "source-fp",
        "configuration_fingerprint": "config-fp",
        "input_fingerprint": "input-fp",
        "environment_fingerprint": "env-fp",
        "backend_fingerprint": "backend-fp",
        "started_at_utc": "2026-01-01T00:00:00Z",
        "finished_at_utc": "2026-01-01T00:00:01Z",
        "execution_status": status,
        "observations": copy.deepcopy(observations),
        "artifact_references": copy.deepcopy(artifacts or []),
        "parent_execution_ids": [],
        "limitations": list(limitations or []),
        "failure_details": None,
    }


def raw_receipt(execution_id: str, observations: dict[str, Any] | None = None, **updates: Any) -> dict[str, Any]:
    row = {
        "schema_version": 2,
        "execution_id": execution_id,
        "campaign_id": "campaign-1",
        "capability": "test_capability",
        "execution_kind": "INTEGRATION_TEST",
        "producer": {"name": "pytest-producer", "version": "1.0"},
        "source_revision": "rev",
        "source_fingerprint": "source-fp",
        "configuration_fingerprint": "config-fp",
        "input_fingerprint": "input-fp",
        "environment_fingerprint": "env-fp",
        "backend_fingerprint": "backend-fp",
        "started_at_utc": "2026-01-01T00:00:00Z",
        "finished_at_utc": "2026-01-01T00:00:01Z",
        "execution_status": "SUCCEEDED",
        "observations": observations or {},
        "artifact_references": [],
        "parent_execution_ids": [],
        "limitations": [],
        "failure_details": None,
    }
    row.update(updates)
    return row
