"""Strict semantic predicate coverage for every Track 8C.2 predicate kind."""

from __future__ import annotations

import math
from pathlib import Path

from studio.evidence.contracts import CapabilityContract, CrossFieldRule, FieldRule
from studio.evidence.predicates import (
    Predicate,
    PredicateKind,
    evaluate_predicate,
    is_strict_bool,
    is_strict_int,
    is_strict_number,
    is_strict_str,
    parse_utc_timestamp,
)
from studio.evidence.provenance import sha256_file
from studio.evidence.findings import resolve_exit_code
from studio.evidence.validators import evaluate_contract


def ok(kind: PredicateKind, value, **kwargs):
    passed, finding = evaluate_predicate(Predicate(kind, **kwargs), value)
    assert passed, finding


def bad(kind: PredicateKind, value, **kwargs):
    passed, finding = evaluate_predicate(Predicate(kind, **kwargs), value)
    assert not passed
    assert finding is not None
    return finding


def test_strict_type_helpers_and_timestamp_parser() -> None:
    assert is_strict_bool(True)
    assert not is_strict_bool(1)
    assert is_strict_int(1)
    assert not is_strict_int(True)
    assert is_strict_number(1)
    assert is_strict_number(1.5)
    assert not is_strict_number(True)
    assert not is_strict_number(math.nan)
    assert not is_strict_number(math.inf)
    assert is_strict_str("x")
    assert not is_strict_str(b"x")
    assert parse_utc_timestamp("2026-12-18T00:00:00Z") is not None
    assert parse_utc_timestamp("2026-12-18T00:00:00+00:00") is not None
    assert parse_utc_timestamp("2026-12-18T00:00:00") is None
    assert parse_utc_timestamp(123) is None


def test_required_presence_is_not_truthiness() -> None:
    ok(PredicateKind.REQUIRED, False)
    ok(PredicateKind.REQUIRED, 0)
    ok(PredicateKind.REQUIRED, [])
    passed, finding = evaluate_predicate(Predicate(PredicateKind.REQUIRED), None, context={"field_present": False})
    assert not passed and finding is not None


def test_boolean_equals_and_not_equals_are_strict() -> None:
    ok(PredicateKind.STRICT_BOOLEAN, False)
    bad(PredicateKind.STRICT_BOOLEAN, 1)
    bad(PredicateKind.STRICT_BOOLEAN, "true")
    ok(PredicateKind.EQUALS, 1, expected=1)
    bad(PredicateKind.EQUALS, True, expected=1)
    ok(PredicateKind.NOT_EQUALS, False, expected=1)
    bad(PredicateKind.NOT_EQUALS, True, expected=True)


def test_integer_and_finite_number_predicates_reject_bool_nan_and_inf() -> None:
    ok(PredicateKind.POSITIVE_INTEGER, 3)
    bad(PredicateKind.POSITIVE_INTEGER, 0)
    bad(PredicateKind.POSITIVE_INTEGER, True)
    ok(PredicateKind.NONNEGATIVE_INTEGER, 0)
    bad(PredicateKind.NONNEGATIVE_INTEGER, -1)
    bad(PredicateKind.NONNEGATIVE_INTEGER, False)
    ok(PredicateKind.FINITE_NUMBER, -2.5)
    bad(PredicateKind.FINITE_NUMBER, math.nan)
    bad(PredicateKind.FINITE_NUMBER, math.inf)
    bad(PredicateKind.FINITE_NUMBER, False)


def test_numeric_range() -> None:
    ok(PredicateKind.NUMERIC_RANGE, 5, minimum=1, maximum=10)
    ok(PredicateKind.NUMERIC_RANGE, 1, expected=(1, 10))
    bad(PredicateKind.NUMERIC_RANGE, 0, minimum=1, maximum=10)
    bad(PredicateKind.NUMERIC_RANGE, 11, minimum=1, maximum=10)
    bad(PredicateKind.NUMERIC_RANGE, True, minimum=0, maximum=1)
    bad(PredicateKind.NUMERIC_RANGE, math.nan, minimum=0, maximum=1)


def test_strings_collections_enums_and_subsets() -> None:
    ok(PredicateKind.NONEMPTY_STRING, "abc")
    bad(PredicateKind.NONEMPTY_STRING, "  ")
    bad(PredicateKind.NONEMPTY_STRING, b"abc")
    ok(PredicateKind.NONEMPTY_COLLECTION, [1])
    ok(PredicateKind.NONEMPTY_COLLECTION, {"a": 1})
    bad(PredicateKind.NONEMPTY_COLLECTION, [])
    bad(PredicateKind.NONEMPTY_COLLECTION, "abc")

    ok(PredicateKind.ALLOWED_ENUM, "REAL_SLICER", values=("REAL_SLICER", "LIVE_CAMERA"))
    bad(PredicateKind.ALLOWED_ENUM, "SYNTHETIC", values=("REAL_SLICER",))
    bad(PredicateKind.ALLOWED_ENUM, True, values=(1,))

    ok(PredicateKind.REQUIRED_SUBSET, ["a", "b", "c"], required=("a", "b"))
    bad(PredicateKind.REQUIRED_SUBSET, ["a"], required=("a", "b"))
    bad(PredicateKind.REQUIRED_SUBSET, "abc", required=("a",))

    ok(PredicateKind.UNIQUE_COLLECTION, [1, {"a": 2}, "x"])
    bad(PredicateKind.UNIQUE_COLLECTION, [{"a": 2}, {"a": 2}])
    bad(PredicateKind.UNIQUE_COLLECTION, b"aa")


def test_population_predicates_require_integer_counts_and_collections() -> None:
    ok(PredicateKind.EXACT_POPULATION, [1, 2], expected=2)
    bad(PredicateKind.EXACT_POPULATION, [1], expected=2)
    bad(PredicateKind.EXACT_POPULATION, [1, 2], expected=True)
    ok(PredicateKind.MINIMUM_POPULATION, [1, 2, 3], expected=2)
    bad(PredicateKind.MINIMUM_POPULATION, [1], expected=2)
    bad(PredicateKind.MINIMUM_POPULATION, "abc", expected=2)


def test_artifact_exists_and_checksum_recomputed(tmp_path: Path) -> None:
    artifact = tmp_path / "artifact.bin"
    artifact.write_bytes(b"evidence")
    digest = sha256_file(artifact)
    entry = {"path": str(artifact), "sha256": digest}

    ok(PredicateKind.ARTIFACT_EXISTS, entry)
    ok(PredicateKind.ARTIFACT_CHECKSUM_MATCHES, entry)
    artifact.write_bytes(b"tampered")
    bad(PredicateKind.ARTIFACT_CHECKSUM_MATCHES, entry)
    bad(PredicateKind.ARTIFACT_EXISTS, {"path": str(tmp_path / "missing.bin")})
    bad(PredicateKind.ARTIFACT_CHECKSUM_MATCHES, {"path": str(artifact), "sha256": "z" * 64})


def test_source_execution_kind_and_timestamp_order_predicates() -> None:
    ok(PredicateKind.SOURCE_COMPATIBLE, "abc", expected="abc")
    bad(PredicateKind.SOURCE_COMPATIBLE, "def", expected="abc")
    ok(PredicateKind.EXECUTION_KIND_MATCHES, "REAL_SLICER", values=("REAL_SLICER",))
    bad(PredicateKind.EXECUTION_KIND_MATCHES, "SYNTHETIC", values=("REAL_SLICER",))
    ordered = {"started_at_utc": "2026-12-18T00:00:00Z", "finished_at_utc": "2026-12-18T00:00:01Z"}
    reversed_order = {"started_at_utc": "2026-12-18T00:00:02Z", "finished_at_utc": "2026-12-18T00:00:01Z"}
    ok(PredicateKind.TIMESTAMP_ORDER_VALID, ordered)
    bad(PredicateKind.TIMESTAMP_ORDER_VALID, reversed_order)
    bad(PredicateKind.TIMESTAMP_ORDER_VALID, {"started_at_utc": "2026-12-18T00:00:00", "finished_at_utc": "2026-12-18T00:00:01Z"})


def test_observations_consistent_detects_semantic_falsehoods() -> None:
    ok(PredicateKind.OBSERVATIONS_CONSISTENT, {"total": 3, "successes": 2, "confidence": 0.5})
    bad(PredicateKind.OBSERVATIONS_CONSISTENT, {"total": 1, "successes": 2})
    bad(PredicateKind.OBSERVATIONS_CONSISTENT, {"confidence": 1.2})
    bad(PredicateKind.OBSERVATIONS_CONSISTENT, {"value": math.inf})
    bad(PredicateKind.OBSERVATIONS_CONSISTENT, {"blob": b"raw"})


def test_reconstructed_metric_matches_independent_recomputation() -> None:
    source = {"values": [1.0, 2.0, 3.0]}
    context = {
        "source_data": source,
        "reconstructors": {"mean": lambda data: sum(data["values"]) / len(data["values"])},
    }
    passed, finding = evaluate_predicate(
        Predicate(PredicateKind.RECONSTRUCTED_METRIC_MATCHES, metric="mean"), 2.0, context=context
    )
    assert passed, finding
    passed, finding = evaluate_predicate(
        Predicate(PredicateKind.RECONSTRUCTED_METRIC_MATCHES, metric="mean"), 2.1, context=context
    )
    assert not passed and finding is not None
    bad(PredicateKind.RECONSTRUCTED_METRIC_MATCHES, 2.0, metric="mean")


def _receipt(observations, *, execution_id="exec-semantic"):
    return {
        "schema_version": 1,
        "execution_id": execution_id,
        "campaign_id": "camp",
        "capability": "semantic_capability",
        "execution_kind": "UNIT_TEST",
        "started_at_utc": "2026-12-18T00:00:00+00:00",
        "finished_at_utc": "2026-12-18T00:00:01+00:00",
        "source_revision": "abc",
        "source_fingerprint": "src",
        "configuration_fingerprint": "cfg",
        "input_fingerprint": "inp",
        "environment_fingerprint": "env",
        "backend_fingerprint": "backend",
        "execution_status": "SUCCEEDED",
        "observations": observations,
        "artifacts": [],
        "validation_results": [],
        "failure_reason": None,
        "limitations": [],
    }


def test_cross_field_rules_and_false_boolean_are_acceptance_failures() -> None:
    def denominator_rule(obs, context):
        total, successes = obs.get("total"), obs.get("successes")
        if is_strict_int(total) and is_strict_int(successes) and successes <= total:
            return True, "ok"
        return False, "success count exceeds denominator"

    contract = CapabilityContract(
        gate_id="T",
        capability="semantic_capability",
        title="semantic test",
        version="2.0.0",
        required_kinds=("UNIT_TEST",),
        field_rules=(
            FieldRule("hybrid_actual_invoked", Predicate(PredicateKind.STRICT_BOOLEAN)),
            FieldRule("total", Predicate(PredicateKind.POSITIVE_INTEGER)),
        ),
        cross_field_rules=(CrossFieldRule("denominator", denominator_rule),),
    )
    good = evaluate_contract(contract, [_receipt({"hybrid_actual_invoked": True, "total": 2, "successes": 2})])
    assert good.status == "PASS", good.format_explanation()

    falsehood = evaluate_contract(contract, [_receipt({"hybrid_actual_invoked": 1, "total": 1, "successes": 2})])
    assert falsehood.status == "INVALID_EVIDENCE"
    codes = {f.code for f in falsehood.findings}
    assert "PREDICATE_STRICT_BOOLEAN_FAILED" in codes
    assert any(code.startswith("CROSS_FIELD_RULE_FAILED") for code in codes)


def test_duplicate_execution_ids_never_inflate_valid_population() -> None:
    contract = CapabilityContract(
        gate_id="D",
        capability="semantic_capability",
        title="duplicates",
        version="2.0.0",
        required_kinds=("UNIT_TEST",),
        field_rules=(FieldRule("hybrid_actual_invoked", Predicate(PredicateKind.STRICT_BOOLEAN)),),
        min_receipts=2,
    )
    receipt = _receipt({"hybrid_actual_invoked": True})
    identical = evaluate_contract(contract, [receipt, dict(receipt)])
    assert identical.status == "PARTIAL"
    assert identical.valid_receipt_count == 1

    conflicting = dict(receipt)
    conflicting["observations"] = {"hybrid_actual_invoked": False}
    conflict_result = evaluate_contract(contract, [receipt, conflicting])
    assert conflict_result.status == "INVALID_EVIDENCE"
    assert conflict_result.valid_receipt_count == 0
    assert any(f.code == "CONFLICTING_DUPLICATE_EXECUTION_ID" for f in conflict_result.findings)

def test_invalid_evidence_dominates_even_when_another_receipt_passes() -> None:
    contract = CapabilityContract(
        gate_id="I",
        capability="semantic_capability",
        title="integrity dominance",
        version="2.0.0",
        required_kinds=("UNIT_TEST",),
        field_rules=(FieldRule("hybrid_actual_invoked", Predicate(PredicateKind.STRICT_BOOLEAN)),),
    )
    valid = _receipt({"hybrid_actual_invoked": True}, execution_id="exec-good")
    invalid = _receipt({"hybrid_actual_invoked": 1}, execution_id="exec-bad")
    result = evaluate_contract(contract, [valid, invalid])
    assert result.status == "INVALID_EVIDENCE"
    assert result.valid_receipt_count == 1


def test_exit_code_precedence_is_deterministic() -> None:
    assert resolve_exit_code(["PASS", "PASS_WITH_LIMITATIONS", "NOT_APPLICABLE"]) == 0
    assert resolve_exit_code(["PASS", "FAIL"]) == 1
    assert resolve_exit_code(["FAIL", "BLOCKED_DEPENDENCY"]) == 1
    assert resolve_exit_code(["PASS", "BLOCKED_DEPENDENCY"]) == 2
    assert resolve_exit_code(["FAIL", "INVALID_EVIDENCE"]) == 3
    assert resolve_exit_code(["INVALID_EVIDENCE", "PARTIAL"]) == 3
    assert resolve_exit_code(["FAIL", "PARTIAL"]) == 4
    assert resolve_exit_code(["PASS"], internal_error=True) == 5

def test_artifact_verification_levels_and_limitation_gating(tmp_path: Path) -> None:
    artifact = tmp_path / "out.bin"
    artifact.write_bytes(b"output")
    digest = sha256_file(artifact)
    contract = CapabilityContract(
        gate_id="A",
        capability="semantic_capability",
        title="artifact verification",
        version="2.0.0",
        required_kinds=("UNIT_TEST",),
        field_rules=(),
        require_artifact_on_disk=True,
    )
    entry = {"path": str(artifact), "sha256": digest}
    valid = evaluate_contract(contract, [_receipt({}, execution_id="exec-art") | {"artifacts": [entry]}])
    assert valid.status == "PASS"

    opted_out = dict(entry)
    opted_out["check_on_disk"] = False
    invalid = evaluate_contract(contract, [_receipt({}, execution_id="exec-optout") | {"artifacts": [opted_out]}])
    assert invalid.status == "INVALID_EVIDENCE"
    assert any(f.code == "ARTIFACT_DISK_CHECK_FORBIDDEN_OPTOUT" for f in invalid.findings)

    missing_private = dict(entry)
    missing_private["path"] = str(tmp_path / "missing-private.bin")
    missing_private["local_private"] = True
    sanitized = evaluate_contract(
        contract,
        [_receipt({}, execution_id="exec-private") | {"artifacts": [missing_private]}],
        verification_level="SANITIZED_INDEPENDENT_REVIEW",
    )
    assert sanitized.status == "BLOCKED_DEPENDENCY"
    assert any(f.code == "LOCAL_PRIVATE_ARTIFACT_UNAVAILABLE" for f in sanitized.findings)

    limited_contract = CapabilityContract(
        gate_id="LIM",
        capability="semantic_capability",
        title="limitations",
        version="2.0.0",
        required_kinds=("UNIT_TEST",),
        field_rules=(),
        allow_limitations=True,
        allowed_limitations=("documented_subset",),
    )
    limited = _receipt({}, execution_id="exec-limited")
    limited["limitations"] = ["documented_subset"]
    assert evaluate_contract(limited_contract, [limited]).status == "PASS_WITH_LIMITATIONS"
    limited["limitations"] = ["mandatory_scope_missing"]
    assert evaluate_contract(limited_contract, [limited]).status == "INVALID_EVIDENCE"

