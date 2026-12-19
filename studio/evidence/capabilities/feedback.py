"""Contracts for physical-feedback HTTP integration and experience isolation."""

from __future__ import annotations

from studio.evidence.capabilities.common import contract, cr, fr, peq, pfalse, ptrue
from studio.evidence.predicates import is_strict_int


def _http_statuses(obs, receipt):
    statuses = obs.get("http_statuses")
    return isinstance(statuses, list) and len(statuses) == 4 and all(is_strict_int(s) and s == 200 for s in statuses), "http_statuses must contain exactly four strict integer 200 responses"


def _no_test_shortcut(obs, receipt):
    if obs.get("custom_test_http_handler_used") is True:
        return False, "custom test-only HTTP handler was used"
    if obs.get("direct_python_service_call") is True:
        return False, "direct Python service call bypassed the production HTTP route"
    implementation_values = [
        obs.get("http_handler_class"), obs.get("server_implementation"), obs.get("request_handler"),
        obs.get("router_implementation"), obs.get("invocation_method"),
    ]
    implementation = " ".join(str(v).lower() for v in implementation_values if v is not None)
    if "simplehttprequesthandler" in implementation or "basehttprequesthandler" in implementation or "test-only" in implementation:
        return False, "custom test-only HTTP handler implementation is disclosed"
    if "direct_python" in implementation or "in_process_service" in implementation:
        return False, "direct Python service invocation bypassed the production HTTP route"
    return True, ""


GATE_I = contract(
    "I", "http_physical_feedback", "Concurrent physical-feedback HTTP writes",
    kinds=("INTEGRATION_TEST",),
    fields=(
        fr("concurrent_requests", peq(4)),
        fr("all_succeeded", ptrue()),
        fr("unique_physical_print_ids", peq(1)),
        fr("single_logical_record", ptrue()),
        fr("distinct_occurrences_distinct_ids", ptrue()),
        fr("production_http_router_used", ptrue()),
        fr("database_transaction_verified", ptrue()),
        fr("custom_test_http_handler_used", pfalse(), required=False),
        fr("direct_python_service_call", pfalse(), required=False),
    ),
    cross=(cr("four_http_200_statuses", _http_statuses), cr("production_http_path_only", _no_test_shortcut)),
)

GATE_X = contract(
    "X", "physical_experience_isolation", "Physical experience isolation",
    kinds=("INTEGRATION_TEST", "UNIT_TEST"),
    fields=(
        fr("synthetic_isolated_from_physical", ptrue()),
        fr("history_influence_enabled", pfalse()),
        fr("replay_cannot_create_physical_success", ptrue()),
        fr("model_assessment_not_human_label", ptrue()),
        fr("no_future_attempt_leakage", ptrue()),
    ),
)

FEEDBACK_CONTRACTS = (GATE_I, GATE_X)
