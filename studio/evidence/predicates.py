"""Strict semantic predicates for independently evaluated evidence.

These predicates deliberately implement Python/type-system reality rather than loose
truthiness: bool is not an integer, NaN and infinity are not finite measurements,
bytes are not strings, and presence is not the same thing as a truthy value.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable

from studio.evidence.findings import Finding


def is_strict_bool(v: Any) -> bool:
    return type(v) is bool


def is_strict_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def is_strict_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def is_strict_str(v: Any) -> bool:
    return isinstance(v, str)


@lru_cache(maxsize=4096)
def _parse_utc_timestamp_text(text: str) -> datetime | None:
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def parse_utc_timestamp(v: Any) -> datetime | None:
    """Parse an ISO-8601 timestamp requiring explicit timezone information."""
    if not isinstance(v, str) or not v.strip():
        return None
    return _parse_utc_timestamp_text(v.strip())


class PredicateKind(str, Enum):
    REQUIRED = "REQUIRED"
    STRICT_BOOLEAN = "STRICT_BOOLEAN"
    EQUALS = "EQUALS"
    NOT_EQUALS = "NOT_EQUALS"
    POSITIVE_INTEGER = "POSITIVE_INTEGER"
    NONNEGATIVE_INTEGER = "NONNEGATIVE_INTEGER"
    FINITE_NUMBER = "FINITE_NUMBER"
    NUMERIC_RANGE = "NUMERIC_RANGE"
    NONEMPTY_STRING = "NONEMPTY_STRING"
    NONEMPTY_COLLECTION = "NONEMPTY_COLLECTION"
    ALLOWED_ENUM = "ALLOWED_ENUM"
    REQUIRED_SUBSET = "REQUIRED_SUBSET"
    UNIQUE_COLLECTION = "UNIQUE_COLLECTION"
    EXACT_POPULATION = "EXACT_POPULATION"
    MINIMUM_POPULATION = "MINIMUM_POPULATION"
    ARTIFACT_EXISTS = "ARTIFACT_EXISTS"
    ARTIFACT_CHECKSUM_MATCHES = "ARTIFACT_CHECKSUM_MATCHES"
    SOURCE_COMPATIBLE = "SOURCE_COMPATIBLE"
    EXECUTION_KIND_MATCHES = "EXECUTION_KIND_MATCHES"
    TIMESTAMP_ORDER_VALID = "TIMESTAMP_ORDER_VALID"
    OBSERVATIONS_CONSISTENT = "OBSERVATIONS_CONSISTENT"
    RECONSTRUCTED_METRIC_MATCHES = "RECONSTRUCTED_METRIC_MATCHES"


@dataclass(frozen=True)
class Predicate:
    """Declarative predicate specification.

    ``expected`` is intentionally generic because different predicate families need
    scalar, collection, range, or metric configuration. Explicit keyword fields are
    preferred for new contracts; they are merged with ``params`` at evaluation time.
    """

    kind: PredicateKind | str
    expected: Any = None
    minimum: Any = None
    maximum: Any = None
    values: tuple[Any, ...] | list[Any] | None = None
    required: tuple[Any, ...] | list[Any] | Any = None
    metric: str | None = None
    tolerance: float | None = None
    description: str = ""
    params: dict[str, Any] = field(default_factory=dict)

    @property
    def predicate_kind(self) -> PredicateKind:
        if isinstance(self.kind, PredicateKind):
            return self.kind
        return PredicateKind(str(self.kind))


def _fail(pred: Predicate, message: str, *, expected: Any = None, actual: Any = None) -> tuple[bool, Finding]:
    return False, Finding(
        code=f"PREDICATE_{pred.predicate_kind.value}_FAILED",
        severity="ERROR",
        message=pred.description or message,
        expected=pred.expected if expected is None else expected,
        actual=actual,
    )


def _ok() -> tuple[bool, None]:
    return True, None


def _strict_equal(a: Any, b: Any) -> bool:
    # Python considers True == 1; evidence acceptance must not.
    if type(a) in {bool, int, float, str, type(None)} or type(b) in {bool, int, float, str, type(None)}:
        if type(a) is not type(b):
            return False
    if isinstance(a, float) or isinstance(b, float):
        if isinstance(a, float) and (math.isnan(a) or math.isinf(a)):
            return False
        if isinstance(b, float) and (math.isnan(b) or math.isinf(b)):
            return False
    try:
        return bool(a == b)
    except Exception:
        return False


def _is_collection(v: Any) -> bool:
    return isinstance(v, (list, tuple, set, frozenset, dict)) and not isinstance(v, (str, bytes, bytearray))


def _collection_items(v: Any) -> list[Any]:
    if isinstance(v, dict):
        return list(v.keys())
    if _is_collection(v):
        return list(v)
    return []


def _canonical(v: Any) -> str:
    try:
        return json.dumps(v, sort_keys=True, default=str, separators=(",", ":"))
    except (TypeError, ValueError):
        return repr(v)


def _sha256_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _artifact_path(value: Any, context: dict[str, Any]) -> Path | None:
    raw: Any = value
    if isinstance(value, dict):
        raw = value.get("path") or value.get("artifact_path")
    if isinstance(raw, Path):
        path = raw
    elif isinstance(raw, str) and raw:
        path = Path(raw)
    else:
        return None
    if not path.is_absolute():
        base = context.get("base_dir")
        if base is not None:
            path = Path(base) / path
    return path


def _iter_json_values(value: Any) -> Iterable[Any]:
    yield value
    if isinstance(value, dict):
        for child in value.values():
            yield from _iter_json_values(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            yield from _iter_json_values(child)


def _observations_consistent(value: Any, pred: Predicate, context: dict[str, Any]) -> tuple[bool, str]:
    if not isinstance(value, dict):
        return False, "observations are not a dictionary"
    for item in _iter_json_values(value):
        if isinstance(item, float) and not math.isfinite(item):
            return False, "observations contain NaN or infinity"
        if isinstance(item, (bytes, bytearray)):
            return False, "observations contain non-JSON byte data"

    # Contract-supplied checks are authoritative and may be either a callable or
    # a mapping of exact expected scalar values.
    checks = pred.params.get("checks", context.get("consistency_checks"))
    if callable(checks):
        try:
            out = checks(value, context)
            if isinstance(out, tuple):
                return bool(out[0]), str(out[1] if len(out) > 1 else "contract consistency check failed")
            return bool(out), "contract consistency check failed"
        except Exception as exc:
            return False, f"consistency check raised {type(exc).__name__}: {exc}"
    if isinstance(checks, dict):
        for key, expected in checks.items():
            if not _strict_equal(value.get(key), expected):
                return False, f"{key} inconsistent: expected {expected!r}, observed {value.get(key)!r}"

    # Generic denominator relationships common across benchmark evidence. These
    # apply only when both sides exist and are strict integers.
    numerator_pairs = (
        ("successes", "total"), ("failures", "total"), ("passed", "total"),
        ("valid", "total"), ("verified", "total"), ("cases_verified", "cases_total"),
        ("artifacts_verified", "artifacts_total"), ("completed", "attempted"),
    )
    for numerator, denominator in numerator_pairs:
        n, d = value.get(numerator), value.get(denominator)
        if is_strict_int(n) and is_strict_int(d):
            if n < 0 or d < 0:
                return False, f"negative population count in {numerator}/{denominator}"
            if n > d:
                return False, f"{numerator} ({n}) exceeds {denominator} ({d})"
    additive_pairs = (
        ("successes", "failures", "total"),
        ("passed", "failed", "total"),
        ("completed", "failed", "attempted"),
    )
    for left, right, denominator in additive_pairs:
        left_v, right_v, total_v = value.get(left), value.get(right), value.get(denominator)
        if is_strict_int(left_v) and is_strict_int(right_v) and is_strict_int(total_v):
            if left_v < 0 or right_v < 0 or total_v < 0:
                return False, f"negative population count in {left}/{right}/{denominator}"
            if left_v + right_v > total_v:
                return False, f"{left}+{right} ({left_v + right_v}) exceeds {denominator} ({total_v})"
    for key, item in value.items():
        lowered = str(key).lower()
        if (lowered.endswith("probability") or lowered.endswith("confidence") or lowered.endswith("ratio")) and is_strict_number(item):
            if not 0.0 <= float(item) <= 1.0:
                return False, f"{key} outside [0, 1]"
        if (lowered.endswith("_s") or lowered.endswith("duration") or lowered.endswith("duration_s")) and is_strict_number(item):
            if float(item) < 0.0:
                return False, f"{key} is a negative duration"
    if "started_at_utc" in value and "finished_at_utc" in value:
        start, end = parse_utc_timestamp(value.get("started_at_utc")), parse_utc_timestamp(value.get("finished_at_utc"))
        if start is None or end is None or start > end:
            return False, "observation timestamp order is invalid"
    return True, "ok"


def _reconstructed_metric(value: Any, pred: Predicate, context: dict[str, Any]) -> tuple[bool, Any, str]:
    metric_name = pred.metric or pred.params.get("metric") or (pred.expected.get("metric") if isinstance(pred.expected, dict) else None)
    reconstructors = context.get("reconstructors") or context.get("metric_reconstructors") or {}
    reconstructor: Callable[..., Any] | None = None
    if metric_name:
        reconstructor = reconstructors.get(metric_name)
    elif callable(pred.expected):
        reconstructor = pred.expected
    elif callable(pred.params.get("reconstructor")):
        reconstructor = pred.params["reconstructor"]
    direct_reconstructed = None
    direct_supplied = False
    reconstructed_metrics = context.get("reconstructed_metrics") or {}
    if metric_name and isinstance(reconstructed_metrics, dict) and metric_name in reconstructed_metrics:
        direct_reconstructed = reconstructed_metrics[metric_name]
        direct_supplied = True
    elif "reconstructed_metric" in context:
        direct_reconstructed = context["reconstructed_metric"]
        direct_supplied = True
    elif "independent_reconstruction" in context:
        direct_reconstructed = context["independent_reconstruction"]
        direct_supplied = True

    if reconstructor is None and not direct_supplied:
        return False, None, "no independent metric reconstructor supplied"
    if direct_supplied:
        reconstructed = direct_reconstructed
    else:
        default_source = value[1] if isinstance(value, (list, tuple)) and len(value) == 2 else value
        source = context.get("source_data", context.get("raw_data", default_source))
        try:
            try:
                reconstructed = reconstructor(source, context)
            except TypeError:
                reconstructed = reconstructor(source)
        except Exception as exc:
            return False, None, f"metric reconstruction raised {type(exc).__name__}: {exc}"

    observed = value
    expected_cfg = pred.expected if isinstance(pred.expected, dict) else {}
    if isinstance(value, dict):
        if "observed" in value:
            observed = value["observed"]
        elif "claimed" in value:
            observed = value["claimed"]
        elif metric_name:
            observed = value.get(metric_name, value.get("value"))
    elif isinstance(value, (list, tuple)) and len(value) == 2 and not direct_supplied:
        # Convenience form: (claimed, raw_source). The raw source remains input to
        # the independent reconstructor; the first element is the claimed metric.
        observed = value[0]
    if "observed" in expected_cfg:
        observed = expected_cfg["observed"]
    tolerance = pred.tolerance
    if tolerance is None:
        tolerance = expected_cfg.get("tolerance", pred.params.get("tolerance", 1e-9))
    if is_strict_number(observed) and is_strict_number(reconstructed):
        same = abs(float(observed) - float(reconstructed)) <= float(tolerance)
    else:
        same = _strict_equal(observed, reconstructed)
    return same, reconstructed, "reconstructed metric differs from claimed observation"


def evaluate_predicate(
    pred: Predicate,
    value: Any,
    *,
    context: dict[str, Any] | None = None,
) -> tuple[bool, Finding | None]:
    """Evaluate one typed semantic predicate without mutating evidence."""
    context = dict(context or {})
    try:
        kind = pred.predicate_kind
    except (ValueError, KeyError):
        return False, Finding(
            code="PREDICATE_UNKNOWN_KIND",
            severity="ERROR",
            message=f"Unknown predicate kind {pred.kind!r}",
            actual=pred.kind,
        )

    try:
        if kind is PredicateKind.REQUIRED:
            present = context.get("field_present", value is not None)
            return _ok() if bool(present) else _fail(pred, "required field is missing", actual=value)

        if kind is PredicateKind.STRICT_BOOLEAN:
            return _ok() if is_strict_bool(value) else _fail(pred, "value is not a strict boolean", expected="bool", actual=value)

        if kind is PredicateKind.EQUALS:
            expected = pred.params.get("expected", pred.expected)
            return _ok() if _strict_equal(value, expected) else _fail(pred, "value does not equal expected value", expected=expected, actual=value)

        if kind is PredicateKind.NOT_EQUALS:
            forbidden = pred.params.get("expected", pred.expected)
            return _fail(pred, "value equals forbidden value", expected=f"not {forbidden!r}", actual=value) if _strict_equal(value, forbidden) else _ok()

        if kind is PredicateKind.POSITIVE_INTEGER:
            return _ok() if is_strict_int(value) and value > 0 else _fail(pred, "value is not a positive strict integer", actual=value)

        if kind is PredicateKind.NONNEGATIVE_INTEGER:
            return _ok() if is_strict_int(value) and value >= 0 else _fail(pred, "value is not a nonnegative strict integer", actual=value)

        if kind is PredicateKind.FINITE_NUMBER:
            return _ok() if is_strict_number(value) else _fail(pred, "value is not a finite non-boolean number", actual=value)

        if kind is PredicateKind.NUMERIC_RANGE:
            if not is_strict_number(value):
                return _fail(pred, "range value is not a finite non-boolean number", actual=value)
            bounds = pred.params.get("range", pred.expected)
            minimum = pred.minimum if pred.minimum is not None else (bounds[0] if isinstance(bounds, (list, tuple)) and len(bounds) == 2 else None)
            maximum = pred.maximum if pred.maximum is not None else (bounds[1] if isinstance(bounds, (list, tuple)) and len(bounds) == 2 else None)
            if minimum is not None and not is_strict_number(minimum):
                return _fail(pred, "range minimum is not finite", actual=minimum)
            if maximum is not None and not is_strict_number(maximum):
                return _fail(pred, "range maximum is not finite", actual=maximum)
            if minimum is not None and float(value) < float(minimum):
                return _fail(pred, "value is below numeric range", expected={"minimum": minimum, "maximum": maximum}, actual=value)
            if maximum is not None and float(value) > float(maximum):
                return _fail(pred, "value is above numeric range", expected={"minimum": minimum, "maximum": maximum}, actual=value)
            return _ok()

        if kind is PredicateKind.NONEMPTY_STRING:
            return _ok() if is_strict_str(value) and bool(value.strip()) else _fail(pred, "value is not a non-empty string", actual=value)

        if kind is PredicateKind.NONEMPTY_COLLECTION:
            return _ok() if _is_collection(value) and len(value) > 0 else _fail(pred, "value is not a non-empty collection", actual=value)

        if kind is PredicateKind.ALLOWED_ENUM:
            allowed = pred.values if pred.values is not None else pred.params.get("values", pred.expected)
            if isinstance(allowed, str) or not isinstance(allowed, (list, tuple, set, frozenset)):
                return _fail(pred, "allowed enum values are not a collection", actual=allowed)
            return _ok() if any(_strict_equal(value, item) for item in allowed) else _fail(pred, "value is outside allowed enum", expected=list(allowed), actual=value)

        if kind is PredicateKind.REQUIRED_SUBSET:
            if not _is_collection(value):
                return _fail(pred, "value is not a collection", actual=value)
            required = pred.required if pred.required is not None else pred.params.get("required", pred.expected)
            if not isinstance(required, (list, tuple, set, frozenset)) or isinstance(required, str):
                required = [required]
            items = [_canonical(x) for x in _collection_items(value)]
            missing = [item for item in required if _canonical(item) not in items]
            return _fail(pred, "required subset is incomplete", expected=list(required), actual=value) if missing else _ok()

        if kind is PredicateKind.UNIQUE_COLLECTION:
            if not _is_collection(value) or isinstance(value, dict):
                return _fail(pred, "value is not a unique-checkable sequence", actual=value)
            encoded = [_canonical(item) for item in list(value)]
            return _ok() if len(encoded) == len(set(encoded)) else _fail(pred, "collection contains duplicate entries", actual=value)

        if kind in {PredicateKind.EXACT_POPULATION, PredicateKind.MINIMUM_POPULATION}:
            expected_count = pred.params.get("count", pred.expected)
            if not is_strict_int(expected_count) or expected_count < 0:
                return _fail(pred, "population requirement is not a nonnegative integer", actual=expected_count)
            if not _is_collection(value):
                return _fail(pred, "population value is not a collection", actual=value)
            actual_count = len(value)
            ok = actual_count == expected_count if kind is PredicateKind.EXACT_POPULATION else actual_count >= expected_count
            return _ok() if ok else _fail(pred, "population size requirement not met", expected=expected_count, actual=actual_count)

        if kind is PredicateKind.ARTIFACT_EXISTS:
            path = _artifact_path(value, context)
            return _ok() if path is not None and path.is_file() else _fail(pred, "artifact does not exist on disk", actual=value)

        if kind is PredicateKind.ARTIFACT_CHECKSUM_MATCHES:
            if not isinstance(value, dict):
                return _fail(pred, "artifact checksum predicate requires an artifact object", actual=value)
            expected_sha = value.get("sha256") or value.get("checksum_sha256")
            if (not isinstance(expected_sha, str) or len(expected_sha) != 64
                    or any(c not in "0123456789abcdefABCDEF" for c in expected_sha)):
                return _fail(pred, "artifact has no valid expected SHA-256", actual=expected_sha)
            path = _artifact_path(value, context)
            if path is None or not path.is_file():
                return _fail(pred, "artifact missing before checksum verification", actual=value.get("path"))
            actual_sha = _sha256_file(path)
            return _ok() if actual_sha.lower() == expected_sha.lower() else _fail(pred, "artifact checksum mismatch", expected=expected_sha, actual=actual_sha)

        if kind is PredicateKind.SOURCE_COMPATIBLE:
            expected = pred.expected if pred.expected is not None else context.get("expected_source_fingerprint")
            if not is_strict_str(expected) or not expected:
                return _fail(pred, "no expected source fingerprint supplied", actual=expected)
            return _ok() if is_strict_str(value) and value == expected else _fail(pred, "source fingerprint is incompatible", expected=expected, actual=value)

        if kind is PredicateKind.EXECUTION_KIND_MATCHES:
            required = pred.values if pred.values is not None else pred.params.get("required_kinds", pred.expected)
            if required is None:
                required = context.get("required_kinds")
            if isinstance(required, str):
                required_values = [required]
            elif isinstance(required, (list, tuple, set, frozenset)):
                required_values = list(required)
            else:
                return _fail(pred, "no required execution kinds supplied", actual=required)
            return _ok() if is_strict_str(value) and value in required_values else _fail(pred, "execution kind does not exactly match a required kind", expected=required_values, actual=value)

        if kind is PredicateKind.TIMESTAMP_ORDER_VALID:
            if isinstance(value, dict):
                start_raw = value.get("started_at_utc") or value.get("start")
                end_raw = value.get("finished_at_utc") or value.get("end")
            elif isinstance(value, (list, tuple)) and len(value) == 2:
                start_raw, end_raw = value
            else:
                start_raw = context.get("started_at_utc")
                end_raw = context.get("finished_at_utc")
            start, end = parse_utc_timestamp(start_raw), parse_utc_timestamp(end_raw)
            if start is None or end is None:
                return _fail(pred, "timestamps are missing, non-ISO-8601, or lack timezone", actual={"started_at_utc": start_raw, "finished_at_utc": end_raw})
            return _ok() if start <= end else _fail(pred, "finished timestamp precedes started timestamp", actual={"started_at_utc": start_raw, "finished_at_utc": end_raw})

        if kind is PredicateKind.OBSERVATIONS_CONSISTENT:
            ok, why = _observations_consistent(value, pred, context)
            return _ok() if ok else _fail(pred, why, actual=value)

        if kind is PredicateKind.RECONSTRUCTED_METRIC_MATCHES:
            ok, reconstructed, why = _reconstructed_metric(value, pred, context)
            return _ok() if ok else _fail(pred, why, expected=reconstructed, actual=value)

        return False, Finding(code="PREDICATE_UNIMPLEMENTED", severity="ERROR", message=f"Predicate kind {kind.value} is not implemented")
    except Exception as exc:  # defensive boundary: verifier exceptions are findings, never silent passes
        return False, Finding(
            code="INTERNAL_ERROR",
            severity="ERROR",
            message=f"Predicate evaluation raised {type(exc).__name__}: {exc}",
            actual=value,
        )
