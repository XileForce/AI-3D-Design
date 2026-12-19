"""Layer A receipt emission helper for Track 8C.1 campaigns."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from studio.evidence.receipts import make_receipt
from studio.evidence.registry import DEFAULT_RECEIPT_LOG
from studio.evidence.storage import append_receipt

CAMPAIGN_ID = "track8c1"


def emit_receipt(
    *,
    capability: str,
    execution_kind: str,
    execution_status: str,
    started_at_utc: str,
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
    registry_path: Path | None = None,
) -> dict[str, Any]:
    receipt = make_receipt(
        campaign_id=CAMPAIGN_ID,
        capability=capability,
        execution_kind=execution_kind,
        execution_status=execution_status,
        started_at_utc=started_at_utc,
        source_paths=source_paths,
        configuration=configuration,
        inputs=inputs,
        backend_exe=backend_exe,
        backend_version=backend_version,
        observations=observations,
        artifacts=artifacts,
        validation_results=validation_results,
        failure_reason=failure_reason,
        limitations=limitations,
    )
    return append_receipt(registry_path or DEFAULT_RECEIPT_LOG, receipt)
