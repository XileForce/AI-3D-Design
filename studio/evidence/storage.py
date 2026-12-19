"""Immutable local receipt storage and disk-verified artifact checks."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from studio.evidence.provenance import sha256_file
from studio.evidence.redaction import redact
from studio.evidence.schema import ExecutionReceipt, ExecutionReceiptV2, validate_receipt


def append_receipt(path: Path, receipt: ExecutionReceipt | ExecutionReceiptV2) -> dict[str, Any]:
    raw = redact(receipt.to_dict())
    ok, errs = validate_receipt(raw)
    if not ok:
        raise ValueError(f"Refusing to persist invalid receipt: {errs}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(raw, sort_keys=True, default=str) + "\n")
    return raw


def write_receipt(path: Path, receipt: ExecutionReceipt | ExecutionReceiptV2) -> dict[str, Any]:
    raw = redact(receipt.to_dict())
    ok, errs = validate_receipt(raw)
    if not ok:
        raise ValueError(f"Refusing to persist invalid receipt: {errs}")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(json.dumps(raw, indent=2, sort_keys=True, default=str), encoding="utf-8")
    tmp.replace(path)
    return raw


def load_receipts(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows = []
    if path.suffix.lower() == ".jsonl":
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                rows.append({"_corrupt": True})
    else:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                rows.extend(data)
            elif isinstance(data, dict):
                rows.append(data)
        except (OSError, json.JSONDecodeError):
            rows.append({"_corrupt": True})
    return rows


def verify_artifact_checksum(artifact: dict[str, Any], *, base_dir: Path | None = None) -> tuple[bool, str]:
    """Recompute SHA-256 from disk and compare. Never trusts metadata alone."""
    expected = str(artifact.get("sha256") or "")
    if not expected:
        return False, "missing_expected_sha256"
    raw_path = artifact.get("path") or artifact.get("artifact_path")
    if not raw_path:
        return False, "missing_artifact_path"
    target = Path(raw_path)
    if not target.is_absolute() and base_dir is not None:
        target = base_dir / target
    if not target.is_file():
        return False, f"artifact_missing:{target.name}"
    observed = sha256_file(target)
    if observed is None or observed.lower() != expected.lower():
        return False, f"checksum_mismatch:{target.name}"
    return True, "ok"
