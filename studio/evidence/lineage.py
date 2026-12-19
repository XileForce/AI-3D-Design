"""Execution lineage and event chronology validation."""

from __future__ import annotations

from typing import Any

from studio.evidence.findings import Finding
from studio.evidence.predicates import is_strict_int, is_strict_str, parse_utc_timestamp


def _finding(code: str, message: str, *, severity: str = "ERROR", execution_id: str | None = None,
             field: str | None = None, actual: Any = None) -> Finding:
    return Finding(code=code, severity=severity, message=message, execution_id=execution_id, field=field, actual=actual)


def validate_lineage(
    receipts: list[dict[str, Any]],
    *,
    require_known_parents: bool = False,
) -> tuple[bool, list[Finding]]:
    """Validate parent references, acyclicity, and parent/child chronology."""
    findings: list[Finding] = []
    rows = [r for r in receipts if isinstance(r, dict) and is_strict_str(r.get("execution_id"))]
    by_id = {str(r["execution_id"]): r for r in rows}

    graph: dict[str, list[str]] = {}
    for receipt in rows:
        child_id = str(receipt["execution_id"])
        parents = receipt.get("parent_execution_ids") or []
        if not isinstance(parents, list):
            findings.append(_finding("LINEAGE_PARENTS_INVALID", "parent_execution_ids is not a list", execution_id=child_id, field="parent_execution_ids", actual=parents))
            continue
        graph[child_id] = []
        for parent_id in parents:
            if not is_strict_str(parent_id) or not parent_id:
                findings.append(_finding("LINEAGE_PARENT_INVALID", "Parent execution id is empty or not a string", execution_id=child_id, field="parent_execution_ids", actual=parent_id))
                continue
            graph[child_id].append(parent_id)
            parent = by_id.get(parent_id)
            if parent is None:
                findings.append(_finding(
                    "LINEAGE_PARENT_MISSING",
                    "Parent execution is not present in the evaluated receipt population",
                    severity="ERROR" if require_known_parents else "WARNING",
                    execution_id=child_id, field="parent_execution_ids", actual=parent_id,
                ))
                continue
            parent_start = parse_utc_timestamp(parent.get("started_at_utc"))
            child_finish = parse_utc_timestamp(receipt.get("finished_at_utc"))
            if parent_start is None or child_finish is None:
                findings.append(_finding("LINEAGE_TIMESTAMP_INVALID", "Parent or child timestamp cannot be parsed", execution_id=child_id, field="started_at_utc/finished_at_utc"))
            elif parent_start > child_finish:
                findings.append(_finding(
                    "LINEAGE_CHRONOLOGY_INVALID",
                    "Child finished before parent started, making the claimed derivation impossible",
                    execution_id=child_id, field="parent_execution_ids", actual={"parent": parent_id, "parent_started_at_utc": parent.get("started_at_utc"), "child_finished_at_utc": receipt.get("finished_at_utc")},
                ))

    # DFS cycle detection over child -> parents edges.
    state: dict[str, int] = {}
    stack: list[str] = []

    def visit(node: str) -> None:
        state[node] = 1
        stack.append(node)
        for parent in graph.get(node, []):
            if parent not in graph:
                continue
            if state.get(parent) == 1:
                cycle = stack[stack.index(parent):] + [parent] if parent in stack else [node, parent]
                findings.append(_finding("LINEAGE_CYCLE", "Execution parent graph contains a cycle", execution_id=node, field="parent_execution_ids", actual=cycle))
            elif state.get(parent) != 2:
                visit(parent)
        stack.pop()
        state[node] = 2

    for execution_id in graph:
        if state.get(execution_id) is None:
            visit(execution_id)

    has_errors = any(f.severity == "ERROR" for f in findings)
    return not has_errors, findings


def check_event_chronology(
    events: list[dict[str, Any]],
    *,
    timestamp_key: str = "timestamp_utc",
    sequence_key: str = "seq",
) -> tuple[bool, list[Finding]]:
    """Require timestamps and sequence numbers to be monotonic in event order."""
    findings: list[Finding] = []
    previous_ts = None
    previous_seq = None
    for index, event in enumerate(events):
        if not isinstance(event, dict):
            findings.append(_finding("EVENT_INVALID", "Event is not an object", field=str(index), actual=type(event).__name__))
            continue
        ts = parse_utc_timestamp(event.get(timestamp_key))
        if ts is None:
            findings.append(_finding("EVENT_TIMESTAMP_INVALID", "Event timestamp is missing, naive, or invalid", field=f"{index}.{timestamp_key}", actual=event.get(timestamp_key)))
        elif previous_ts is not None and ts < previous_ts:
            findings.append(_finding("EVENT_TIMESTAMP_OUT_OF_ORDER", "Event timestamp moves backwards", field=f"{index}.{timestamp_key}", actual=event.get(timestamp_key)))
        if ts is not None:
            previous_ts = ts if previous_ts is None or ts >= previous_ts else previous_ts

        seq = event.get(sequence_key)
        if seq is not None:
            if not is_strict_int(seq):
                findings.append(_finding("EVENT_SEQUENCE_INVALID", "Event sequence is not a strict integer", field=f"{index}.{sequence_key}", actual=seq))
            else:
                if previous_seq is not None and seq <= previous_seq:
                    findings.append(_finding("EVENT_SEQUENCE_OUT_OF_ORDER", "Event sequence moves backwards", field=f"{index}.{sequence_key}", actual=seq))
                previous_seq = seq if previous_seq is None or not is_strict_int(previous_seq) or seq >= previous_seq else previous_seq
    return not findings, findings
