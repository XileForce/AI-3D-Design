"""Tests for Track 8C.1 evidence integrity, negative acceptance, and safety defaults."""

from __future__ import annotations

from pathlib import Path

from benchmarks.track8c1.negative_acceptance import run_negative_acceptance_suite
from studio.evidence.provenance import sha256_file
from studio.evidence.redaction import redact
from studio.evidence.schema import ExecutionReceipt, validate_receipt
from studio.evidence.storage import append_receipt, load_receipts, verify_artifact_checksum
from studio.evidence.validation import GateSpec, evaluate_gate


def test_receipt_redaction_strips_secrets_and_serials() -> None:
    raw = {
        "token": "secret123",
        "url": "http://192.168.1.10:8123/api/camera_proxy/cam?token=abc",
        "serial": "0948AB1234567890",
        "note": "Bearer eyJhbGciOiJIUzI1NiJ9.xyz",
    }
    clean = redact(raw)
    assert clean["token"] == "[REDACTED]"
    assert "abc" not in clean["url"]
    assert "192.168.1.10" not in clean["url"]
    assert "0948AB1234567890" not in str(clean["serial"])
    assert "eyJ" not in clean["note"]


def test_receipt_storage_and_disk_checksum(tmp_path: Path) -> None:
    art = tmp_path / "img.bin"
    art.write_bytes(b"hello-world")
    digest = sha256_file(art)
    assert digest is not None

    rec = ExecutionReceipt(
        execution_id="exec-1",
        campaign_id="camp-1",
        capability="live_camera",
        execution_kind="LIVE_CAMERA",
        started_at_utc="2026-12-18T00:00:00+00:00",
        finished_at_utc="2026-12-18T00:00:01+00:00",
        source_revision="abc",
        source_fingerprint="src",
        configuration_fingerprint="cfg",
        input_fingerprint="inp",
        environment_fingerprint="env",
        backend_fingerprint="be",
        execution_status="SUCCEEDED",
        observations={"frame_sha256": digest, "width": 640, "height": 480, "capture_classification": "idle"},
        artifacts=[{"path": str(art), "sha256": digest, "check_on_disk": True}],
    )
    ok, errs = validate_receipt(rec.to_dict())
    assert ok, errs

    log = tmp_path / "registry.jsonl"
    append_receipt(log, rec)
    loaded = load_receipts(log)
    assert len(loaded) == 1

    ok_a, why = verify_artifact_checksum(loaded[0]["artifacts"][0])
    assert ok_a and why == "ok"

    # Tamper artifact on disk
    art.write_bytes(b"tampered")
    ok_b, why_b = verify_artifact_checksum(loaded[0]["artifacts"][0])
    assert not ok_b and "checksum_mismatch" in why_b


def test_gate_never_promotes_weaker_kind() -> None:
    spec = GateSpec(gate_id="E", capability="live_camera", required_kinds=("LIVE_CAMERA",))
    res = evaluate_gate(spec, [{
        "schema_version": 1,
        "execution_id": "exec-2",
        "campaign_id": "camp-1",
        "capability": "live_camera",
        "execution_kind": "SYNTHETIC",
        "started_at_utc": "2026-12-18T00:00:00+00:00",
        "finished_at_utc": "2026-12-18T00:00:01+00:00",
        "source_revision": "abc",
        "source_fingerprint": "src",
        "configuration_fingerprint": "cfg",
        "input_fingerprint": "inp",
        "environment_fingerprint": "env",
        "backend_fingerprint": "be",
        "execution_status": "SUCCEEDED",
        "observations": {},
        "artifacts": [],
        "validation_results": [],
        "failure_reason": None,
        "limitations": [],
    }])
    assert res["status"] == "INVALID_EVIDENCE"


def test_negative_acceptance_detects_all_mutations() -> None:
    out = run_negative_acceptance_suite()
    assert out["mutations_total"] >= 15
    assert out["all_detected"] is True
