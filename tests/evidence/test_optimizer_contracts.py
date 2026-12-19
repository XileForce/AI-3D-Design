import copy

from studio.evidence.capabilities import GATE_K, GATE_L, GATE_M, GATE_N, GATE_O, GATE_P
from studio.evidence.validators import evaluate_contract
from tests.evidence.helpers import receipt_for


def evaluate(contract, observations):
    return evaluate_contract(contract, [receipt_for(contract, observations)])


def test_gate_k_real_generator_invocations_pass(tmp_path):
    obs = {
        "real_generators_invoked": ["uniform", "latin_hypercube"],
        "capacities": [1, 2, 4],
        "unique_configurations_verified": True,
        "eligibility_checked": True,
        "candidate_pool_ids": ["pool-1"],
        "oracle_prefix_truncation_used": False,
    }
    assert evaluate(GATE_K, obs).status == "PASS"

    alternate = copy.deepcopy(obs)
    alternate["real_generators_invoked"] = True
    alternate["generator_ids"] = ["uniform"]
    alternate["generator_source_fingerprints"] = {"uniform": "abc123"}
    assert evaluate(GATE_K, alternate).status == "PASS"

    bare = copy.deepcopy(obs)
    bare["real_generators_invoked"] = True
    bare.pop("generator_ids", None)
    assert evaluate(GATE_K, bare).status == "INVALID_EVIDENCE"


def test_gate_l_bare_hybrid_boolean_fails_full_trace_passes():
    bare = {"hybrid_actual_invoked": True}
    result = evaluate(GATE_L, bare)
    assert result.status == "INVALID_EVIDENCE"

    valid = {
        "hybrid_actual_invoked": True,
        "registered_algorithm_id": "hybrid_current",
        "algorithm_source_fingerprint": "source-sha",
        "execution_trace_verified": True,
        "evaluation_sequence": ["c1", "c2"],
        "selected_candidate_id": "c2",
        "first_k_prefix_shortcut_used": False,
    }
    assert evaluate(GATE_L, valid).status == "PASS"

    invalid = copy.deepcopy(valid)
    invalid["selected_candidate_id"] = "not-evaluated"
    assert evaluate(GATE_L, invalid).status == "INVALID_EVIDENCE"


def test_gate_m_matched_trials_reject_fixed_six_proxy():
    valid = {
        "budgets": [4, 8],
        "reference_evaluation_counts": [4, 8],
        "reference_hybrid_executed": True,
        "reference_eval_counts_observed": True,
        "candidate_pool_compatible": True,
        "incompatible_rows_retained": True,
        "fixed_six_trial_proxy_used": False,
    }
    assert evaluate(GATE_M, valid).status == "PASS"
    valid["fixed_six_trial_proxy_used"] = True
    assert evaluate(GATE_M, valid).status == "INVALID_EVIDENCE"


def test_gate_n_future_cost_leakage_fails_chronological_ledger_passes():
    valid = {
        "expense_budgets_s": [10.0, 20.0],
        "chronological_ledger_present": True,
        "future_cost_leakage_detected": False,
        "overrun_policy_verified": True,
        "uses_observable_pred_cost": True,
        "cost_ledger": [
            {"cost_s": 2.0, "cumulative_spent_s": 2.0},
            {"cost_s": 3.0, "cumulative_spent_s": 5.0},
        ],
    }
    assert evaluate(GATE_N, valid).status == "PASS"
    leaking = copy.deepcopy(valid)
    leaking["future_cost_leakage_detected"] = True
    assert evaluate(GATE_N, leaking).status == "INVALID_EVIDENCE"


def test_gate_o_quantity_scope():
    valid = {
        "quantities": [1, 5],
        "quantity_entered_before_selection": True,
        "quantity_scope_class": "manufacturing_planning",
        "preparation_amortization_verified": True,
    }
    assert evaluate(GATE_O, valid).status == "PASS"
    valid["quantity_scope_class"] = "unknown"
    assert evaluate(GATE_O, valid).status == "INVALID_EVIDENCE"


def _confirmation_valid():
    return {
        "instances": 6000,
        "families": 30,
        "bootstrap_draws": 2000,
        "protocol_frozen_before_execution": True,
        "unique_candidate_pools": 30,
        "unique_manufacturing_inputs": 6000,
        "seed_isolation_verified": True,
        "statistical_reconstruction_verified": True,
    }


def test_gate_p_valid_confirmation_passes():
    assert evaluate(GATE_P, _confirmation_valid()).status == "PASS"


def test_gate_p_diversity_collapse_fails():
    obs = _confirmation_valid()
    obs["unique_manufacturing_inputs"] = 30
    result = evaluate(GATE_P, obs)
    assert result.status == "INVALID_EVIDENCE"
    assert any(f.field == "confirmation_diversity" for f in result.findings)


def test_gate_p_posthoc_protocol_freeze_fails():
    obs = _confirmation_valid()
    obs["post_hoc_protocol_freeze"] = True
    result = evaluate(GATE_P, obs)
    assert result.status == "INVALID_EVIDENCE"
    assert any(f.field == "protocol_frozen_preexecution" for f in result.findings)

    obs = _confirmation_valid()
    obs["protocol_frozen_before_execution"] = False
    assert evaluate(GATE_P, obs).status == "INVALID_EVIDENCE"
