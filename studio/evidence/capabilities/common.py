"""Shared constructors and semantic checks for capability acceptance contracts."""

from __future__ import annotations

import re
from typing import Any, Callable

from studio.evidence.contracts import CapabilityContract, CrossFieldRule, FieldRule
from studio.evidence.predicates import (
    Predicate,
    PredicateKind,
    is_strict_bool,
    is_strict_int,
    is_strict_number,
    is_strict_str,
    parse_utc_timestamp,
)

SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
MISSING = object()


def peq(expected: Any) -> Predicate:
    return Predicate(PredicateKind.EQUALS, expected=expected)


def pne(expected: Any) -> Predicate:
    return Predicate(PredicateKind.NOT_EQUALS, expected=expected)


def pbool() -> Predicate:
    return Predicate(PredicateKind.STRICT_BOOLEAN)


def ptrue() -> Predicate:
    return peq(True)


def pfalse() -> Predicate:
    return peq(False)


def pposint() -> Predicate:
    return Predicate(PredicateKind.POSITIVE_INTEGER)


def pnonnegint() -> Predicate:
    return Predicate(PredicateKind.NONNEGATIVE_INTEGER)


def pfinite() -> Predicate:
    return Predicate(PredicateKind.FINITE_NUMBER)


def prange(minimum: float | int | None = None, maximum: float | int | None = None) -> Predicate:
    return Predicate(PredicateKind.NUMERIC_RANGE, minimum=minimum, maximum=maximum)


def pstr() -> Predicate:
    return Predicate(PredicateKind.NONEMPTY_STRING)


def pcoll() -> Predicate:
    return Predicate(PredicateKind.NONEMPTY_COLLECTION)


def penum(*values: Any) -> Predicate:
    return Predicate(PredicateKind.ALLOWED_ENUM, values=tuple(values))


def psubset(*values: Any) -> Predicate:
    return Predicate(PredicateKind.REQUIRED_SUBSET, required=tuple(values))


def fr(field: str, predicate: Predicate, *, required: bool = True, description: str = "") -> FieldRule:
    return FieldRule(field=field, predicate=predicate, required=required, description=description)


def cr(name: str, check: Callable[[dict[str, Any], dict[str, Any]], tuple[bool, str]], description: str = "") -> CrossFieldRule:
    return CrossFieldRule(name=name, check=check, description=description or name)


def strict_bool_value(obs: dict[str, Any], key: str, expected: bool) -> bool:
    return is_strict_bool(obs.get(key)) and obs.get(key) is expected


def is_sha256(value: Any) -> bool:
    return is_strict_str(value) and bool(SHA256_RE.fullmatch(value))


def sha256_rule(field: str, *, required: bool = True) -> tuple[FieldRule, CrossFieldRule]:
    return (
        fr(field, pstr(), required=required, description=f"{field} is a non-empty string"),
        cr(f"{field}_sha256_shape", lambda obs, receipt, f=field: (
            not required and f not in obs or is_sha256(obs.get(f)),
            f"{field} is not a 64-character SHA-256 hex string",
        )),
    )


def positive_int_list(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(is_strict_int(v) and v > 0 for v in value)


def positive_number_list(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(is_strict_number(v) and v > 0 for v in value)


def ordered_timestamps(obs: dict[str, Any], fields: list[str], *, strict_first: bool = True) -> tuple[bool, str]:
    values = []
    for field in fields:
        parsed = parse_utc_timestamp(obs.get(field))
        if parsed is None:
            return False, f"{field} is missing or is not a timezone-aware timestamp"
        values.append((field, parsed))
    for (left_name, left), (right_name, right) in zip(values, values[1:]):
        if left > right:
            return False, f"{left_name} occurs after {right_name}"
    if strict_first and len(values) >= 2 and values[0][1] == values[1][1]:
        return False, "lifecycle has zero duration before its first successor event"
    return True, ""


def contract(
    gate_id: str,
    capability: str,
    title: str,
    *,
    kinds: tuple[str, ...],
    fields: tuple[FieldRule, ...],
    cross: tuple[CrossFieldRule, ...] = (),
    require_artifact: bool = False,
    min_receipts: int = 1,
    allow_limitations: bool = False,
    allowed_limitations: tuple[str, ...] = (),
    pending: str | None = None,
    scope: str = "",
    next_action: str = "",
    custom_evaluator: Callable[..., object] | None = None,
) -> CapabilityContract:
    return CapabilityContract(
        gate_id=gate_id,
        capability=capability,
        title=title,
        version="2.0.0",
        required_kinds=kinds,
        field_rules=fields,
        cross_field_rules=cross,
        require_artifact_on_disk=require_artifact,
        min_receipts=min_receipts,
        allow_limitations=allow_limitations,
        allowed_limitations=allowed_limitations,
        pending_status_if_missing=pending,
        custom_evaluator=custom_evaluator,
        scope_notes=scope,
        next_action_on_failure=next_action,
    )


def digest_matches_referenced_artifact(field: str):
    """Bind a claimed content digest to at least one disk-verified artifact reference."""
    def check(obs: dict[str, Any], receipt_or_context: dict[str, Any]) -> tuple[bool, str]:
        digest = obs.get(field)
        if not is_sha256(digest):
            return False, f"{field} is not a valid SHA-256 digest"
        receipt = receipt_or_context.get("receipt") if isinstance(receipt_or_context.get("receipt"), dict) else receipt_or_context
        entries = receipt.get("artifact_references") if receipt.get("schema_version") == 2 else receipt.get("artifacts")
        if not isinstance(entries, list):
            return False, "receipt has no artifact reference list"
        artifact_digests = {
            str(entry.get("sha256") or entry.get("content_fingerprint") or "").lower()
            for entry in entries if isinstance(entry, dict)
        }
        return str(digest).lower() in artifact_digests, f"{field} does not match any referenced artifact checksum"
    return check


def nonempty_string_keys(obs: dict[str, Any], keys: list[str]) -> bool:
    return all(is_strict_str(obs.get(k)) and bool(obs.get(k).strip()) for k in keys)
