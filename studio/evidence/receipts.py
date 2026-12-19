"""Receipt factory helpers that bind execution provenance at emission time."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from studio.evidence.provenance import (
    backend_fingerprint,
    environment_fingerprint,
    fingerprint_sources,
    git_revision,
    sha256_file,
    sha256_json,
)
from studio.evidence.schema import ExecutionReceipt


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def artifact_entry(path: Path, *, kind: str, check_on_disk: bool = True, role: str = "output") -> dict[str, Any]:
    digest = sha256_file(path)
    if not digest:
        raise FileNotFoundError(f"Cannot hash missing artifact: {path}")
    return {
        "path": str(path),
        "kind": kind,
        "role": role,
        "sha256": digest,
        "size_bytes": path.stat().st_size,
        "check_on_disk": check_on_disk,
    }


def make_receipt(
    *,
    campaign_id: str,
    capability: str,
    execution_kind: str,
    execution_status: str,
    started_at_utc: str,
    finished_at_utc: str | None = None,
    source_paths: list[Path] | None = None,
    configuration: Any = None,
    inputs: Any = None,
    backend_exe: Path | None = None,
    backend_version: str | None = None,
    observations: dict[str, Any] | None = None,
    artifacts: list[dict[str, Any]] | None = None,
    validation_results: list[dict[str, Any]] | None = None,
    failure_reason: str | None = None,
    limitations: list[str] | None = None,
    repo_root: Path | None = None,
) -> ExecutionReceipt:
    return ExecutionReceipt(
        execution_id=f"exec-{uuid.uuid4().hex[:12]}",
        campaign_id=campaign_id,
        capability=capability,
        execution_kind=execution_kind,
        started_at_utc=started_at_utc,
        finished_at_utc=finished_at_utc or utc_now(),
        source_revision=git_revision(repo_root),
        source_fingerprint=fingerprint_sources(source_paths or [], repo_root=repo_root),
        configuration_fingerprint=sha256_json(configuration or {}),
        input_fingerprint=sha256_json(inputs or {}),
        environment_fingerprint=environment_fingerprint(),
        backend_fingerprint=backend_fingerprint(backend_exe, version=backend_version),
        execution_status=execution_status,
        observations=dict(observations or {}),
        artifacts=list(artifacts or []),
        validation_results=list(validation_results or []),
        failure_reason=failure_reason,
        limitations=list(limitations or []),
    )
