"""Memory-bounded streaming helpers for large execution-receipt registries."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterator

from studio.evidence.schema import validate_receipt


def canonical_receipt_bytes(receipt: dict[str, Any]) -> bytes:
    return json.dumps(receipt, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")


def _iter_receipt_records(path: str | Path) -> Iterator[tuple[dict[str, Any], int, str | None]]:
    source = Path(path)
    with source.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            text = line.strip()
            if not text:
                continue
            raw_digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
            try:
                value = json.loads(text)
            except json.JSONDecodeError as exc:
                yield {"__stream_error__": "invalid_json", "line_number": line_number, "error": str(exc)}, line_number, None
                continue
            if not isinstance(value, dict):
                yield {"__stream_error__": "line_not_object", "line_number": line_number, "actual_type": type(value).__name__}, line_number, None
                continue
            yield value, line_number, raw_digest


def iter_receipts_jsonl(path: str | Path) -> Iterator[dict[str, Any]]:
    """Yield unmodified receipt objects one JSONL line at a time."""
    for receipt, _line_number, _raw_digest in _iter_receipt_records(path):
        yield receipt


def load_receipt_document(path: str | Path) -> list[dict[str, Any]]:
    """Load a JSONL registry or a JSON array/object document."""
    source = Path(path)
    first = source.open("r", encoding="utf-8").read(1)
    if first == "[":
        document = json.loads(source.read_text(encoding="utf-8"))
        return [row for row in document if isinstance(row, dict)] if isinstance(document, list) else []
    if first == "{":
        try:
            document = json.loads(source.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return list(iter_receipts_jsonl(source))
        if isinstance(document, dict):
            rows = document.get("receipts", document.get("executions"))
            if isinstance(rows, list):
                return [row for row in rows if isinstance(row, dict)]
            if "execution_id" in document:
                return [document]
        return []
    return list(iter_receipts_jsonl(source))


def check_receipt_stream(path: str | Path, *, campaign_id: str | None = None) -> dict[str, Any]:
    """Incrementally validate schema and duplicate identity in O(distinct receipts) memory."""
    total = 0
    valid = 0
    invalid_rows: list[dict[str, Any]] = []
    stream_errors: list[dict[str, Any]] = []
    execution_index: dict[str, str] = {}
    duplicate_identical = 0
    duplicate_conflicting: list[str] = []
    campaigns: dict[str, int] = defaultdict(int)
    capabilities: dict[str, int] = defaultdict(int)
    logical_jobs: dict[str, set[str]] = defaultdict(set)
    wrong_campaign = 0

    for receipt, line_number, raw_digest in _iter_receipt_records(path):
        total += 1
        if "__stream_error__" in receipt:
            stream_errors.append(dict(receipt))
            continue
        schema_ok, errors = validate_receipt(receipt)
        receipt_campaign = receipt.get("campaign_id")
        capability = str(receipt.get("capability", "unknown"))
        campaigns[str(receipt_campaign)] += 1
        capabilities[capability] += 1
        if campaign_id is not None and receipt_campaign != campaign_id:
            wrong_campaign += 1
            schema_ok = False
            errors = list(errors) + [f"campaign mismatch: expected {campaign_id}"]
        if schema_ok:
            valid += 1
        else:
            invalid_rows.append({"line_number": line_number, "execution_id": receipt.get("execution_id"), "errors": list(errors)})

        execution_id = receipt.get("execution_id")
        if isinstance(execution_id, str) and execution_id:
            digest = raw_digest or hashlib.sha256(canonical_receipt_bytes(receipt)).hexdigest()
            previous = execution_index.get(execution_id)
            if previous is None:
                execution_index[execution_id] = digest
            elif previous == digest:
                duplicate_identical += 1
            elif execution_id not in duplicate_conflicting:
                duplicate_conflicting.append(execution_id)

        job_id = receipt.get("logical_job_id")
        if job_id is None and isinstance(receipt.get("observations"), dict):
            job_id = receipt["observations"].get("logical_job_id")
        if isinstance(job_id, str) and job_id:
            logical_jobs[capability].add(job_id)

    clean = not invalid_rows and not stream_errors and not duplicate_conflicting
    return {
        "path": str(path),
        "total_receipts": total,
        "valid_receipts": valid,
        "invalid_receipts": len(invalid_rows),
        "stream_errors": stream_errors,
        "invalid_rows": invalid_rows[:100],
        "invalid_row_count": len(invalid_rows),
        "duplicate_identical_count": duplicate_identical,
        "duplicate_conflicting_ids": duplicate_conflicting,
        "duplicate_conflicting_count": len(duplicate_conflicting),
        "wrong_campaign_count": wrong_campaign,
        "campaigns": dict(sorted(campaigns.items())),
        "capabilities": dict(sorted(capabilities.items())),
        "logical_job_counts": {key: len(value) for key, value in sorted(logical_jobs.items())},
        "clean": clean,
    }


def group_receipts_by_campaign_and_job(path: str | Path) -> dict[str, Any]:
    """Group stream counters without retaining complete receipt bodies."""
    campaigns: dict[str, dict[str, Any]] = {}
    for receipt in iter_receipts_jsonl(path):
        if "__stream_error__" in receipt:
            continue
        campaign = str(receipt.get("campaign_id", "unknown"))
        capability = str(receipt.get("capability", "unknown"))
        observations = receipt.get("observations") if isinstance(receipt.get("observations"), dict) else {}
        job = receipt.get("logical_job_id", observations.get("logical_job_id", receipt.get("execution_id", "unknown")))
        bucket = campaigns.setdefault(campaign, {"receipts": 0, "capabilities": defaultdict(int), "logical_jobs": set()})
        bucket["receipts"] += 1
        bucket["capabilities"][capability] += 1
        if isinstance(job, str):
            bucket["logical_jobs"].add(job)
    return {
        campaign: {
            "receipts": bucket["receipts"],
            "capabilities": dict(sorted(bucket["capabilities"].items())),
            "logical_job_count": len(bucket["logical_jobs"]),
        }
        for campaign, bucket in sorted(campaigns.items())
    }

def detect_duplicate_receipts(path: str | Path) -> dict[str, Any]:
    """Detect exact and conflicting duplicate execution IDs in one streaming pass."""
    index: dict[str, str] = {}
    identical = 0
    conflicting: list[str] = []
    total = 0
    for receipt, _line_number, raw_digest in _iter_receipt_records(path):
        if "__stream_error__" in receipt:
            continue
        total += 1
        execution_id = receipt.get("execution_id")
        if not isinstance(execution_id, str) or not execution_id:
            continue
        digest = raw_digest or hashlib.sha256(canonical_receipt_bytes(receipt)).hexdigest()
        previous = index.get(execution_id)
        if previous is None:
            index[execution_id] = digest
        elif previous == digest:
            identical += 1
        elif execution_id not in conflicting:
            conflicting.append(execution_id)
    return {
        "total_receipts": total,
        "unique_execution_ids": len(index),
        "identical_duplicate_count": identical,
        "conflicting_duplicate_ids": conflicting,
        "conflicting_duplicate_count": len(conflicting),
    }

