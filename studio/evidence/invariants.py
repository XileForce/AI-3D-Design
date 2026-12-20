"""Generalized cross-field evidence invariants.

These helpers are intentionally independent of any one capability contract.  They
compare two or more independently reported fields, reconstruct populations or
ledgers where raw rows are available, and return ``(passed, message)`` so the
production contract evaluator can attribute semantic rejection without raising.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Iterable

from studio.evidence.predicates import is_strict_int, is_strict_number, is_strict_str, parse_utc_timestamp

INVARIANT_CATEGORIES = (
    "CARDINALITY_BOUND",
    "SUBSET_RELATION",
    "CHRONOLOGICAL_ORDER",
    "STATE_MACHINE_VALIDITY",
    "MANDATORY_EVENT_SEQUENCE",
    "DECLARED_ACTUAL_EQUALITY",
    "PARENT_CHILD_IDENTITY",
    "BUDGET_LEDGER_RECONCILIATION",
    "CAMPAIGN_POPULATION_CONSISTENCY",
    "AGGREGATE_RECONSTRUCTION",
)

INITIATION_STATES = frozenset({"start", "started", "print_started", "job_started"})
ACTIVE_MANUFACTURING_STATES = frozenset({
    "printing", "active", "in_progress", "heating", "layer_progress", "paused", "resumed",
})
TERMINAL_STATES = frozenset({"completed", "failed", "cancelled", "canceled", "aborted", "terminal"})
LIFECYCLE_STATES = INITIATION_STATES | ACTIVE_MANUFACTURING_STATES | TERMINAL_STATES


def check_cardinality_bound(
    subset_count: Any,
    total_count: Any,
    *,
    subset_label: str = "subset_count",
    total_label: str = "total_count",
    minimum: int = 0,
) -> tuple[bool, str]:
    """Require a strict integer subset cardinality not to exceed its population."""
    if not is_strict_int(total_count) or total_count < 0:
        return False, f"{total_label} must be a nonnegative strict integer"
    if not is_strict_int(subset_count) or subset_count < minimum:
        return False, f"{subset_label} must be a strict integer >= {minimum}"
    if subset_count > total_count:
        return False, f"{subset_label} ({subset_count}) cannot exceed {total_label} ({total_count})"
    return True, ""


def check_subset_relation(
    members: Any,
    domain: Any,
    *,
    members_label: str = "members",
    domain_label: str = "domain",
    require_nonempty: bool = True,
    reject_duplicates: bool = True,
) -> tuple[bool, str]:
    """Require every member to belong to the independently declared domain."""
    if isinstance(members, (str, bytes)) or not isinstance(members, (list, tuple, set, frozenset)):
        return False, f"{members_label} must be a collection"
    if isinstance(domain, (str, bytes)) or not isinstance(domain, (list, tuple, set, frozenset)):
        return False, f"{domain_label} must be a collection"
    member_list = list(members)
    try:
        domain_set = set(domain)
        member_set = set(member_list)
    except TypeError:
        return False, f"{members_label} or {domain_label} contains unhashable/non-scalar identities"
    if require_nonempty and not member_list:
        return False, f"{members_label} must not be empty"
    if reject_duplicates and len(member_set) != len(member_list):
        return False, f"{members_label} contains duplicate identities"
    missing = [member for member in member_list if member not in domain_set]
    if missing:
        return False, f"{members_label} contains identities outside {domain_label}: {missing!r}"
    return True, ""


def _timestamp_value(item: Any) -> Any:
    if isinstance(item, dict):
        for key in ("timestamp_utc", "timestamp", "time_utc", "at_utc"):
            if key in item:
                return item.get(key)
        return None
    return item


def check_chronological_order(
    timestamps: Any,
    *,
    strict: bool = False,
    label: str = "timestamps",
) -> tuple[bool, str]:
    """Require ISO timestamps, or event dictionaries carrying them, to be ordered."""
    if not isinstance(timestamps, (list, tuple)) or not timestamps:
        return False, f"{label} must be a non-empty ordered collection"
    parsed = []
    for index, item in enumerate(timestamps):
        raw = _timestamp_value(item)
        value = parse_utc_timestamp(raw)
        if value is None:
            return False, f"{label}[{index}] is missing or is not a timezone-aware UTC timestamp"
        parsed.append(value)
    for index, (left, right) in enumerate(zip(parsed, parsed[1:])):
        if left > right or (strict and left == right):
            relation = "after or equal to" if strict else "after"
            return False, f"{label}[{index}] occurs {relation} {label}[{index + 1}]"
    return True, ""


def _transition_event(item: Any) -> str | None:
    if isinstance(item, str):
        return item.strip().lower()
    if isinstance(item, dict):
        value = item.get("event") or item.get("type") or item.get("state")
        if isinstance(value, str):
            return value.strip().lower()
    return None


def check_physical_lifecycle_state_machine(
    transitions: Any,
    *,
    session_class: str | None = None,
    expected_occurrence_id: str | None = None,
) -> tuple[bool, str]:
    """Validate a complete initiation -> active manufacturing -> terminal lifecycle."""
    if session_class == "mid_print":
        return False, "a mid_print observation session cannot establish a complete start-to-finish physical lifecycle"
    if not isinstance(transitions, list) or not transitions:
        return False, "lifecycle transitions are missing or empty"

    events: list[str] = []
    dict_rows = 0
    timestamp_rows: list[dict[str, Any]] = []
    occurrence_ids: list[str] = []
    for index, item in enumerate(transitions):
        event = _transition_event(item)
        if event is None:
            return False, f"lifecycle transition {index} lacks a typed event/state name"
        if event not in LIFECYCLE_STATES:
            return False, f"lifecycle transition {index} uses unknown state {event!r}"
        events.append(event)
        if isinstance(item, dict):
            dict_rows += 1
            if "timestamp_utc" in item:
                timestamp_rows.append(item)
            occurrence = item.get("occurrence_id")
            if occurrence is not None:
                if not is_strict_str(occurrence) or not occurrence.strip():
                    return False, f"lifecycle transition {index} has an empty occurrence_id"
                occurrence_ids.append(occurrence)

    if timestamp_rows:
        if len(timestamp_rows) != dict_rows:
            return False, "timestamped lifecycle transition dictionaries are inconsistently instrumented"
        ok, message = check_chronological_order(timestamp_rows, label="lifecycle transition timestamps")
        if not ok:
            return False, message
    if occurrence_ids:
        if len(occurrence_ids) != dict_rows:
            return False, "lifecycle transition occurrence instrumentation is incomplete"
        if len(set(occurrence_ids)) != 1:
            return False, "lifecycle transitions span inconsistent occurrence identities"
        if expected_occurrence_id is not None and occurrence_ids[0] != expected_occurrence_id:
            return False, "lifecycle transition occurrence identity does not match the receipt occurrence"

    starts = [index for index, event in enumerate(events) if event in INITIATION_STATES]
    terminals = [index for index, event in enumerate(events) if event in TERMINAL_STATES]
    if len(starts) != 1:
        return False, "physical lifecycle must contain exactly one initiation event"
    if starts[0] != 0:
        return False, "physical lifecycle cannot begin with an active or terminal state before initiation"
    if len(terminals) != 1:
        return False, "physical lifecycle must contain exactly one terminal event"
    terminal_index = terminals[0]
    if terminal_index != len(events) - 1:
        return False, "transitions after the terminal physical lifecycle state are contradictory"
    active = [index for index, event in enumerate(events) if event in ACTIVE_MANUFACTURING_STATES]
    if not any(starts[0] < index < terminal_index for index in active):
        return False, "physical lifecycle lacks an active manufacturing state between initiation and terminal completion"
    return True, ""


def check_mandatory_event_sequence(
    steps: Any,
    required_ordered_steps: Iterable[str],
    *,
    label: str = "steps",
    allow_extra_steps: bool = True,
) -> tuple[bool, str]:
    """Require every mandatory step to occur in the canonical order."""
    required = list(required_ordered_steps)
    if not isinstance(steps, list) or not all(is_strict_str(step) and step.strip() for step in steps):
        return False, f"{label} must be a list of non-empty step names"
    normalized = [step.strip() for step in steps]
    if not allow_extra_steps:
        extras = [step for step in normalized if step not in required]
        if extras:
            return False, f"{label} contains non-canonical steps: {extras!r}"
    required_set = set(required)
    duplicates = sorted({step for step in normalized if step in required_set and normalized.count(step) > 1})
    if duplicates:
        return False, f"{label} repeats mandatory workflow steps: {duplicates!r}"
    position = -1
    for required_step in required:
        try:
            next_position = normalized.index(required_step, position + 1)
        except ValueError:
            if required_step in normalized:
                return False, f"mandatory step {required_step!r} occurs out of canonical order"
            return False, f"mandatory step {required_step!r} is missing"
        position = next_position
    return True, ""


def _receipt_and_context(receipt_or_context: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    if isinstance(receipt_or_context.get("receipt"), dict):
        return receipt_or_context["receipt"], receipt_or_context
    return receipt_or_context, receipt_or_context


def _artifact_entries(receipt: dict[str, Any]) -> list[dict[str, Any]]:
    entries = receipt.get("artifact_references") if receipt.get("schema_version") == 2 else receipt.get("artifacts")
    return [entry for entry in entries if isinstance(entry, dict)] if isinstance(entries, list) else []


def _select_artifact(obs: dict[str, Any], receipt: dict[str, Any], path_key: str | None, *, prefer_image: bool = False) -> dict[str, Any] | None:
    entries = _artifact_entries(receipt)
    if not entries:
        return None
    hint = obs.get(path_key) if path_key else None
    if hint is None:
        hint = obs.get("persisted_path") or obs.get("artifact_path") or obs.get("frame_path")
    if is_strict_str(hint) and hint:
        hint_name = Path(hint).name
        for entry in entries:
            raw_path = entry.get("path") or entry.get("artifact_path")
            if raw_path == hint or (is_strict_str(raw_path) and Path(raw_path).name == hint_name):
                return entry
    if prefer_image:
        image_entries = [
            entry for entry in entries
            if is_strict_str(entry.get("path") or entry.get("artifact_path"))
            and Path(entry.get("path") or entry.get("artifact_path")).suffix.lower() in {".jpg", ".jpeg", ".png"}
        ]
        if image_entries:
            return image_entries[0]
    return entries[0]


def check_artifact_declared_actual_equality(
    obs: dict[str, Any],
    receipt: dict[str, Any],
    *,
    base_dir: str | Path | None = None,
    verification_level: str | None = None,
    decode_image: bool = False,
    size_key: str = "size_bytes",
    width_key: str = "width",
    height_key: str = "height",
    path_key: str | None = None,
) -> tuple[bool, str]:
    """Compare declared bytes/dimensions with the actual referenced artifact on disk.

    Missing files are left to the mandatory artifact checksum verifier; this rule
    independently compares metadata whenever the referenced file is available.
    """
    receipt_or_context = receipt
    receipt, context = _receipt_and_context(receipt_or_context if isinstance(receipt_or_context, dict) else {})
    artifact = _select_artifact(obs if isinstance(obs, dict) else {}, receipt, path_key, prefer_image=decode_image)
    if artifact is None:
        return False, "receipt has no referenced artifact for declared/actual comparison"
    raw_path = artifact.get("path") or artifact.get("artifact_path")
    if not is_strict_str(raw_path) or not raw_path:
        return False, "referenced artifact lacks a path"
    base = base_dir if base_dir is not None else context.get("base_dir")
    target = Path(raw_path)
    if not target.is_absolute() and base is not None:
        target = Path(base) / target
    if not target.is_file():
        return True, ""

    declared_size = obs.get(size_key)
    if not is_strict_int(declared_size) or declared_size < 0:
        return False, f"{size_key} is not a nonnegative strict integer"
    actual_size = target.stat().st_size
    if declared_size != actual_size:
        return False, f"declared {size_key} ({declared_size}) does not match actual disk size ({actual_size})"

    suffix = target.suffix.lower()
    if decode_image and suffix in {".jpg", ".jpeg", ".png"}:
        try:
            from PIL import Image
            with Image.open(target) as probe:
                probe.verify()
            with Image.open(target) as image:
                actual_width, actual_height = image.size
        except Exception as exc:
            return False, f"referenced image cannot be decoded: {type(exc).__name__}: {exc}"
        declared_width = obs.get(width_key)
        declared_height = obs.get(height_key)
        if declared_width != actual_width or declared_height != actual_height:
            return False, (
                f"declared image dimensions {declared_width}x{declared_height} do not match "
                f"decoded dimensions {actual_width}x{actual_height}"
            )
    return True, ""


def check_parent_child_identity(
    parent_id: Any,
    child_id: Any,
    *,
    child_parent_id: Any = None,
    parent_label: str = "parent_id",
    child_label: str = "child_id",
) -> tuple[bool, str]:
    """Validate non-empty distinct parent/child identities and single-parent attribution."""
    def valid_id(value: Any) -> bool:
        return is_strict_str(value) and bool(value.strip())

    parent_ids = parent_id if isinstance(parent_id, list) else [parent_id]
    child_ids = child_id if isinstance(child_id, list) else [child_id]
    if not parent_ids or not all(valid_id(value) for value in parent_ids):
        return False, f"{parent_label} is missing or empty"
    if len(set(parent_ids)) != len(parent_ids):
        return False, f"{parent_label} contains duplicate parent identities"
    if not child_ids or not all(valid_id(value) for value in child_ids):
        return False, f"{child_label} is missing or empty"
    if len(set(child_ids)) != len(child_ids):
        return False, f"{child_label} does not contain distinct child identities"
    if set(parent_ids) & set(child_ids):
        return False, "parent and child identities must be distinct"

    if child_parent_id is not None:
        attributions = child_parent_id if isinstance(child_parent_id, list) else [child_parent_id]
        if len(attributions) != len(child_ids):
            return False, "child-to-parent attribution cardinality does not match the child population"
        if len(parent_ids) == 1:
            expected_parent = parent_ids[0]
            if any(value != expected_parent for value in attributions):
                return False, "a child is attributed to a different parent identity"
        elif any(value not in set(parent_ids) for value in attributions):
            return False, "a child attribution references no declared parent identity"
    return True, ""


def check_budget_ledger_reconciliation(
    obs: dict[str, Any],
    *,
    tolerance: float = 1e-6,
) -> tuple[bool, str]:
    """Reconstruct a chronological cost ledger against the applicable declared budget."""
    budgets = obs.get("expense_budgets_s")
    explicit_budget = obs.get("max_budget_s")
    budget_id = obs.get("budget_id")
    registered_ids = obs.get("registered_budget_ids")
    if "budget_id" in obs:
        if not is_strict_str(budget_id) or not budget_id.strip():
            return False, "budget_id must be a non-empty registered budget identity"
        if isinstance(registered_ids, list) and budget_id not in registered_ids:
            return False, "budget_id is not present in the registered budget identities"
    if "max_budget_s" in obs:
        if not is_strict_number(explicit_budget) or explicit_budget <= 0:
            return False, "max_budget_s must be a positive finite number when present"
        applicable_budget = float(explicit_budget)
    elif isinstance(budgets, list) and budgets and all(is_strict_number(value) and value > 0 for value in budgets):
        applicable_budget = float(min(budgets))
    else:
        return False, "no positive applicable expense budget is declared"

    if isinstance(budgets, list) and budgets:
        if not all(is_strict_number(value) and value > 0 for value in budgets):
            return False, "expense_budgets_s must contain only positive finite numbers"
        registered = [float(value) for value in budgets]
        if "max_budget_s" in obs and all(abs(applicable_budget - value) > 1e-9 for value in registered):
            return False, "max_budget_s contradicts expense_budgets_s; applicable budget is not a registered budget"
        if obs.get("applicable_budget_s") is not None:
            declared_applicable = obs.get("applicable_budget_s")
            if not is_strict_number(declared_applicable) or abs(float(declared_applicable) - applicable_budget) > 1e-9:
                return False, "applicable_budget_s contradicts the resolved applicable budget"

    ledger = obs.get("cost_ledger")
    if not isinstance(ledger, list) or not ledger:
        return False, "cost ledger is empty or absent"

    timestamp_rows = [row for row in ledger if isinstance(row, dict) and row.get("timestamp_utc") is not None]
    if timestamp_rows:
        ok, message = check_chronological_order(timestamp_rows, label="cost ledger timestamps")
        if not ok:
            return False, message

    spent = 0.0
    new_evaluation_after_overrun = False
    crossing_index: int | None = None
    for index, row in enumerate(ledger):
        if not isinstance(row, dict) or not is_strict_number(row.get("cost_s")) or row.get("cost_s") < 0:
            return False, f"cost ledger row {index} lacks a finite nonnegative cost_s"
        cost = float(row["cost_s"])
        before = spent
        if before > applicable_budget + 1e-9:
            new_evaluation_after_overrun = True
            crossing_index = index
        spent += cost
        declared_cumulative = row.get("cumulative_spent_s")
        if declared_cumulative is not None:
            if not is_strict_number(declared_cumulative):
                return False, f"cost ledger row {index} has a non-finite cumulative spend"
            if abs(float(declared_cumulative) - spent) > tolerance:
                return False, f"cost ledger row {index} cumulative spend does not reconstruct from chronological rows"

    excess = spent - applicable_budget
    if excess <= 1e-9:
        return True, ""
    violations: list[str] = []
    if new_evaluation_after_overrun:
        violations.append(
            f"evaluation {crossing_index} started after cumulative spend already exceeded "
            f"the applicable budget ({applicable_budget})"
        )
    if obs.get("overrun_classified") is not True:
        violations.append("budget overrun is not explicitly classified")
    policy = obs.get("overrun_policy")
    if not is_strict_str(policy) or not policy.strip():
        violations.append("budget overrun lacks an explicit overrun policy")
    declared_overrun = obs.get("overrun_s")
    if not is_strict_number(declared_overrun) or abs(float(declared_overrun) - excess) > tolerance:
        violations.append("declared overrun_s does not reconstruct as total_spent minus applicable budget")
    if violations:
        return False, "; ".join(violations)
    return True, ""


def check_campaign_population_consistency(
    declared_total: Any,
    observed_count: Any = None,
    *,
    status_counts: dict[str, Any] | None = None,
    unaccounted_count: Any = 0,
    label: str = "campaign population",
) -> tuple[bool, str]:
    """Reconcile a declared campaign denominator with observed and status populations."""
    if not is_strict_int(declared_total) or declared_total < 0:
        return False, f"{label} declared total must be a nonnegative strict integer"
    if observed_count is not None:
        if not is_strict_int(observed_count) or observed_count != declared_total:
            return False, f"{label} observed count does not equal the declared denominator"
    if not is_strict_int(unaccounted_count) or unaccounted_count < 0:
        return False, "unaccounted population count must be a nonnegative strict integer"
    if unaccounted_count:
        return False, f"{label} contains {unaccounted_count} unaccounted executions"
    if status_counts is not None:
        if not isinstance(status_counts, dict) or not status_counts:
            return False, "campaign status counts are missing or empty"
        if any(not is_strict_str(key) or not key or not is_strict_int(value) or value < 0 for key, value in status_counts.items()):
            return False, "campaign status counts contain invalid keys or negative/non-integer values"
        if sum(status_counts.values()) != declared_total:
            return False, "campaign status counts do not reconstruct the declared denominator"
    return True, ""


def check_aggregate_reconstruction(
    declared_mean: Any,
    raw_values: Any,
    *,
    tol: float = 1e-6,
    label: str = "aggregate mean",
) -> tuple[bool, str]:
    """Recompute a declared arithmetic mean from independently retained raw values."""
    if not is_strict_number(declared_mean):
        return False, f"{label} is not a finite number"
    if not isinstance(raw_values, (list, tuple)) or not raw_values:
        return False, "raw values for aggregate reconstruction are missing or empty"
    if any(not is_strict_number(value) for value in raw_values):
        return False, "raw values contain a non-finite or non-numeric measurement"
    reconstructed = sum(float(value) for value in raw_values) / len(raw_values)
    if not math.isfinite(reconstructed) or abs(reconstructed - float(declared_mean)) > tol:
        return False, f"declared mean {declared_mean} does not reconstruct as {reconstructed}"
    return True, ""
