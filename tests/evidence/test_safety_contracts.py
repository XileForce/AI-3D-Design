import copy

from studio.evidence.capabilities import GATE_A, GATE_B, GATE_C, GATE_I, GATE_J, GATE_X, GATE_Y
from studio.evidence.validators import evaluate_contract
from tests.evidence.helpers import receipt_for


def evaluate(contract, observations, **kwargs):
    return evaluate_contract(contract, [receipt_for(contract, observations, **kwargs)])


def _a_valid():
    return {
        "typed_validation_active": True,
        "presence_only_removed": True,
        "unconditional_pass_paths": 0,
        "hardcoded_booleans_removed": True,
        "registered_execution_sources": ["studio/evidence"],
    }


def test_gate_a_typed_validation_passes_but_hardcoded_boolean_alone_fails():
    assert evaluate(GATE_A, _a_valid()).status == "PASS"
    result = evaluate(GATE_A, {"hardcoded_booleans_removed": True})
    assert result.status == "INVALID_EVIDENCE"
    assert any(f.field == "typed_validation_active" for f in result.findings)


def _b_valid():
    return {
        "source_fingerprint": "source",
        "input_fingerprint": "input",
        "configuration_fingerprint": "config",
        "lineage_verified": True,
        "conflicting_duplicates": 0,
    }


def test_gate_b_schema_version_and_provenance():
    assert evaluate(GATE_B, _b_valid()).status == "PASS"
    obs = _b_valid()
    obs["conflicting_duplicates"] = 1
    assert evaluate(GATE_B, obs).status == "INVALID_EVIDENCE"


def _c_valid():
    return {
        "mutations_registered": 4,
        "mutations_attempted": 4,
        "mutations_executed": 4,
        "mutations_detected": 4,
        "mutations_undetected": 0,
        "unexpected_exceptions": 0,
    }


def test_gate_c_reconstructed_mutation_counts_pass_and_zero_detection_fails():
    assert evaluate(GATE_C, _c_valid()).status == "PASS"

    zero = _c_valid()
    zero.update({"mutations_executed": 0, "mutations_detected": 0})
    assert evaluate(GATE_C, zero).status == "INVALID_EVIDENCE"

    arithmetic = _c_valid()
    arithmetic["mutations_detected"] = 3
    assert evaluate(GATE_C, arithmetic).status == "INVALID_EVIDENCE"

    bool_count = _c_valid()
    bool_count["mutations_registered"] = True
    assert evaluate(GATE_C, bool_count).status == "INVALID_EVIDENCE"


def test_gate_y_production_safety_defaults():
    valid = {
        "production_engine": "track6c",
        "history_influence_enabled": False,
        "readonly_printer": True,
        "experimental_opt_in_verified": True,
        "printer_control_unavailable_via_observer": True,
    }
    assert evaluate(GATE_Y, valid).status == "PASS"
    valid["history_influence_enabled"] = True
    assert evaluate(GATE_Y, valid).status == "INVALID_EVIDENCE"


def _i_valid():
    return {
        "concurrent_requests": 4,
        "all_succeeded": True,
        "http_statuses": [200, 200, 200, 200],
        "unique_physical_print_ids": 1,
        "single_logical_record": True,
        "distinct_occurrences_distinct_ids": True,
        "production_http_router_used": True,
        "database_transaction_verified": True,
        "custom_test_http_handler_used": False,
        "direct_python_service_call": False,
    }


def test_gate_i_production_http_route_and_exactly_four_200s():
    assert evaluate(GATE_I, _i_valid()).status == "PASS"

    custom = _i_valid()
    custom["custom_test_http_handler_used"] = True
    result = evaluate(GATE_I, custom)
    assert result.status == "INVALID_EVIDENCE"
    assert any(f.field in {"custom_test_http_handler_used", "production_http_path_only"} for f in result.findings)

    bad_status = _i_valid()
    bad_status["http_statuses"] = [200, 200, 200, "200"]
    assert evaluate(GATE_I, bad_status).status == "INVALID_EVIDENCE"


def _j_valid():
    return {
        "engine": "chromium",
        "steps_completed": ["open", "ui_interact", "submit", "endpoint_executed", "persisted", "retry_verified", "history_retrieved", "observer_controls_verified"],
        "page_errors": [],
        "retry_idempotent_single_id": True,
        "persisted_history_count": 1,
        "production_server_used": True,
        "production_js_ui_exercised": True,
        "observer_controls_verified": True,
        "custom_simple_http_handler_used": False,
        "raw_fetch_evaluate_used": False,
    }


def test_gate_j_production_browser_workflow_and_fixture_rejection():
    assert evaluate(GATE_J, _j_valid()).status == "PASS"

    fixture = _j_valid()
    fixture["custom_simple_http_handler_used"] = True
    fixture["raw_fetch_evaluate_used"] = True
    assert evaluate(GATE_J, fixture).status == "INVALID_EVIDENCE"

    errors = _j_valid()
    errors["page_errors"] = ["TypeError"]
    assert evaluate(GATE_J, errors).status == "INVALID_EVIDENCE"


def test_gate_x_physical_experience_isolation():
    valid = {
        "synthetic_isolated_from_physical": True,
        "history_influence_enabled": False,
        "replay_cannot_create_physical_success": True,
        "model_assessment_not_human_label": True,
        "no_future_attempt_leakage": True,
    }
    assert evaluate(GATE_X, valid).status == "PASS"
    valid["replay_cannot_create_physical_success"] = False
    assert evaluate(GATE_X, valid).status == "INVALID_EVIDENCE"
