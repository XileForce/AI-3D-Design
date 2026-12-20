"""Scoped digest convention for the immutable Track 8C.1 evidence registry.

The historical pin is the SHA-256 of the original CRLF bytes. Git may check the
same 40 JSONL records out as LF. Verification therefore reports the raw checkout
digest separately from the declared CRLF convention digest. Content changes,
truncation, missing final newline, reordered lines, and mixed endings are
rejected. Unrelated artifacts are not normalized.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

REGISTRY_RELATIVE = "reports/track8c1_evidence_registry.jsonl"
DECLARED_CONVENTION = "CRLF"
HISTORICAL_CRLF_SHA256 = "1ed3b29d33ff7550814a73cc012931af4965c181bfa6cec081270a6318cb1e78"
LF_CHECKOUT_SHA256 = "2adff8694eb6cb7ff193bc211c5a05308b939c574abe14e64aa856e6dcd58264"
EXPECTED_LINE_COUNT = 40


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _line_ending_kind(data: bytes) -> str:
    if b"\r\n" in data and b"\n" in data.replace(b"\r\n", b""):
        return "MIXED"
    if b"\r\n" in data:
        if b"\r" in data.replace(b"\r\n", b""):
            return "MIXED"
        return "CRLF"
    if b"\n" in data:
        return "LF"
    if b"\r" in data:
        return "CR"
    return "NONE"


def canonical_crlf_bytes(data: bytes) -> bytes:
    text = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return text.replace(b"\n", b"\r\n")


def inspect_registry_bytes(data: bytes) -> dict[str, Any]:
    findings: list[str] = []
    ending = _line_ending_kind(data)
    if ending == "MIXED":
        findings.append("mixed_line_endings")
    if ending in {"CR", "NONE"}:
        findings.append("unsupported_line_endings")
    if not data.endswith(b"\n") and not data.endswith(b"\r\n"):
        findings.append("missing_final_newline")
    canonical = canonical_crlf_bytes(data)
    lines = [line for line in canonical.split(b"\r\n") if line != b""]
    if data.endswith(b"\n") or data.endswith(b"\r\n"):
        # split keeps a trailing empty field after the final newline
        raw_lines = canonical.split(b"\r\n")
        if raw_lines and raw_lines[-1] == b"":
            lines = raw_lines[:-1]
    if len(lines) != EXPECTED_LINE_COUNT:
        findings.append("unexpected_line_count")
    if any(line.strip() == b"" for line in lines):
        findings.append("blank_record")
    canonical_sha = sha256_bytes(canonical)
    if canonical_sha != HISTORICAL_CRLF_SHA256:
        findings.append("canonical_digest_mismatch")
    raw_sha = sha256_bytes(data)
    return {
        "path": REGISTRY_RELATIVE,
        "declared_convention": DECLARED_CONVENTION,
        "raw_sha256": raw_sha,
        "raw_line_endings": ending,
        "canonical_crlf_sha256": canonical_sha,
        "historical_crlf_sha256": HISTORICAL_CRLF_SHA256,
        "lf_checkout_sha256": LF_CHECKOUT_SHA256,
        "line_count": len(lines),
        "raw_matches_historical_crlf": raw_sha == HISTORICAL_CRLF_SHA256,
        "raw_matches_lf_checkout": raw_sha == LF_CHECKOUT_SHA256,
        "matches_declared_convention": not findings,
        "findings": findings,
    }


def inspect_registry_file(path: Path) -> dict[str, Any]:
    return inspect_registry_bytes(path.read_bytes())
