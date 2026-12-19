"""Contracts for manufacturing optimizer evidence."""

from __future__ import annotations

from studio.evidence.capabilities.common import contract, cr, fr, pcoll, peq, penum, pfalse, positive_int_list, positive_number_list, pposint, prange, pstr, ptrue
from studio.evidence.invariants import check_budget_ledger_reconciliation, check_cardinality_bound
from studio.evidence.predicates import is_strict_int, is_strict_number, is_strict_str


def _positive_ints_field(name: str):
    return lambda obs, receipt: (positive_int_list(obs.get(name)), f"{name} must be a non-empty list of positive strict integers")


def _positive_numbers_field(name: str):
    return lambda obs, receipt: (positive_number_list(obs.get(name)), f"{name} must be a non-empty list of positive finite numbers")


def _generator_evidence(obs, receipt):
    invoked = obs.get("real_generators_invoked")
    if isinstance(invoked, (list, tuple, set, frozenset)) and invoked:
        items = list(invoked.keys()) if isinstance(invoked, dict) else list(invoked)
        if all(is_strict_str(x) and x.strip() for x in items):
            return True, ""
    elif isinstance(invoked, dict) and invoked:
        if all(is_strict_str(x) and x.strip() for x in invoked.keys()):
            return True, ""
    ids = obs.get("generator_ids")
    fps = obs.get("generator_source_fingerprints")
    if invoked is True and isinstance(ids, list) and ids and isinstance(fps, dict) and fps:
        ids_valid = all(is_strict_str(x) and x.strip() for x in ids)
        fingerprints_valid = all(is_strict_str(k) and k.strip() and is_strict_str(v) and v.strip() for k, v in fps.items())
        covers_ids = set(ids).issubset(set(fps.keys()))
        if ids_valid and fingerprints_valid and covers_ids:
            return True, ""
    return False, "real generator invocation lacks generator identities and covering source fingerprints"


def _selected_in_sequence(obs, receipt):
    seq = obs.get("evaluation_sequence")
    selected = obs.get("selected_candidate_id")
    return isinstance(seq, list) and bool(seq) and selected in seq, "selected candidate is absent from the reconstructed evaluation sequence"


def _matched_budgets(obs, receipt):
    budgets = obs.get("budgets")
    counts = obs.get("reference_evaluation_counts")
    if not positive_int_list(budgets):
        return False, "budgets must be positive strict integers"
    if isinstance(counts, list) and len(counts) != len(budgets):
        return False, "reference evaluation count population does not match budgets"
    return True, ""


def _ledger_no_future_cost(obs, receipt):
    if obs.get("future_cost_leakage_detected") is True:
        return False, "future cost leakage was detected"
    ledger = obs.get("cost_ledger")
    if ledger is None:
        return obs.get("chronological_ledger_present") is True, "chronological cost ledger is absent"
    if not isinstance(ledger, list) or not ledger:
        return False, "cost ledger is empty or not a list"
    spent = 0.0
    for row in ledger:
        if not isinstance(row, dict) or not is_strict_number(row.get("cost_s")) or row.get("cost_s") < 0:
            return False, "cost ledger row lacks a finite nonnegative cost_s"
        spent += float(row["cost_s"])
        if is_strict_number(row.get("cumulative_spent_s")) and float(row["cumulative_spent_s"]) + 1e-9 < spent:
            return False, "ledger cumulative spend is inconsistent with chronological rows"
    return True, ""


def _strict_minimum(name: str, minimum: int):
    return lambda obs, receipt: (is_strict_int(obs.get(name)) and obs.get(name) >= minimum, f"{name} must be a strict integer >= {minimum}")


def _confirmation_population(obs, receipt):
    for name, minimum in (("instances", 6000), ("families", 30), ("bootstrap_draws", 2000)):
        if not is_strict_int(obs.get(name)) or obs.get(name) < minimum:
            return False, f"{name} is not a strict integer >= {minimum}"
    return True, ""


def _confirmation_cardinality_integrity(obs, receipt):
    instances = obs.get("instances")
    for field in ("unique_manufacturing_inputs", "unique_geometry_feature_sets", "unique_problem_fingerprints"):
        if field in obs:
            ok, message = check_cardinality_bound(obs.get(field), instances, subset_label=field, total_label="instances")
            if not ok:
                return False, message
    records = obs.get("per_instance_records")
    if records is not None:
        if not isinstance(records, list) or not records:
            return False, "per_instance_records must be a non-empty list when present"
        ok, message = check_cardinality_bound(len(records), instances, subset_label="per_instance_records", total_label="instances")
        if not ok:
            return False, message
        identities = []
        for index, row in enumerate(records):
            if not isinstance(row, dict):
                return False, f"per_instance_records[{index}] is not a typed row"
            identity = row.get("manufacturing_input_id", row.get("manufacturing_input", row.get("input_fingerprint")))
            if not is_strict_str(identity) or not identity.strip():
                return False, f"per_instance_records[{index}] lacks a manufacturing input identity"
            identities.append(identity)
        declared = obs.get("unique_manufacturing_inputs")
        if not is_strict_int(declared):
            return False, "per_instance_records cannot be reconciled because unique_manufacturing_inputs is missing or invalid"
        if len(set(identities)) != declared:
            return False, "per_instance_records do not reconstruct unique_manufacturing_inputs"
    return True, ""


def _expense_budget_reconciliation(obs, receipt):
    return check_budget_ledger_reconciliation(obs)


def _confirmation_diversity(obs, receipt):
    pools = obs.get("unique_candidate_pools")
    inputs = obs.get("unique_manufacturing_inputs")
    disclosed = obs.get("diversity_disclosed") is True
    independent_claim = obs.get("independent_configuration_claim")
    if is_strict_int(pools) and pools >= 30 and is_strict_int(inputs) and inputs >= 6000:
        return True, ""
    if disclosed and independent_claim is not True:
        return True, ""
    return False, "confirmation diversity collapses fixed candidate pools or weight draws into falsely independent manufacturing configurations"


def _protocol_preexecution(obs, receipt):
    if obs.get("protocol_frozen_before_execution") is not True:
        return False, "protocol was not frozen before execution"
    if obs.get("post_hoc_protocol_freeze") is True:
        return False, "post-hoc protocol freeze detected"
    return True, ""


GATE_K = contract(
    "K", "optimizer_generators", "Optimizer real generator invocation",
    kinds=("SYNTHETIC",),
    fields=(
        fr("unique_configurations_verified", ptrue()),
        fr("eligibility_checked", ptrue()),
        fr("candidate_pool_ids", pcoll()),
        fr("oracle_prefix_truncation_used", pfalse()),
        fr("generator_ids", pcoll(), required=False),
    ),
    cross=(cr("typed_generator_invocation", _generator_evidence), cr("capacities_positive", _positive_ints_field("capacities"))),
)

GATE_L = contract(
    "L", "optimizer_hybrid_reference", "Hybrid reference algorithm actually invoked",
    kinds=("SYNTHETIC", "REAL_SLICER"),
    fields=(
        fr("hybrid_actual_invoked", ptrue()),
        fr("registered_algorithm_id", peq("hybrid_current")),
        fr("algorithm_source_fingerprint", pstr()),
        fr("execution_trace_verified", ptrue()),
        fr("evaluation_sequence", pcoll()),
        fr("selected_candidate_id", pstr()),
        fr("first_k_prefix_shortcut_used", pfalse()),
    ),
    cross=(cr("selection_reconstructed_from_sequence", _selected_in_sequence),),
    scope="A bare self-reported hybrid_actual_invoked boolean is insufficient.",
)

GATE_M = contract(
    "M", "optimizer_matched_trials", "Optimizer matched evaluation budgets",
    kinds=("SYNTHETIC",),
    fields=(
        fr("reference_hybrid_executed", ptrue()),
        fr("reference_eval_counts_observed", ptrue()),
        fr("candidate_pool_compatible", ptrue()),
        fr("incompatible_rows_retained", ptrue()),
        fr("fixed_six_trial_proxy_used", pfalse()),
    ),
    cross=(cr("matched_budget_population", _matched_budgets),),
)

GATE_N = contract(
    "N", "optimizer_matched_expense", "Optimizer matched expense accounting",
    kinds=("SYNTHETIC",),
    fields=(
        fr("chronological_ledger_present", ptrue()),
        fr("future_cost_leakage_detected", pfalse()),
        fr("overrun_policy_verified", ptrue()),
        fr("uses_observable_pred_cost", ptrue()),
    ),
    cross=(cr("expense_budgets_positive", _positive_numbers_field("expense_budgets_s")), cr("ledger_has_no_future_cost", _ledger_no_future_cost), cr("budget_ledger_reconciliation", _expense_budget_reconciliation)),
)

GATE_O = contract(
    "O", "optimizer_quantity", "Optimizer quantity semantics",
    kinds=("SYNTHETIC",),
    fields=(
        fr("quantity_entered_before_selection", ptrue()),
        fr("quantity_scope_class", penum("synthetic_objective", "scheduling", "manufacturing_planning", "multi_plate_qualification")),
        fr("preparation_amortization_verified", ptrue()),
    ),
    cross=(cr("quantities_positive", _positive_ints_field("quantities")),),
)

GATE_P = contract(
    "P", "optimizer_confirmation_6000", "Optimizer 6000-instance confirmation",
    kinds=("SYNTHETIC",),
    fields=(
        fr("instances", pposint()),
        fr("families", pposint()),
        fr("bootstrap_draws", pposint()),
        fr("protocol_frozen_before_execution", ptrue()),
        fr("seed_isolation_verified", ptrue()),
        fr("statistical_reconstruction_verified", ptrue()),
    ),
    cross=(
        cr("confirmation_population_minimums", _confirmation_population),
        cr("confirmation_cardinality_integrity", _confirmation_cardinality_integrity),
        cr("confirmation_diversity", _confirmation_diversity),
        cr("protocol_frozen_preexecution", _protocol_preexecution),
    ),
)

OPTIMIZER_CONTRACTS = (GATE_K, GATE_L, GATE_M, GATE_N, GATE_O, GATE_P)
