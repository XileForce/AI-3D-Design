"""Schema v1 compatibility and schema v2 strict receipt validation tests."""

from __future__ import annotations

from studio.evidence.receipts import make_receipt_v2
from studio.evidence.schema import (
    SCHEMA_VERSION,
    SCHEMA_VERSION_V2,
    SUPPORTED_SCHEMA_VERSIONS,
    ExecutionReceiptV2,
    validate_receipt,
    validate_receipt_v2,
)


def valid_v1():
    return {
        "schema_version": 1,
        "execution_id": "exec-v1",
        "campaign_id": "camp-v1",
        "capability": "capability",
        "execution_kind": "UNIT_TEST",
        "started_at_utc": "2026-12-18T00:00:00+00:00",
        "finished_at_utc": "2026-12-18T00:00:01+00:00",
        "source_revision": "abc",
        "source_fingerprint": "a" * 64,
        "configuration_fingerprint": "b" * 64,
        "input_fingerprint": "c" * 64,
        "environment_fingerprint": "d" * 64,
        "backend_fingerprint": "e" * 64,
        "execution_status": "SUCCEEDED",
        "observations": {"flag": False, "count": 0, "items": []},
        "artifacts": [],
        "validation_results": [],
        "failure_reason": None,
        "limitations": [],
    }


def valid_v2():
    return {
        "schema_version": 2,
        "execution_id": "exec-v2",
        "campaign_id": "camp-v2",
        "capability": "capability",
        "execution_kind": "REAL_SLICER",
        "producer": {"name": "test-producer", "version": "2.0.0"},
        "source_revision": "abc",
        "source_fingerprint": "a" * 64,
        "configuration_fingerprint": "b" * 64,
        "input_fingerprint": "c" * 64,
        "environment_fingerprint": "d" * 64,
        "backend_fingerprint": "e" * 64,
        "started_at_utc": "2026-12-18T00:00:00Z",
        "finished_at_utc": "2026-12-18T00:00:01Z",
        "execution_status": "SUCCEEDED",
        "observations": {},
        "artifact_references": [],
        "parent_execution_ids": [],
        "limitations": [],
        "failure_details": None,
    }


def test_schema_versions_exported() -> None:
    assert SCHEMA_VERSION == 1
    assert SCHEMA_VERSION_V2 == 2
    assert SUPPORTED_SCHEMA_VERSIONS == (1, 2)


def test_v1_backwards_compatibility_preserves_false_zero_and_empty_values() -> None:
    receipt = valid_v1()
    ok, errors = validate_receipt(receipt)
    assert ok, errors
    # Schema validation must not rewrite or enrich the historical v1 object.
    assert "producer" not in receipt
    assert "artifact_references" not in receipt
    assert receipt["observations"] == {"flag": False, "count": 0, "items": []}


def test_v2_valid_receipt_and_factory_validate() -> None:
    receipt = valid_v2()
    ok, errors = validate_receipt_v2(receipt)
    assert ok, errors
    parsed = ExecutionReceiptV2.from_dict(receipt)
    assert parsed.schema_version == 2
    assert parsed.producer["name"] == "test-producer"

    made = make_receipt_v2(
        campaign_id="camp",
        capability="capability",
        execution_kind="UNIT_TEST",
        execution_status="SUCCEEDED",
        started_at_utc="2026-12-18T00:00:00+00:00",
        finished_at_utc="2026-12-18T00:00:01+00:00",
    ).to_dict()
    ok, errors = validate_receipt(made)
    assert ok, errors


def test_v2_missing_required_metadata_is_not_invented() -> None:
    receipt = valid_v2()
    del receipt["producer"]
    before = dict(receipt)
    ok, errors = validate_receipt_v2(receipt)
    assert not ok
    assert "missing_field:producer" in errors
    assert receipt == before


def test_timestamp_order_and_timezone_required() -> None:
    receipt = valid_v2()
    receipt["started_at_utc"] = "2026-12-18T00:00:02Z"
    ok, errors = validate_receipt(receipt)
    assert not ok
    assert "invalid_timestamp_order:started_after_finished" in errors

    receipt = valid_v2()
    receipt["started_at_utc"] = "2026-12-18T00:00:00"
    ok, errors = validate_receipt(receipt)
    assert not ok
    assert "invalid_timestamp:started_at_utc" in errors


def test_strict_types_reject_bool_int_confusion_bytes_and_invalid_enums() -> None:
    receipt = valid_v2()
    receipt["schema_version"] = True
    ok, errors = validate_receipt(receipt)
    assert not ok and "unsupported_schema_version" in errors

    receipt = valid_v2()
    receipt["execution_id"] = b"exec-v2"
    ok, errors = validate_receipt(receipt)
    assert not ok and "invalid_nonempty_string:execution_id" in errors

    receipt = valid_v2()
    receipt["execution_kind"] = "SYNTHETIC_BUT_PROMOTED"
    ok, errors = validate_receipt(receipt)
    assert not ok and any(e.startswith("invalid_execution_kind") for e in errors)

    receipt = valid_v2()
    receipt["execution_status"] = "SUCCESS"
    ok, errors = validate_receipt(receipt)
    assert not ok and any(e.startswith("invalid_execution_status") for e in errors)


def test_strict_collection_types_and_artifact_shape() -> None:
    receipt = valid_v2()
    receipt["observations"] = []
    ok, errors = validate_receipt(receipt)
    assert not ok and "observations_not_dict" in errors

    receipt = valid_v2()
    receipt["artifact_references"] = [{"path": "x.bin", "sha256": "not-a-sha"}]
    ok, errors = validate_receipt(receipt)
    assert not ok and "artifact_references_0_missing_or_invalid_sha256" in errors

    receipt = valid_v2()
    receipt["parent_execution_ids"] = [""]
    ok, errors = validate_receipt(receipt)
    assert not ok and "parent_execution_ids_0_not_nonempty_string" in errors

    receipt = valid_v2()
    receipt["limitations"] = "none"
    ok, errors = validate_receipt(receipt)
    assert not ok and "limitations_not_list" in errors


def test_non_finite_and_non_json_observation_values_rejected() -> None:
    receipt = valid_v2()
    receipt["observations"] = {"measurement": float("nan")}
    ok, errors = validate_receipt(receipt)
    assert not ok and "observations.measurement_non_finite_number" in errors

    receipt = valid_v2()
    receipt["observations"] = {"blob": b"raw"}
    ok, errors = validate_receipt(receipt)
    assert not ok and any(e.startswith("observations.blob_non_json_type") for e in errors)

    receipt = valid_v2()
    receipt["observations"] = {"tuple": (1, 2)}
    ok, errors = validate_receipt(receipt)
    assert not ok and any(e.startswith("observations.tuple_non_json_type") for e in errors)


def test_non_object_and_unsupported_schema_rejected() -> None:
    ok, errors = validate_receipt_v2([])
    assert not ok and errors == ["receipt_not_object"]
    ok, errors = validate_receipt({"schema_version": 3})
    assert not ok and errors == ["unsupported_schema_version:3"]
