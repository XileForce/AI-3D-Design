"""Registered algorithm identity and independently verifiable execution traces."""

from __future__ import annotations

import ast
import hashlib
import importlib
import importlib.util
import inspect
import json
import math
import numbers
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from studio.evidence.findings import Finding
from studio.evidence.predicates import is_strict_int, is_strict_str, parse_utc_timestamp
from studio.evidence.provenance import sha256_file, sha256_json

TRACE_EVENT_TYPES = (
    "ALGORITHM_STARTED",
    "INPUTS_NORMALIZED",
    "POOL_GENERATED",
    "CANDIDATE_ELIGIBILITY_CHECKED",
    "CANDIDATE_SELECTED",
    "EVALUATION_REQUESTED",
    "EVALUATION_COMPLETED",
    "INCUMBENT_UPDATED",
    "STOPPING_DECISION",
    "FINAL_SELECTION",
    "ALGORITHM_COMPLETED",
)


@dataclass(frozen=True)
class AlgorithmRegistration:
    algorithm_id: str
    module: str
    callable_name: str
    source_fingerprint: str
    dependency_fingerprint: str
    supported_inputs: tuple[str, ...]
    supported_modes: tuple[str, ...]

    def __post_init__(self) -> None:
        for field_name in ("algorithm_id", "module", "callable_name", "source_fingerprint", "dependency_fingerprint"):
            value = getattr(self, field_name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field_name} must be a non-empty string")
        for field_name in ("source_fingerprint", "dependency_fingerprint"):
            value = getattr(self, field_name)
            if len(value) != 64 or any(ch not in "0123456789abcdef" for ch in value):
                raise ValueError(f"{field_name} must be a lowercase SHA-256 hex digest")
        for field_name in ("supported_inputs", "supported_modes"):
            value = getattr(self, field_name)
            if not isinstance(value, tuple) or not value or any(not isinstance(item, str) or not item for item in value):
                raise ValueError(f"{field_name} must be a non-empty tuple of strings")


@dataclass
class TraceEvent:
    execution_id: str
    algorithm_id: str
    source_fingerprint: str
    seq: int
    event_type: str
    timestamp_utc: str
    input_fingerprint: str
    candidate_id: Any = None
    budget_state: dict[str, Any] | None = None
    parent_event_seq: int | None = None
    payload: dict[str, Any] = field(default_factory=dict)


class AlgorithmRegistry:
    """Immutable-in-spirit registry of application algorithm implementations."""

    def __init__(self, registrations: Iterable[AlgorithmRegistration] = ()):
        self._registrations: dict[str, AlgorithmRegistration] = {}
        for registration in registrations:
            self.register(registration)

    def register(self, registration: AlgorithmRegistration) -> None:
        if not isinstance(registration, AlgorithmRegistration):
            raise TypeError("registration must be an AlgorithmRegistration")
        if registration.algorithm_id in self._registrations:
            raise ValueError(f"duplicate algorithm_id: {registration.algorithm_id}")
        self._registrations[registration.algorithm_id] = registration

    def get(self, algorithm_id: str) -> AlgorithmRegistration | None:
        return self._registrations.get(algorithm_id)

    def require(self, algorithm_id: str) -> AlgorithmRegistration:
        registration = self.get(algorithm_id)
        if registration is None:
            raise KeyError(f"unregistered algorithm_id: {algorithm_id}")
        return registration

    @property
    def algorithm_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._registrations))

    def registrations(self) -> tuple[AlgorithmRegistration, ...]:
        return tuple(self._registrations[key] for key in sorted(self._registrations))

    def resolve_callable(self, algorithm_id: str) -> Callable[..., Any]:
        registration = self.require(algorithm_id)
        module = importlib.import_module(registration.module)
        target = getattr(module, registration.callable_name, None)
        if not callable(target):
            raise ImportError(f"{registration.module}:{registration.callable_name} is not importable/callable")
        return target

    def verify_registration_sources(self) -> tuple[bool, list[Finding]]:
        findings: list[Finding] = []
        for registration in self.registrations():
            try:
                module = importlib.import_module(registration.module)
                target = getattr(module, registration.callable_name, None)
                path = Path(str(getattr(module, "__file__", "")))
                actual = sha256_file(path)
                if not callable(target):
                    findings.append(Finding(code="ALGORITHM_CALLABLE_MISSING", severity="ERROR", message="Registered callable is not importable", actual=f"{registration.module}:{registration.callable_name}"))
                if actual != registration.source_fingerprint:
                    findings.append(Finding(code="ALGORITHM_SOURCE_FINGERPRINT_MISMATCH", severity="ERROR", message="Registered algorithm source fingerprint no longer matches the imported module", field=registration.algorithm_id, expected=registration.source_fingerprint, actual=actual))
            except Exception as exc:
                findings.append(Finding(code="ALGORITHM_IMPORT_FAILED", severity="ERROR", message="Registered algorithm module cannot be imported", field=registration.algorithm_id, actual=str(exc)))
        return not findings, findings


def _module_source_fingerprint(module: Any) -> str:
    digest = sha256_file(Path(str(getattr(module, "__file__", ""))))
    if not digest:
        raise ImportError(f"cannot fingerprint module source for {getattr(module, '__name__', module)!r}")
    return digest


def _local_import_dependencies(module: Any, *, repo_root: Path | None = None) -> dict[str, str]:
    path = Path(str(getattr(module, "__file__", "")))
    root = (repo_root or Path.cwd()).resolve()
    dependencies: dict[str, str] = {}
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeDecodeError):
        return dependencies
    module_names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            module_names.update(alias.name for alias in node.names if alias.name.startswith("studio."))
        elif isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("studio."):
            module_names.add(node.module)
    for name in sorted(module_names):
        try:
            spec = importlib.util.find_spec(name)
            if spec and spec.origin and spec.origin.endswith(".py"):
                dep_path = Path(spec.origin).resolve()
                if dep_path.is_file() and (dep_path == root or root in dep_path.parents):
                    digest = sha256_file(dep_path)
                    if digest:
                        dependencies[name] = digest
        except (ImportError, AttributeError, ValueError):
            continue
    return dependencies


def _register_real_algorithm(module_name: str, callable_name: str, algorithm_id: str,
                             supported_inputs: tuple[str, ...], supported_modes: tuple[str, ...],
                             *, repo_root: Path | None = None) -> AlgorithmRegistration:
    module = importlib.import_module(module_name)
    target = getattr(module, callable_name, None)
    if not callable(target):
        raise ImportError(f"real implementation is unavailable: {module_name}:{callable_name}")
    # Also force signature inspection so a dynamically shadowed non-function object cannot register silently.
    inspect.signature(target)
    source_fp = _module_source_fingerprint(module)
    dependencies = _local_import_dependencies(module, repo_root=repo_root)
    dependency_fp = hashlib.sha256(json.dumps({
        "module": module_name,
        "callable": callable_name,
        "source_sha256": source_fp,
        "dependencies": dependencies,
    }, sort_keys=True).encode("utf-8")).hexdigest()
    return AlgorithmRegistration(
        algorithm_id=algorithm_id,
        module=module_name,
        callable_name=callable_name,
        source_fingerprint=source_fp,
        dependency_fingerprint=dependency_fp,
        supported_inputs=supported_inputs,
        supported_modes=supported_modes,
    )


def build_default_algorithm_registry(repo_root: Path | None = None) -> AlgorithmRegistry:
    """Register and fingerprint the real production optimizer implementations."""
    specs = (
        ("hybrid_current", "studio.optimizer.router", "run_adaptive_hybrid", ("proposals", "evaluate", "objective"), ("automatic", "quick", "standard", "exceptional")),
        ("apms_search", "studio.optimizer.search", "run_apms", ("proposals", "evaluate", "objective", "budget"), ("automatic", "quick", "standard", "exceptional")),
        ("pairwise", "studio.optimizer.challengers_8c", "select_pairwise", ("pool", "keys", "evaluate", "budget"), ("matched_trials", "challenger")),
        ("hierarchical_pairwise", "studio.optimizer.challengers_8c", "select_hierarchical_pairwise", ("pool", "keys", "evaluate", "budget"), ("matched_trials", "matched_expense", "challenger")),
        ("extra_trees_smbo", "studio.optimizer.challengers_8c", "select_extra_trees_smbo", ("pool", "keys", "evaluate", "budget"), ("matched_trials", "matched_expense", "challenger")),
        ("hierarchical_generator", "studio.optimizer.generator", "generate_hierarchical_candidates", ("config", "brief", "features", "capacity"), ("candidate_generation",)),
        ("legacy_generator", "studio.optimizer.space", "propose_candidates", ("config", "brief", "features"), ("candidate_generation",)),
        ("track6c_engine", "studio.optimizer.engine", "prepare_with_engine", ("project", "brief", "plan", "candidates"), ("production", "rollback")),
    )
    registrations = [
        _register_real_algorithm(module, callable_name, algorithm_id, inputs, modes, repo_root=repo_root)
        for algorithm_id, module, callable_name, inputs, modes in specs
    ]
    return AlgorithmRegistry(registrations)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


class TraceCollector:
    """Monotonic runtime trace collector using independently generated UTC timestamps."""

    def __init__(self, *, execution_id: str, algorithm_id: str, source_fingerprint: str, input_fingerprint: str):
        if not all(is_strict_str(value) and value for value in (execution_id, algorithm_id, source_fingerprint, input_fingerprint)):
            raise ValueError("execution_id, algorithm_id, source_fingerprint, and input_fingerprint must be non-empty strings")
        self.execution_id = execution_id
        self.algorithm_id = algorithm_id
        self.source_fingerprint = source_fingerprint
        self.input_fingerprint = input_fingerprint
        self._events: list[TraceEvent] = []
        self._next_seq = 1

    def record(self, event_type: str, *, candidate_id: Any = None, budget_state: dict[str, Any] | None = None,
               parent_event_seq: int | None = None, payload: dict[str, Any] | None = None) -> TraceEvent:
        if event_type not in TRACE_EVENT_TYPES:
            raise ValueError(f"unknown trace event type: {event_type}")
        event = TraceEvent(
            execution_id=self.execution_id,
            algorithm_id=self.algorithm_id,
            source_fingerprint=self.source_fingerprint,
            seq=self._next_seq,
            event_type=event_type,
            timestamp_utc=_utc_now(),
            input_fingerprint=self.input_fingerprint,
            candidate_id=candidate_id,
            budget_state=dict(budget_state) if isinstance(budget_state, dict) else budget_state,
            parent_event_seq=parent_event_seq,
            payload=dict(payload or {}),
        )
        self._next_seq += 1
        self._events.append(event)
        return event

    @property
    def events(self) -> tuple[TraceEvent, ...]:
        return tuple(self._events)

    def to_dicts(self) -> list[dict[str, Any]]:
        return [asdict(event) for event in self._events]


def _pool_candidate_id(pool: Sequence[dict[str, Any]], index: int) -> Any:
    try:
        row = pool[index]
    except (IndexError, TypeError):
        return index
    if isinstance(row, dict):
        for key in ("candidate_id", "id", "configuration_fingerprint"):
            value = row.get(key)
            if isinstance(value, (str, int)) and value != "":
                return value
    return index


def _finding(code: str, message: str, *, field: str | None = None, expected: Any = None, actual: Any = None) -> Finding:
    return Finding(code=code, severity="ERROR", message=message, field=field, expected=expected, actual=actual)


def run_traced_challenger(
    algorithm_id: str,
    pool: list[dict[str, Any]],
    keys: list[str],
    evaluate_fn: Callable[[int], float],
    budget: int,
    *,
    registry: AlgorithmRegistry | None = None,
    execution_id: str | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """Invoke a registered challenger while independently logging every evaluation.

    The instrumented wrapper is outside the algorithm implementation. Consequently,
    a challenger cannot claim an evaluation or final selection that this independent
    log did not observe.
    """
    registry = registry or build_default_algorithm_registry()
    registration = registry.require(algorithm_id)
    target = registry.resolve_callable(algorithm_id)
    input_fp = sha256_json({"pool": pool, "keys": keys, "budget": budget, "kwargs": kwargs})
    collector = TraceCollector(
        execution_id=execution_id or f"trace-{uuid.uuid4().hex}",
        algorithm_id=algorithm_id,
        source_fingerprint=registration.source_fingerprint,
        input_fingerprint=input_fp,
    )
    collector.record("ALGORITHM_STARTED", payload={"module": registration.module, "callable_name": registration.callable_name})
    collector.record("INPUTS_NORMALIZED", payload={"pool_size": len(pool), "keys": list(keys), "budget": budget})
    collector.record("POOL_GENERATED", payload={"pool_size": len(pool), "candidate_ids": [_pool_candidate_id(pool, i) for i in range(len(pool))]})
    for index in range(len(pool)):
        collector.record(
            "CANDIDATE_ELIGIBILITY_CHECKED",
            candidate_id=_pool_candidate_id(pool, index),
            budget_state={"budget": budget, "evaluations_completed": 0},
            payload={"candidate_index": index, "eligible": True, "eligibility_scope": "prepared_candidate_pool"},
        )

    independent_evaluations: list[dict[str, Any]] = []

    def instrumented_evaluate(index: int) -> float:
        candidate_id = _pool_candidate_id(pool, index)
        completed_before = len(independent_evaluations)
        collector.record(
            "EVALUATION_REQUESTED",
            candidate_id=candidate_id,
            budget_state={"budget": budget, "evaluations_completed": completed_before},
            payload={"candidate_index": index},
        )
        value = evaluate_fn(index)
        if isinstance(value, bool) or not isinstance(value, numbers.Real) or not math.isfinite(float(value)):
            raise TypeError("evaluation result must be a finite numeric value")
        record = {"candidate_index": index, "candidate_id": candidate_id, "value": float(value)}
        independent_evaluations.append(record)
        collector.record(
            "EVALUATION_COMPLETED",
            candidate_id=candidate_id,
            budget_state={"budget": budget, "evaluations_completed": len(independent_evaluations)},
            payload={"candidate_index": index, "value": float(value)},
        )
        return float(value)

    result = target(pool, keys, instrumented_evaluate, budget, **kwargs)
    if not isinstance(result, dict):
        raise TypeError("registered challenger did not return a result object")
    selected_index = result.get("selected")
    selected_candidate_id = _pool_candidate_id(pool, selected_index) if is_strict_int(selected_index) else selected_index
    collector.record(
        "FINAL_SELECTION",
        candidate_id=selected_candidate_id,
        budget_state={"budget": budget, "evaluations_completed": len(independent_evaluations)},
        payload={"selected_index": selected_index, "best_value": result.get("best_value")},
    )
    collector.record(
        "ALGORITHM_COMPLETED",
        budget_state={"budget": budget, "evaluations_completed": len(independent_evaluations)},
        payload={"eval_count": result.get("eval_count"), "stopping_reason": result.get("stopping_reason")},
    )
    trace_events = collector.to_dicts()
    independent_ids = [row["candidate_id"] for row in independent_evaluations]
    verified, findings = verify_execution_trace(
        trace_events,
        registry=registry,
        expected_algorithm_id=algorithm_id,
        independent_eval_ids=independent_ids,
    )
    selection_observed = selected_candidate_id in independent_ids
    if not selection_observed:
        verified = False
        findings = list(findings) + [_finding("INDEPENDENT_SELECTION_NOT_EVALUATED", "The algorithm selected a candidate absent from the independently instrumented evaluation log", actual=selected_candidate_id)]
    return {
        "algorithm_id": algorithm_id,
        "result": result,
        "selected_candidate_id": selected_candidate_id,
        "trace_events": trace_events,
        "independent_evaluations": independent_evaluations,
        "selection_independently_observed": selection_observed,
        "verified": verified,
        "findings": findings,
    }


def _canonical_identity(value: Any) -> str:
    try:
        return json.dumps(value, sort_keys=True, default=str)
    except (TypeError, ValueError):
        return repr(value)


def verify_execution_trace(
    trace_events: Sequence[dict[str, Any]],
    *,
    registry: AlgorithmRegistry,
    expected_algorithm_id: str,
    independent_eval_ids: Sequence[Any] | None = None,
) -> tuple[bool, list[Finding]]:
    """Independently verify identity, chronology, lifecycle, and evaluated selection."""
    findings: list[Finding] = []
    registration = registry.get(expected_algorithm_id)
    if registration is None:
        findings.append(_finding("ALGORITHM_NOT_REGISTERED", "Expected algorithm is absent from the trusted registry", expected=expected_algorithm_id))
        return False, findings
    rows: list[dict[str, Any]] = []
    for index, row in enumerate(trace_events):
        if isinstance(row, dict):
            rows.append(row)
        else:
            findings.append(_finding("TRACE_EVENT_INVALID", "Trace event is not an object", field=str(index), actual=type(row).__name__))
    if not rows:
        findings.append(_finding("TRACE_EMPTY", "Execution trace is empty", expected="non-empty typed trace"))
        return False, findings

    execution_ids = {row.get("execution_id") for row in rows}
    if len(execution_ids) != 1 or not all(is_strict_str(value) and value for value in execution_ids):
        findings.append(_finding("TRACE_EXECUTION_ID_INVALID", "Trace events do not share one non-empty execution id", actual=sorted(map(str, execution_ids))))
    input_fps = {row.get("input_fingerprint") for row in rows}
    if len(input_fps) != 1 or not all(is_strict_str(value) and value for value in input_fps):
        findings.append(_finding("TRACE_INPUT_FINGERPRINT_INVALID", "Trace events do not share one non-empty input fingerprint", actual=sorted(map(str, input_fps))))

    seqs: list[Any] = []
    times: list[datetime] = []
    evaluation_ids: list[Any] = []
    outstanding_requests: dict[str, int] = {}
    trace_uses_requests = any(isinstance(row, dict) and row.get("event_type") == "EVALUATION_REQUESTED" for row in rows)
    final_candidate = None
    final_selection_status = None
    type_positions: dict[str, list[int]] = {}
    for index, row in enumerate(rows):
        event_type = row.get("event_type")
        type_positions.setdefault(str(event_type), []).append(index)
        if row.get("algorithm_id") != expected_algorithm_id:
            findings.append(_finding("TRACE_ALGORITHM_MISMATCH", "Trace event algorithm id does not match the expected registered algorithm", field=f"{index}.algorithm_id", expected=expected_algorithm_id, actual=row.get("algorithm_id")))
        if row.get("source_fingerprint") != registration.source_fingerprint:
            findings.append(_finding("TRACE_SOURCE_FINGERPRINT_MISMATCH", "Trace event source fingerprint does not match the trusted registered implementation", field=f"{index}.source_fingerprint", expected=registration.source_fingerprint, actual=row.get("source_fingerprint")))
        if event_type not in TRACE_EVENT_TYPES:
            findings.append(_finding("TRACE_EVENT_TYPE_UNKNOWN", "Trace event type is not part of the typed trace vocabulary", field=f"{index}.event_type", actual=event_type))
        seq = row.get("seq")
        if not is_strict_int(seq):
            findings.append(_finding("TRACE_SEQUENCE_INVALID", "Trace sequence is not a strict integer", field=f"{index}.seq", actual=seq))
        seqs.append(seq)
        timestamp = parse_utc_timestamp(row.get("timestamp_utc"))
        if timestamp is None:
            findings.append(_finding("TRACE_TIMESTAMP_INVALID", "Trace timestamp is invalid or lacks timezone information", field=f"{index}.timestamp_utc", actual=row.get("timestamp_utc")))
        else:
            times.append(timestamp)
        if event_type == "EVALUATION_REQUESTED":
            request_key = _canonical_identity(row.get("candidate_id"))
            outstanding_requests[request_key] = outstanding_requests.get(request_key, 0) + 1
        if event_type == "EVALUATION_COMPLETED":
            evaluation_ids.append(row.get("candidate_id"))
            completion_key = _canonical_identity(row.get("candidate_id"))
            if trace_uses_requests:
                if outstanding_requests.get(completion_key, 0) <= 0:
                    findings.append(_finding("TRACE_EVALUATION_WITHOUT_REQUEST", "Evaluation completion has no preceding request for the same candidate", field=f"{index}.candidate_id", actual=row.get("candidate_id")))
                else:
                    outstanding_requests[completion_key] -= 1
        parent_seq = row.get("parent_event_seq")
        if parent_seq is not None:
            if not is_strict_int(parent_seq) or not is_strict_int(seq) or parent_seq >= seq or parent_seq not in seqs[:-1]:
                findings.append(_finding("TRACE_PARENT_SEQUENCE_INVALID", "parent_event_seq must reference an earlier event in the same trace", field=f"{index}.parent_event_seq", actual=parent_seq))
        if event_type == "FINAL_SELECTION":
            final_candidate = row.get("candidate_id")
            payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
            if final_candidate is None:
                final_candidate = payload.get("selected_candidate_id", payload.get("candidate_id"))
            final_selection_status = payload.get("selection_status")

    if all(is_strict_int(seq) for seq in seqs):
        if seqs != sorted(seqs) or len(set(seqs)) != len(seqs):
            findings.append(_finding("TRACE_SEQUENCE_NONMONOTONIC", "Trace sequence numbers are not unique and monotonically increasing", actual=seqs))
    if len(times) == len(rows) and times != sorted(times):
        findings.append(_finding("TRACE_CHRONOLOGY_INVALID", "Trace timestamps are not chronological", actual=[row.get("timestamp_utc") for row in rows]))

    unfinished_requests = {key: count for key, count in outstanding_requests.items() if count}
    if trace_uses_requests and unfinished_requests:
        findings.append(_finding("TRACE_EVALUATION_REQUEST_UNFINISHED", "Evaluation request lacks a corresponding completion event", actual=unfinished_requests))

    for required in ("ALGORITHM_STARTED", "FINAL_SELECTION", "ALGORITHM_COMPLETED"):
        if required not in type_positions:
            findings.append(_finding("TRACE_LIFECYCLE_EVENT_MISSING", "Required algorithm lifecycle event is absent", field=required, expected="present"))
        elif len(type_positions[required]) != 1:
            findings.append(_finding("TRACE_LIFECYCLE_EVENT_DUPLICATE", "Required algorithm lifecycle event occurs more than once", field=required, expected=1, actual=len(type_positions[required])))
    if "ALGORITHM_STARTED" in type_positions and type_positions["ALGORITHM_STARTED"][0] != 0:
        findings.append(_finding("TRACE_START_NOT_FIRST", "ALGORITHM_STARTED is not the first trace event", actual=type_positions["ALGORITHM_STARTED"]))
    if "ALGORITHM_COMPLETED" in type_positions and type_positions["ALGORITHM_COMPLETED"][-1] != len(rows) - 1:
        findings.append(_finding("TRACE_COMPLETION_NOT_LAST", "ALGORITHM_COMPLETED is not the terminal trace event", actual=type_positions["ALGORITHM_COMPLETED"]))
    if all(key in type_positions for key in ("ALGORITHM_STARTED", "FINAL_SELECTION", "ALGORITHM_COMPLETED")):
        if not (type_positions["ALGORITHM_STARTED"][0] < type_positions["FINAL_SELECTION"][-1] < type_positions["ALGORITHM_COMPLETED"][-1]):
            findings.append(_finding("TRACE_LIFECYCLE_ORDER_INVALID", "Lifecycle order must be ALGORITHM_STARTED -> FINAL_SELECTION -> ALGORITHM_COMPLETED", actual=type_positions))

    unsuccessful_statuses = {
        "NO_FEASIBLE_CONFIGURATION",
        "NO_FEASIBLE_CONFIGURATION_OBSERVED",
        "EVALUATION_BUDGET_EXHAUSTED",
        "EXPENSE_BUDGET_EXHAUSTED",
        "DEPENDENCY_UNAVAILABLE",
        "ALGORITHM_FAILURE",
        "INVALID_SELECTION",
    }
    if final_candidate is None:
        if final_selection_status not in unsuccessful_statuses:
            findings.append(_finding("TRACE_FINAL_SELECTION_MISSING", "FINAL_SELECTION lacks a candidate identity", expected="candidate_id"))
    elif not any(_canonical_identity(final_candidate) == _canonical_identity(value) for value in evaluation_ids):
        findings.append(_finding("TRACE_SELECTED_NOT_EVALUATED", "Final selected candidate does not appear in claimed evaluation completion events", expected="evaluated candidate", actual=final_candidate))

    if independent_eval_ids is not None:
        claimed = [_canonical_identity(value) for value in evaluation_ids]
        independent = [_canonical_identity(value) for value in independent_eval_ids]
        if claimed != independent:
            findings.append(_finding(
                "TRACE_EVALUATION_LOG_MISMATCH",
                "Claimed trace evaluations do not exactly match independently collected evaluation events",
                expected=list(independent_eval_ids),
                actual=evaluation_ids,
            ))

    return not findings, findings



