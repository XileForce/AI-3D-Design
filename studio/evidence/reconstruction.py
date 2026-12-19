"""Independent metric reconstruction for benchmark and campaign evidence.

All functions are pure: they consume immutable rows, recompute counts and metrics,
and return structured dictionaries with explicit findings instead of trusting
producer aggregate fields.
"""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from typing import Any, Sequence

from studio.evidence.findings import Finding
from studio.evidence.predicates import is_strict_bool, is_strict_int, is_strict_number, is_strict_str, parse_utc_timestamp


def _finding(code: str, message: str, *, severity: str = "ERROR", field: str | None = None,
             expected: Any = None, actual: Any = None) -> Finding:
    return Finding(code=code, severity=severity, message=message, field=field, expected=expected, actual=actual)


def _finite_nonnegative(value: Any) -> bool:
    return is_strict_number(value) and value >= 0


def _first_present(row: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in row:
            return row[key]
    return None


def _canonical_status(row: dict[str, Any], status_key: str) -> str:
    raw = row.get(status_key, row.get("execution_status"))
    if not isinstance(raw, str):
        return ""
    return raw.strip().upper().replace("-", "_").replace(" ", "_")


def _terminal_bucket(row: dict[str, Any], status_key: str) -> str | None:
    status = _canonical_status(row, status_key)
    expected_rejection = row.get("expected_rejection") is True or row.get("rejection_expected") is True or row.get("expected") is True
    if status in {"SUCCEEDED", "SUCCESS", "COMPLETED_SUCCESS", "VERIFIED", "PASS", "PASSED"}:
        return "successful"
    if status in {"FAILED", "FAIL", "ERROR", "CRASHED"}:
        return "failed"
    if status in {"EXPECTED_REJECTION", "EXPECTED_REJECTED", "REJECTED_EXPECTED"} or (expected_rejection and "REJECT" in status):
        return "expected_rejection"
    if status in {"UNEXPECTED_REJECTION", "UNEXPECTED_REJECTED", "REJECTED_UNEXPECTED", "REJECTED", "REJECTION"}:
        return "unexpected_rejection"
    if status == "BLOCKED":
        return "blocked"
    if status == "UNAVAILABLE":
        return "unavailable"
    if status in {"SKIPPED", "SKIP"}:
        return "skipped"
    return None


def reconstruct_population(
    scheduled_job_ids: Sequence[str],
    result_rows: Sequence[dict[str, Any]],
    *,
    job_id_key: str = "logical_job_id",
    status_key: str = "status",
) -> dict[str, Any]:
    """Reconstruct exact logical-job accounting without retry inflation."""
    findings: list[Finding] = []
    if not isinstance(scheduled_job_ids, Sequence) or isinstance(scheduled_job_ids, (str, bytes, bytearray)):
        return {"scheduled": 0, "findings": [_finding("SCHEDULED_POPULATION_INVALID", "scheduled_job_ids is not a sequence")], "reconciliation_clean": False}

    scheduled_ids: list[str] = []
    seen_scheduled: set[str] = set()
    for index, job_id in enumerate(scheduled_job_ids):
        if not is_strict_str(job_id) or not job_id.strip():
            findings.append(_finding("SCHEDULED_JOB_ID_INVALID", "Scheduled job id is empty or not a string", field=str(index), actual=job_id))
            continue
        if job_id in seen_scheduled:
            findings.append(_finding("SCHEDULED_JOB_ID_DUPLICATE", "Scheduled job id is duplicated", field=job_id_key, actual=job_id))
            continue
        seen_scheduled.add(job_id)
        scheduled_ids.append(job_id)
    if not scheduled_ids:
        findings.append(_finding("SCHEDULED_POPULATION_EMPTY", "Scheduled population is empty; it cannot be reconstructed from successful rows", expected="non-empty explicit schedule", actual=0))

    rows_by_job: dict[str, list[dict[str, Any]]] = defaultdict(list)
    row_classifications: list[dict[str, Any]] = []
    unscheduled_rows = 0
    invalid_rows = 0
    for index, row in enumerate(result_rows):
        if not isinstance(row, dict):
            invalid_rows += 1
            row_classifications.append({"row_index": index, "logical_job_id": None, "status": None, "bucket": None, "scheduled": False, "invalid_reason": "row_not_object"})
            findings.append(_finding("RESULT_ROW_INVALID", "Result row is not an object", field=str(index), actual=type(row).__name__))
            continue
        job_id = row.get(job_id_key)
        status = row.get(status_key, row.get("execution_status"))
        bucket = _terminal_bucket(row, status_key)
        if not is_strict_str(job_id) or not job_id.strip():
            invalid_rows += 1
            row_classifications.append({"row_index": index, "logical_job_id": job_id, "status": status, "bucket": bucket, "scheduled": False, "invalid_reason": "missing_logical_job_id"})
            findings.append(_finding("RESULT_JOB_ID_INVALID", "Result row lacks a non-empty logical job id", field=f"{index}.{job_id_key}", actual=job_id))
            continue
        scheduled = job_id in seen_scheduled
        row_classifications.append({"row_index": index, "logical_job_id": job_id, "status": status, "bucket": bucket, "scheduled": scheduled, "invalid_reason": None if scheduled else "unscheduled_logical_job"})
        if not scheduled:
            unscheduled_rows += 1
            findings.append(_finding("RESULT_JOB_UNSCHEDULED", "Result row refers to a job outside the explicit schedule", field=job_id_key, actual=job_id))
            continue
        rows_by_job[job_id].append(row)

    terminal_order = ("successful", "failed", "expected_rejection", "unexpected_rejection", "blocked", "unavailable", "skipped")
    terminal_by_job: dict[str, str] = {}
    bucket_ids: dict[str, list[str]] = {name: [] for name in terminal_order}
    conflicting_logical_jobs: list[str] = []
    unknown_status_rows = 0

    for job_id in scheduled_ids:
        rows = rows_by_job.get(job_id, [])
        terminal_buckets: list[str] = []
        for row in rows:
            bucket = _terminal_bucket(row, status_key)
            if bucket is None:
                unknown_status_rows += 1
                findings.append(_finding(
                    "RESULT_STATUS_UNRECOGNIZED",
                    "Result row has no recognized terminal status; it cannot be silently classified as success or rejection",
                    severity="WARNING",
                    field=status_key,
                    actual=row.get(status_key, row.get("execution_status")),
                ))
            elif bucket not in terminal_buckets:
                terminal_buckets.append(bucket)
        unique_terminal = set(terminal_buckets)
        # expected/unexpected rejection are mutually exclusive terminal classifications for one logical job.
        if len(unique_terminal) > 1:
            conflicting_logical_jobs.append(job_id)
            findings.append(_finding(
                "CONFLICTING_LOGICAL_JOB_OUTCOMES",
                "Repeated attempts for one logical job have conflicting terminal outcomes; the job is not counted in any terminal success/failure bucket",
                field=job_id_key,
                actual=sorted(unique_terminal),
            ))
            continue
        if terminal_buckets:
            chosen = terminal_buckets[0]
            terminal_by_job[job_id] = chosen
            bucket_ids[chosen].append(job_id)

    scheduled_count = len(scheduled_ids)
    attempted_ids = sorted(rows_by_job)
    completed_ids = sorted(job_id for job_id, bucket in terminal_by_job.items() if bucket in {"successful", "failed", "expected_rejection", "unexpected_rejection"})
    unaccounted_ids = [job_id for job_id in scheduled_ids if job_id not in terminal_by_job]
    counts = {
        "scheduled": scheduled_count,
        "attempted": len(attempted_ids),
        "completed": len(completed_ids),
        "successful": len(bucket_ids["successful"]),
        "failed": len(bucket_ids["failed"]),
        "expected_rejection": len(bucket_ids["expected_rejection"]),
        "unexpected_rejection": len(bucket_ids["unexpected_rejection"]),
        "blocked": len(bucket_ids["blocked"]),
        "unavailable": len(bucket_ids["unavailable"]),
        "skipped": len(bucket_ids["skipped"]),
        "unaccounted": len(unaccounted_ids),
    }
    additive = sum(counts[k] for k in ("successful", "failed", "expected_rejection", "unexpected_rejection", "blocked", "unavailable", "skipped", "unaccounted"))
    exact_reconciliation = additive == scheduled_count
    clean = exact_reconciliation and counts["unaccounted"] == 0 and not conflicting_logical_jobs and unscheduled_rows == 0 and invalid_rows == 0 and bool(scheduled_ids)
    if not exact_reconciliation:
        findings.append(_finding("POPULATION_RECONCILIATION_ERROR", "Terminal bucket counts do not reconcile exactly to the scheduled population", expected=scheduled_count, actual=additive))
    if counts["unaccounted"]:
        findings.append(_finding("POPULATION_UNACCOUNTED", "Scheduled jobs have no terminal outcome and must remain in the denominator", severity="WARNING", expected=0, actual=counts["unaccounted"]))

    return {
        **counts,
        "bucket_job_ids": {key: sorted(value) for key, value in bucket_ids.items()},
        "row_classifications": row_classifications,
        "attempted_job_ids": attempted_ids,
        "completed_job_ids": completed_ids,
        "unaccounted_job_ids": unaccounted_ids,
        "conflicting_logical_jobs": sorted(conflicting_logical_jobs),
        "unscheduled_row_count": unscheduled_rows,
        "invalid_row_count": invalid_rows,
        "unknown_status_row_count": unknown_status_rows,
        "additive_terminal_total": additive,
        "exact_reconciliation": exact_reconciliation,
        "reconciliation_clean": clean,
        "findings": findings,
    }


def _row_engine(row: dict[str, Any]) -> str:
    value = _first_present(row, "engine", "engine_id", "slicer_engine", "algorithm", "algorithm_id")
    return str(value) if value is not None else "<unknown>"


def _row_case(row: dict[str, Any]) -> str | None:
    value = _first_present(row, "case_id", "logical_job_id", "logical_case_id", "case", "case_name", "trial_id", "model_id", "input_id")
    return str(value) if value is not None and str(value) else None


def _numeric_field(row: dict[str, Any], keys: tuple[str, ...]) -> tuple[float | None, bool]:
    for key in keys:
        if key in row:
            value = row[key]
            if value is None:
                return None, True
            if _finite_nonnegative(value):
                return float(value), False
            return None, False
    return None, True


def reconstruct_slicer_aggregation(
    result_rows: Sequence[dict[str, Any]],
    *,
    expected_cases: int | None = None,
) -> dict[str, Any]:
    """Recompute slicer population, duration, material, and per-engine aggregates."""
    findings: list[Finding] = []
    rows = []
    for index, row in enumerate(result_rows):
        if isinstance(row, dict):
            rows.append(row)
        else:
            findings.append(_finding("SLICER_ROW_INVALID", "Slicer result row is not an object", field=str(index), actual=type(row).__name__))

    logical_ids = [_row_case(row) for row in rows]
    missing_logical_id_count = sum(1 for value in logical_ids if not value)
    if missing_logical_id_count:
        findings.append(_finding(
            "SLICER_LOGICAL_IDENTITY_MISSING",
            "Slicer rows without logical case identity cannot be deduplicated across retries; each is conservatively counted as an observed logical row",
            expected="logical case id on every row",
            actual=missing_logical_id_count,
        ))
    logical_jobs = len({x for x in logical_ids if x}) + missing_logical_id_count
    subprocess_invocations = 0
    for row in rows:
        value = row.get("subprocess_invocations")
        if value is not None:
            if is_strict_int(value) and value >= 0:
                subprocess_invocations += value
            else:
                findings.append(_finding("SUBPROCESS_INVOCATIONS_INVALID", "Explicit subprocess invocation count is not a nonnegative strict integer", actual=value))
        elif row.get("subprocess_invoked", True) is not False:
            subprocess_invocations += 1

    verified_output_count = len({
        (_row_engine(row), _row_case(row) or f"row-{index}")
        for index, row in enumerate(rows)
        if row.get("verified") is True or row.get("output_verified") is True or row.get("verified_output") is True or row.get("slice_verified") is True
    })
    duration_keys = ("estimated_print_duration_s", "print_duration_s", "estimated_print_s", "estimated_time_s", "duration_s")
    material_keys = ("material_usage_g", "material_used_g", "filament_usage_g", "filament_g", "material_g")
    prep_keys = ("preparation_duration_s", "prep_duration_s", "preparation_s", "preparation_time_s")

    total_prep = 0.0
    total_duration = 0.0
    total_material = 0.0
    missing_duration = 0
    missing_material = 0
    missing_preparation = 0
    invalid_numeric_rows = 0
    engine_rows: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for index, row in enumerate(rows):
        engine_rows[_row_engine(row)].append(row)
        prep, prep_missing = _numeric_field(row, prep_keys)
        if prep is not None:
            total_prep += prep
        elif prep_missing:
            missing_preparation += 1
        duration, duration_missing = _numeric_field(row, duration_keys)
        material, material_missing = _numeric_field(row, material_keys)
        if duration is None:
            missing_duration += 1
            findings.append(_finding("SLICER_DURATION_MISSING" if duration_missing else "SLICER_DURATION_INVALID", "Estimated print duration is missing or invalid; null is never treated as zero", field=str(index), actual=_first_present(row, *duration_keys)))
        else:
            total_duration += duration
        if material is None:
            missing_material += 1
            findings.append(_finding("SLICER_MATERIAL_MISSING" if material_missing else "SLICER_MATERIAL_INVALID", "Material usage is missing or invalid; null is never treated as zero", field=str(index), actual=_first_present(row, *material_keys)))
        else:
            total_material += material
        if (duration is None and not duration_missing) or (material is None and not material_missing) or (prep is None and not prep_missing):
            invalid_numeric_rows += 1

    if missing_preparation:
        findings.append(_finding(
            "SLICER_PREPARATION_MISSING",
            "Preparation duration is missing on one or more rows; the preparation total is partial rather than silently exact",
            expected=0,
            actual=missing_preparation,
        ))

    per_engine: dict[str, dict[str, Any]] = {}
    engine_case_sets: dict[str, set[str]] = {}
    for engine, grouped in engine_rows.items():
        durations = []
        materials = []
        preps = []
        verified_case_keys: set[str] = set()
        cases = set()
        for row in grouped:
            case = _row_case(row)
            if case:
                cases.add(case)
            duration, _ = _numeric_field(row, duration_keys)
            material, _ = _numeric_field(row, material_keys)
            prep, _ = _numeric_field(row, prep_keys)
            if duration is not None:
                durations.append(duration)
            if material is not None:
                materials.append(material)
            if prep is not None:
                preps.append(prep)
            if row.get("verified") is True or row.get("output_verified") is True or row.get("verified_output") is True or row.get("slice_verified") is True:
                verified_case_keys.add(case or f"unidentified:{id(row)}")
        engine_case_sets[engine] = cases
        per_engine[engine] = {
            "cases": len(cases) if cases else len(grouped),
            "verified": len(verified_case_keys),
            "missing_duration": len(grouped) - len(durations),
            "missing_material": len(grouped) - len(materials),
            "mean_prep_s": (sum(preps) / len(preps)) if preps else None,
        }

    nonempty_sets = {engine: cases for engine, cases in engine_case_sets.items() if cases}
    comparable = False
    differences: dict[str, Any] = {}
    if len(nonempty_sets) == len(engine_case_sets) and nonempty_sets:
        reference_engine = sorted(nonempty_sets)[0]
        reference = nonempty_sets[reference_engine]
        comparable = all(cases == reference for cases in nonempty_sets.values())
        differences = {
            engine: {
                "missing_relative_to_reference": sorted(reference - cases),
                "extra_relative_to_reference": sorted(cases - reference),
            }
            for engine, cases in sorted(nonempty_sets.items()) if cases != reference
        }
    if not comparable and len(engine_case_sets) > 1:
        findings.append(_finding(
            "SLICER_COMPARABLE_COVERAGE_MISMATCH",
            "Engines were not evaluated over the exact same case population",
            expected="identical case sets per engine",
            actual=differences or {engine: sorted(cases) for engine, cases in engine_case_sets.items()},
        ))

    if expected_cases is not None:
        if not is_strict_int(expected_cases) or expected_cases < 0:
            findings.append(_finding("EXPECTED_CASES_INVALID", "expected_cases is not a nonnegative strict integer", actual=expected_cases))
        elif logical_jobs != expected_cases:
            findings.append(_finding("SLICER_CASE_DENOMINATOR_MISMATCH", "Logical slicing case count differs from expected denominator", expected=expected_cases, actual=logical_jobs))

    return {
        "logical_jobs": logical_jobs,
        "subprocess_invocations": subprocess_invocations,
        "verified_output_count": verified_output_count,
        "total_preparation_duration_s": total_prep,
        "total_estimated_print_duration_s": total_duration,
        "total_material_usage_g": total_material,
        "missing_duration_count": missing_duration,
        "missing_material_count": missing_material,
        "missing_preparation_count": missing_preparation,
        "invalid_numeric_row_count": invalid_numeric_rows,
        "per_engine": per_engine,
        "comparable_case_coverage": {
            "comparable": comparable,
            "engine_case_counts": {engine: len(cases) for engine, cases in sorted(engine_case_sets.items())},
            "differences": differences,
        },
        "findings": findings,
    }

def _event_type(row: dict[str, Any]) -> str:
    return str(row.get("event_type") or row.get("type") or "").strip().upper().replace("-", "_").replace(" ", "_")


def _candidate_value(row: dict[str, Any]) -> Any:
    return _first_present(row, "candidate_id", "selected_candidate", "candidate", "candidate_index", "configuration_id")


def _candidate_key(value: Any) -> str:
    if isinstance(value, (str, int, float, bool)) or value is None:
        return repr(value)
    return repr(value)


def reconstruct_optimizer_budget(
    ledger_events: Sequence[dict[str, Any]],
    *,
    budget_trials: int | None = None,
    budget_expense_s: float | None = None,
    allow_overrun: bool = False,
) -> dict[str, Any]:
    """Reconstruct optimizer evaluations, expense, selection, and stopping integrity."""
    findings: list[Finding] = []
    rows: list[dict[str, Any]] = []
    for index, row in enumerate(ledger_events):
        if isinstance(row, dict):
            rows.append(row)
        else:
            findings.append(_finding("LEDGER_ROW_INVALID", "Ledger event is not an object", field=str(index), actual=type(row).__name__))

    # Verify supplied ordering metadata without requiring one particular clock scheme.

    sequence_values = [row.get("seq") for row in rows if row.get("seq") is not None]
    if any(not is_strict_int(seq) for seq in sequence_values):
        findings.append(_finding("LEDGER_SEQUENCE_INVALID", "Ledger sequence is not a strict integer", actual=sequence_values))
    elif sequence_values != sorted(sequence_values) or len(set(sequence_values)) != len(sequence_values):
        findings.append(_finding("LEDGER_SEQUENCE_NONMONOTONIC", "Ledger sequence numbers are not strictly increasing", actual=sequence_values))
    parsed_times = []
    for row in rows:
        if "timestamp_utc" in row:
            ts = parse_utc_timestamp(row.get("timestamp_utc"))
            if ts is None:
                findings.append(_finding("LEDGER_TIMESTAMP_INVALID", "Ledger timestamp is missing timezone or invalid", actual=row.get("timestamp_utc")))
            else:
                parsed_times.append(ts)
    if parsed_times != sorted(parsed_times):
        findings.append(_finding("LEDGER_CHRONOLOGY_INVALID", "Ledger timestamps are not chronological", actual=[row.get("timestamp_utc") for row in rows]))

    semantic_rank = {
        "AVAILABLE_BEFORE_DECISION": 10,
        "PREDICTED_COST": 20,
        "PREDICTED_COST_S": 20,
        "SELECTED_CANDIDATE": 30,
        "CANDIDATE_SELECTED": 30,
        "EVALUATION_STARTED": 40,
        "EVALUATION_COMPLETED": 50,
        "REALIZED_COST": 60,
        "REALIZED_COST_S": 60,
    }
    semantic_positions: dict[str, list[tuple[int, int]]] = defaultdict(list)
    evaluations: list[tuple[int, dict[str, Any]]] = []
    expense_rows: list[tuple[int, dict[str, Any], float]] = []
    observed_values: dict[str, tuple[Any, float]] = {}
    eligibility: dict[str, bool] = {}
    selected_candidate = None
    stopping_reason = None
    decision_rows: list[tuple[int, dict[str, Any]]] = []

    for index, row in enumerate(rows):
        etype = _event_type(row)
        candidate = _candidate_value(row)
        ckey = _candidate_key(candidate)
        if etype in semantic_rank:
            if candidate is None:
                findings.append(_finding("LEDGER_CANDIDATE_ID_INVALID", "Causal ledger event lacks a candidate identity", field=f"{index}.candidate_id", actual=etype))
            else:
                semantic_positions[ckey].append((index, semantic_rank[etype]))
        if etype == "CANDIDATE_ELIGIBILITY_CHECKED" or "eligible" in row or "eligibility_checked" in row:
            if candidate is not None:
                value = row.get("eligible", row.get("eligibility_checked"))
                if is_strict_bool(value):
                    eligibility[ckey] = eligibility.get(ckey, True) and value
                elif "eligible" in row or "eligibility_checked" in row:
                    findings.append(_finding("ELIGIBILITY_VALUE_INVALID", "Eligibility is not a strict boolean", field="eligible", actual=value))
        is_evaluation_completion = etype in {"EVALUATION_COMPLETED", "EVALUATION"} or (not etype and candidate is not None and row.get("realized_cost_s") is not None)
        if is_evaluation_completion:
            if candidate is None:
                findings.append(_finding("LEDGER_CANDIDATE_ID_INVALID", "Evaluation completion lacks a candidate identity", field=f"{index}.candidate_id", actual=None))
            evaluations.append((index, row))
        cost = row.get("realized_cost_s", row.get("cost_s"))
        cost_is_evaluation_cost = etype in {"EVALUATION_COMPLETED", "EVALUATION"} or (not etype and candidate is not None)
        if cost is not None and cost_is_evaluation_cost:
            if _finite_nonnegative(cost):
                expense_rows.append((index, row, float(cost)))
            else:
                findings.append(_finding("REALIZED_COST_INVALID", "Realized cost is negative, non-finite, boolean, or non-numeric", field="realized_cost_s", actual=cost))
        value = _first_present(row, "objective_value", "value", "score", "regret")
        if is_evaluation_completion and candidate is not None and is_strict_number(value):
            key = _candidate_key(candidate)
            if key not in observed_values or float(value) < observed_values[key][1]:
                observed_values[key] = (candidate, float(value))
        if etype == "FINAL_SELECTION" or "selected_candidate_id" in row:
            selected_candidate = row.get("selected_candidate_id", candidate if etype == "FINAL_SELECTION" else selected_candidate)
        if etype in {"DECISION", "STOPPING_DECISION", "SELECTION_DECISION", "BUDGET_DECISION"} or "stopping_reason" in row:
            stopping_reason = row.get("stopping_reason", stopping_reason)
            decision_rows.append((index, row))

    for candidate_key, positions in semantic_positions.items():
        ranks = [rank for _, rank in positions]
        if ranks != sorted(ranks):
            findings.append(_finding(
                "LEDGER_SEMANTIC_ORDER_INVALID",
                "Candidate ledger violates causal order: availability/prediction must precede selection, evaluation start/completion, and realized cost",
                field="event_type",
                actual={"candidate_key": candidate_key, "positions": positions},
            ))
    actual_evaluations = len(evaluations)
    configuration_keys = set()
    for _, row in evaluations:
        configuration = _first_present(row, "effective_configuration_id", "configuration_fingerprint", "config_fingerprint", "candidate_id", "candidate", "candidate_index")
        configuration_keys.add(_candidate_key(configuration))
    unique_effective_configurations = len(configuration_keys)
    cumulative_expense_s = sum(cost for _, _, cost in expense_rows)

    completed_keys = {_candidate_key(_candidate_value(row)) for _, row in evaluations}
    completed_positions: dict[str, int] = {}
    for index, row in evaluations:
        key = _candidate_key(_candidate_value(row))
        if key not in completed_positions:
            completed_positions[key] = index
    future_cost_leakage = False
    leakage_details: list[dict[str, Any]] = []

    for index, row in decision_rows:
        candidate = _first_present(row, "selected_candidate", "candidate_id", "candidate", "unevaluated_candidate_id")
        ckey = _candidate_key(candidate)
        cited_realized = _first_present(row, "cited_realized_cost_s", "realized_cost_s")
        for flag_key in ("decision_used_realized_cost", "used_realized_cost"):
            if flag_key in row and not is_strict_bool(row[flag_key]):
                findings.append(_finding("REALIZED_COST_USE_FLAG_INVALID", "Realized-cost-use flag is not a strict boolean", field=flag_key, actual=row[flag_key]))
        explicit_use = row.get("decision_used_realized_cost") is True or row.get("used_realized_cost") is True
        already_evaluated = ckey in completed_keys and completed_positions[ckey] < index
        if explicit_use and not already_evaluated:
            future_cost_leakage = True
            leakage_details.append({"decision_index": index, "candidate_id": candidate, "reason": "explicit_realized_cost_use_before_evaluation"})
        if cited_realized is not None and candidate is not None and not already_evaluated:
            future_cost_leakage = True
            leakage_details.append({"decision_index": index, "candidate_id": candidate, "reason": "unevaluated_realized_cost_cited"})
        predicted = row.get("predicted_cost_s")
        reason_text = str(row.get("stopping_reason") or "").lower()
        if (
            candidate is not None and cited_realized is not None and not already_evaluated
            and budget_expense_s is not None and _finite_nonnegative(predicted)
            and ("budget" in reason_text or "cost" in reason_text or "expense" in reason_text)
        ):
            # If the producer claims it stopped for budget/cost while citing hidden realized
            # cost for an unevaluated candidate, the stop used information unavailable at decision time.
            future_cost_leakage = True
            leakage_details.append({"decision_index": index, "candidate_id": candidate, "reason": "budget_stop_used_future_cost"})

    if future_cost_leakage:
        findings.append(_finding("FUTURE_COST_LEAKAGE", "Stopping or selection decision used realized cost information unavailable before evaluation", actual=leakage_details))

    budget_overruns: list[dict[str, Any]] = []
    if budget_trials is not None:
        if not is_strict_int(budget_trials) or budget_trials < 0:
            findings.append(_finding("TRIAL_BUDGET_INVALID", "budget_trials is not a nonnegative strict integer", actual=budget_trials))
        elif actual_evaluations > budget_trials:
            budget_overruns.append({"dimension": "trials", "budget": budget_trials, "actual": actual_evaluations})
    if budget_expense_s is not None:
        if not is_strict_number(budget_expense_s) or budget_expense_s < 0:
            findings.append(_finding("EXPENSE_BUDGET_INVALID", "budget_expense_s is not a finite nonnegative number", actual=budget_expense_s))
        elif cumulative_expense_s > float(budget_expense_s) + 1e-9:
            budget_overruns.append({"dimension": "expense_s", "budget": float(budget_expense_s), "actual": cumulative_expense_s})
    if budget_overruns:
        findings.append(_finding("BUDGET_OVERRUN", "Observed optimizer execution exceeded one or more budgets", actual=budget_overruns))

    selected_key = _candidate_key(selected_candidate)
    selected_was_evaluated = selected_candidate is not None and selected_key in completed_keys
    if selected_candidate is not None and not selected_was_evaluated:
        findings.append(_finding("SELECTED_CANDIDATE_NOT_EVALUATED", "Final selected candidate is absent from the independently reconstructed evaluation set", actual=selected_candidate))
    if selected_candidate is None:
        selected_candidate_eligible = None
    elif selected_key in eligibility:
        selected_candidate_eligible = eligibility[selected_key]
    else:
        selected_candidate_eligible = None
    if selected_candidate_eligible is False:
        findings.append(_finding("SELECTED_CANDIDATE_INELIGIBLE", "Final selection is marked ineligible", actual=selected_candidate))
    best_pair = min(observed_values.values(), key=lambda pair: pair[1]) if observed_values else (None, None)
    best_observed_candidate_id, best_observed_value = best_pair

    ineligible_reasons = []
    if future_cost_leakage:
        ineligible_reasons.append("future_cost_leakage")
    if budget_overruns and not allow_overrun:
        ineligible_reasons.append("budget_overrun")
    if selected_candidate is None:
        ineligible_reasons.append("missing_selection")
    if selected_candidate is not None and not selected_was_evaluated:
        ineligible_reasons.append("selected_not_evaluated")
    if selected_candidate_eligible is False:
        ineligible_reasons.append("selected_ineligible")
    elif selected_candidate is not None and selected_candidate_eligible is None:
        ineligible_reasons.append("selected_eligibility_unproven")
    ledger_integrity_codes = {
        "LEDGER_ROW_INVALID",
        "LEDGER_SEQUENCE_INVALID",
        "LEDGER_SEQUENCE_NONMONOTONIC",
        "LEDGER_TIMESTAMP_INVALID",
        "LEDGER_CHRONOLOGY_INVALID",
        "LEDGER_SEMANTIC_ORDER_INVALID",
        "LEDGER_CANDIDATE_ID_INVALID",
        "ELIGIBILITY_VALUE_INVALID",
        "REALIZED_COST_INVALID",
        "REALIZED_COST_USE_FLAG_INVALID",
    }
    if any(finding.code in ledger_integrity_codes for finding in findings):
        ineligible_reasons.append("ledger_integrity_invalid")

    return {
        "actual_evaluations": actual_evaluations,
        "unique_effective_configurations": unique_effective_configurations,
        "cumulative_expense_s": cumulative_expense_s,
        "budget_overruns": budget_overruns,
        "selected_candidate_id": selected_candidate,
        "selected_candidate_eligible": selected_candidate_eligible,
        "selected_was_evaluated": selected_was_evaluated,
        "best_observed_candidate_id": best_observed_candidate_id,
        "best_observed_value": best_observed_value,
        "stopping_reason": stopping_reason,
        "future_cost_leakage_detected": future_cost_leakage,
        "future_cost_leakage_details": leakage_details,
        "matched_comparison_eligible": not ineligible_reasons,
        "matched_comparison_ineligibility_reasons": ineligible_reasons,
        "evaluated_candidate_ids": [_candidate_value(row) for _, row in evaluations],
        "findings": findings,
    }


def _objective_value(row: dict[str, Any], primary: str, *aliases: str) -> Any:
    return _first_present(row, primary, *aliases)


def reconstruct_regret_decomposition(
    rows: Sequence[dict[str, Any]],
    *,
    sense: str = "minimize",
    tol: float = 1e-6,
) -> dict[str, Any]:
    """Recompute nested generation/scheduling/selection regret decompositions."""
    findings: list[Finding] = []
    if sense not in {"minimize", "maximize"}:
        findings.append(_finding("REGRET_SENSE_INVALID", "sense must be minimize or maximize", expected=["minimize", "maximize"], actual=sense))
        return {"rows": [], "row_count": 0, "computational_validity": "INVALID", "findings": findings}
    if not is_strict_number(tol) or tol < 0:
        findings.append(_finding("REGRET_TOLERANCE_INVALID", "tolerance is not a finite nonnegative number", actual=tol))
        return {"rows": [], "row_count": 0, "computational_validity": "INVALID", "findings": findings}

    reconstructed_rows = []
    valid = True
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            valid = False
            findings.append(_finding("REGRET_ROW_INVALID", "Regret row is not an object", field=str(index), actual=type(row).__name__))
            continue
        best_d = _objective_value(row, "best_d", "best_domain", "best_domain_s", "best_design")
        best_g = _objective_value(row, "best_g", "best_generated", "best_generated_s", "best_generation_config")
        best_e = _objective_value(row, "best_e", "best_evaluated", "best_evaluated_s")
        obj_selected = _objective_value(row, "obj_selected", "selected", "selected_s", "selected_seconds", "selected_objective", "objective_selected")
        values = {"best_d": best_d, "best_g": best_g, "best_e": best_e, "obj_selected": obj_selected}
        if any(not is_strict_number(value) for value in values.values()):
            valid = False
            findings.append(_finding("REGRET_VALUE_INVALID", "Nested best/selected objective values must be finite non-boolean numbers", field=str(index), actual=values))
            continue

        if sense == "minimize":
            generation = float(best_g) - float(best_d)
            scheduling = float(best_e) - float(best_g)
            selection = float(obj_selected) - float(best_e)
            total = float(obj_selected) - float(best_d)
            ordering_ok = float(best_d) <= float(best_g) + tol and float(best_g) <= float(best_e) + tol and float(best_e) <= float(obj_selected) + tol
        else:
            generation = float(best_d) - float(best_g)
            scheduling = float(best_g) - float(best_e)
            selection = float(best_e) - float(obj_selected)
            total = float(best_d) - float(obj_selected)
            ordering_ok = float(best_d) + tol >= float(best_g) and float(best_g) + tol >= float(best_e) and float(best_e) + tol >= float(obj_selected)

        components = {"generation_regret": generation, "scheduling_regret": scheduling, "selection_regret": selection, "total_regret": total}
        row_findings = []
        reported_component_mismatches: dict[str, dict[str, Any]] = {}
        for component_name, recomputed_value in components.items():
            if component_name in row:
                reported_value = row[component_name]
                if not is_strict_number(reported_value) or abs(float(reported_value) - recomputed_value) > tol:
                    reported_component_mismatches[component_name] = {"reported": reported_value, "reconstructed": recomputed_value}
        if reported_component_mismatches:
            valid = False
            row_findings.append("reported_component_mismatch")
            findings.append(_finding(
                "REGRET_REPORTED_COMPONENT_MISMATCH",
                "Producer-reported regret component differs from independent nested-objective reconstruction",
                field=str(index),
                actual=reported_component_mismatches,
            ))
        if not ordering_ok:
            valid = False
            row_findings.append("nested_domain_ordering")
            findings.append(_finding("REGRET_NESTED_DOMAIN_ORDER_INVALID", "Nested-domain objective ordering is inconsistent with the optimization sense", field=str(index), actual=values))
        for name, value in components.items():
            if value < -tol:
                valid = False
                row_findings.append(name)
                findings.append(_finding("REGRET_NEGATIVE_INVALID", "Regret component is negative beyond tolerance", field=f"{index}.{name}", actual=value))
        identity_error = abs((generation + scheduling + selection) - total)
        if identity_error > tol:
            valid = False
            row_findings.append("decomposition_identity")
            findings.append(_finding("REGRET_DECOMPOSITION_IDENTITY_ERROR", "generation + scheduling + selection does not reconstruct total regret", field=str(index), expected=0.0, actual=identity_error))

        selected_candidate = _first_present(row, "selected_candidate_id", "selected_candidate", "candidate_id")
        evaluated = _first_present(row, "evaluated_candidate_ids", "evaluated_candidates", "evaluated")
        if selected_candidate is None:
            valid = False
            findings.append(_finding("REGRET_SELECTED_MISSING", "Regret row lacks a selected candidate", field=str(index)))
        elif evaluated is None:
            valid = False
            findings.append(_finding("REGRET_EVALUATED_SET_MISSING", "Regret row lacks the evaluated candidate set needed to verify selection", field=str(index), actual=selected_candidate))
        elif isinstance(evaluated, (list, tuple, set)) and selected_candidate not in evaluated:
            valid = False
            findings.append(_finding("REGRET_SELECTED_NOT_EVALUATED", "Selected candidate is absent from the evaluated set", field=str(index), actual=selected_candidate))
        if row.get("selected_feasible") is False or row.get("feasible") is False:
            valid = False
            findings.append(_finding("REGRET_SELECTED_INFEASIBLE", "Selected configuration is marked infeasible", field=str(index), actual=selected_candidate))
        if row.get("claims_global_optimum") is True:
            valid = False
            findings.append(_finding("GLOBAL_OPTIMUM_CLAIM_UNSUPPORTED", "Nested regret evidence cannot support a claim of global optimum", field=str(index), actual=selected_candidate))

        reconstructed_rows.append({
            **row,
            "generation_regret": generation,
            "scheduling_regret": scheduling,
            "selection_regret": selection,
            "total_regret": total,
            "decomposition_identity_error": identity_error,
            "reported_component_mismatches": reported_component_mismatches,
            "nested_domain_order_valid": ordering_ok,
            "row_findings": row_findings,
        })

    row_count = len(reconstructed_rows)
    return {
        "rows": reconstructed_rows,
        "row_count": row_count,
        "mean_total_regret": (sum(r["total_regret"] for r in reconstructed_rows) / row_count) if row_count else None,
        "max_total_regret": max((r["total_regret"] for r in reconstructed_rows), default=None),
        "computational_validity": "VALID" if valid and row_count > 0 else "INVALID",
        "findings": findings,
    }

def _percentile(sorted_values: list[float], quantile: float) -> float:
    if not sorted_values:
        raise ValueError("empty percentile population")
    if len(sorted_values) == 1:
        return sorted_values[0]
    position = (len(sorted_values) - 1) * quantile
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return sorted_values[int(position)]
    fraction = position - lower
    return sorted_values[lower] * (1.0 - fraction) + sorted_values[upper] * fraction


def _stat_summary(values: list[float]) -> dict[str, Any]:
    ordered = sorted(values)
    return {
        "count": len(values),
        "mean": statistics.fmean(values),
        "median": statistics.median(values),
        "p90": _percentile(ordered, 0.90),
        "p95": _percentile(ordered, 0.95),
        "max": max(values),
        "min": min(values),
    }


def _input_identity(row: dict[str, Any]) -> Any:
    value = _first_present(row, "manufacturing_input_id", "input_id", "input_signature", "input_fingerprint", "configuration_fingerprint")
    if value is not None:
        return value
    seed = row.get("seed")
    family = row.get("family", row.get("family_id"))
    if seed is not None:
        return ("seed-family", seed, family)
    return None


def reconstruct_statistics(
    raw_cases: Sequence[dict[str, Any]],
    reported: dict[str, Any] | None = None,
    *,
    value_key: str = "regret",
    baseline_key: str | None = None,
    family_key: str = "family",
    tol: float = 1e-4,
) -> dict[str, Any]:
    """Recompute benchmark statistics from raw cases and assess experiment validity separately."""
    findings: list[Finding] = []
    if not is_strict_number(tol) or tol < 0:
        return {
            "computational_validity": "INVALID",
            "experimental_validity": "INVALID",
            "findings": [_finding("STATISTICS_TOLERANCE_INVALID", "tolerance is not finite and nonnegative", actual=tol)],
        }

    values: list[float] = []
    families: set[Any] = set()
    pairing_ids: set[Any] = set()
    input_identities: list[Any] = []
    invalid_rows = 0
    invalid_paired_rows = 0
    paired_diffs: list[float] = []

    for index, row in enumerate(raw_cases):
        if not isinstance(row, dict):
            invalid_rows += 1
            findings.append(_finding("STATISTICS_ROW_INVALID", "Raw case is not an object", field=str(index), actual=type(row).__name__))
            continue
        value = row.get(value_key)
        if not is_strict_number(value):
            invalid_rows += 1
            findings.append(_finding("STATISTICS_VALUE_INVALID", "Raw statistic value is missing, boolean, non-finite, or non-numeric", field=f"{index}.{value_key}", actual=value))
            continue
        values.append(float(value))
        if family_key in row:
            families.add(repr(row[family_key]))
        pairing = _first_present(row, "pairing_id", "pair_id", "instance_id")
        if pairing is not None:
            pairing_ids.add(repr(pairing))
        identity = _input_identity(row)
        if identity is not None:
            input_identities.append(identity)
        if baseline_key is not None:
            baseline = row.get(baseline_key)
            if is_strict_number(baseline):
                paired_diffs.append(float(value) - float(baseline))
            else:
                invalid_paired_rows += 1
                findings.append(_finding("PAIRED_BASELINE_INVALID", "Paired baseline value is missing or non-finite", field=f"{index}.{baseline_key}", actual=baseline))

    computable = bool(values) and invalid_rows == 0
    if not values:
        findings.append(_finding("STATISTICS_POPULATION_EMPTY", "No valid raw cases are available for independent statistical reconstruction", expected="non-empty raw case population", actual=0))
    stats = _stat_summary(values) if values else {"count": 0, "mean": None, "median": None, "p90": None, "p95": None, "max": None, "min": None}
    stats["families_count"] = len(families)
    stats["unique_pairing_ids"] = len(pairing_ids)

    paired_summary = None
    if baseline_key is not None:
        paired_summary = _stat_summary(paired_diffs) if paired_diffs else {"count": 0, "mean": None, "median": None, "p90": None, "p95": None, "max": None, "min": None}
        stats["paired_diffs"] = paired_summary
        stats["paired_count"] = len(paired_diffs)

    mismatches: list[dict[str, Any]] = []
    if reported:
        comparison_keys = ["count", "mean", "median", "p90", "p95", "max", "min", "families_count", "unique_pairing_ids"]
        for key in comparison_keys:
            if key not in reported:
                continue
            expected = reported[key]
            actual = stats.get(key)
            if key in {"count", "families_count", "unique_pairing_ids"}:
                match = is_strict_int(expected) and expected == actual
            else:
                match = is_strict_number(expected) and actual is not None and abs(float(expected) - float(actual)) <= tol
            if not match:
                mismatches.append({"metric": key, "reported": expected, "reconstructed": actual})
        if baseline_key is not None and "paired_mean" in reported:
            actual = paired_summary.get("mean") if paired_summary else None
            expected = reported["paired_mean"]
            if not (is_strict_number(expected) and actual is not None and abs(float(expected) - float(actual)) <= tol):
                mismatches.append({"metric": "paired_mean", "reported": expected, "reconstructed": actual})

        bootstrap_draws = reported.get("bootstrap_draws", reported.get("bootstrap_count"))
        bootstrap_distribution = reported.get("bootstrap_distribution", reported.get("bootstrap_statistics"))
        if bootstrap_draws is not None:
            if not is_strict_int(bootstrap_draws) or bootstrap_draws < 0:
                mismatches.append({"metric": "bootstrap_draws", "reported": bootstrap_draws, "reconstructed": "invalid"})
            elif bootstrap_distribution is not None:
                actual_count = len(bootstrap_distribution) if isinstance(bootstrap_distribution, (list, tuple)) else None
                if actual_count != bootstrap_draws:
                    mismatches.append({"metric": "bootstrap_draws", "reported": bootstrap_draws, "reconstructed": actual_count})
            else:
                findings.append(_finding(
                    "BOOTSTRAP_COUNT_UNVERIFIABLE",
                    "Bootstrap draw count is reported without raw bootstrap distribution evidence",
                    severity="WARNING",
                    field="bootstrap_draws",
                    actual=bootstrap_draws,
                ))
    for mismatch in mismatches:
        findings.append(_finding(
            "RECONSTRUCTED_METRIC_MISMATCH",
            "Reported statistic differs from independent raw-case reconstruction beyond tolerance",
            field=mismatch["metric"],
            expected=mismatch["reconstructed"],
            actual=mismatch["reported"],
        ))

    # Experimental validity is deliberately separate from arithmetic computability.
    experimental_validity = "VALID"
    experimental_reasons: list[str] = []
    if not values:
        experimental_validity = "INVALID"
        experimental_reasons.append("empty_population")
    if input_identities and len(set(map(repr, input_identities))) < len(input_identities):
        experimental_validity = "INVALID"
        experimental_reasons.append("duplicate_input_population")
    if reported:
        unique_inputs = reported.get("unique_manufacturing_inputs")
        if is_strict_int(unique_inputs) and unique_inputs < len(values):
            experimental_validity = "INVALID"
            experimental_reasons.append("collapsed_manufacturing_inputs")
        expected_families = reported.get("expected_families", reported.get("families_required"))
        if is_strict_int(expected_families) and len(families) < expected_families:
            experimental_validity = "INVALID"
            experimental_reasons.append("insufficient_family_diversity")
        if reported.get("diversity_disclosed") is True and experimental_validity == "VALID":
            experimental_validity = "LIMITED"
            experimental_reasons.append("diversity_limitation_disclosed")
    if experimental_validity == "VALID" and not (families or pairing_ids or input_identities):
        experimental_validity = "LIMITED"
        experimental_reasons.append("diversity_unproven")
    if experimental_validity == "VALID":
        if len(values) < 2:
            experimental_validity = "LIMITED"
            experimental_reasons.append("very_small_population")
        elif families and len(families) < 2:
            experimental_validity = "LIMITED"
            experimental_reasons.append("single_family")

    computational_validity = "VALID" if computable and not mismatches and invalid_paired_rows == 0 else "INVALID"
    return {
        **stats,
        "paired_diffs": paired_diffs,
        "paired_summary": paired_summary,
        "reported_metric_mismatches": mismatches,
        "computational_validity": computational_validity,
        "experimental_validity": experimental_validity,
        "experimental_validity_reasons": experimental_reasons,
        "findings": findings,
    }





