"""Track 8C.1 registry digest convention: LF and CRLF checkouts, content mutations rejected."""
from __future__ import annotations

from pathlib import Path

from studio.evidence.registry_digest import (
    HISTORICAL_CRLF_SHA256,
    LF_CHECKOUT_SHA256,
    canonical_crlf_bytes,
    inspect_registry_bytes,
)

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "reports" / "track8c1_evidence_registry.jsonl"


def _canonical() -> bytes:
    return canonical_crlf_bytes(REGISTRY.read_bytes())


def test_declared_crlf_and_lf_checkouts_match_historical_content():
    canonical = _canonical()
    lf = canonical.replace(b"\r\n", b"\n")
    crlf_report = inspect_registry_bytes(canonical)
    lf_report = inspect_registry_bytes(lf)
    assert crlf_report["matches_declared_convention"]
    assert lf_report["matches_declared_convention"]
    assert crlf_report["raw_sha256"] == HISTORICAL_CRLF_SHA256
    assert lf_report["raw_sha256"] == LF_CHECKOUT_SHA256
    assert crlf_report["canonical_crlf_sha256"] == lf_report["canonical_crlf_sha256"] == HISTORICAL_CRLF_SHA256


def test_registry_rejects_changed_truncated_reordered_mixed_and_missing_newline():
    canonical = _canonical()
    lines = canonical.split(b"\r\n")
    if lines[-1] == b"":
        body = lines[:-1]
    else:
        body = lines
    changed = b"\r\n".join([b'{"tampered":true}'] + body[1:]) + b"\r\n"
    truncated = b"\r\n".join(body[:-1]) + b"\r\n"
    reordered = b"\r\n".join([body[1], body[0], *body[2:]]) + b"\r\n"
    mixed = body[0] + b"\n" + b"\r\n".join(body[1:]) + b"\r\n"
    missing_newline = canonical.rstrip(b"\r\n")
    for payload, reason in (
        (changed, "canonical_digest_mismatch"),
        (truncated, "unexpected_line_count"),
        (reordered, "canonical_digest_mismatch"),
        (mixed, "mixed_line_endings"),
        (missing_newline, "missing_final_newline"),
    ):
        report = inspect_registry_bytes(payload)
        assert not report["matches_declared_convention"]
        assert reason in report["findings"]
