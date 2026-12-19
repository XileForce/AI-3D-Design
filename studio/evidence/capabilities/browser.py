"""Contract for browser workflow evidence through the production web application."""

from __future__ import annotations

from studio.evidence.capabilities.common import contract, cr, fr, pcoll, peq, pfalse, pposint, pstr, ptrue
from studio.evidence.invariants import check_mandatory_event_sequence


CANONICAL_BROWSER_WORKFLOW_STEPS = (
    "open",
    "ui_interact",
    "submit",
    "endpoint_executed",
    "persisted",
    "retry_verified",
    "history_retrieved",
    "observer_controls_verified",
)


def _mandatory_browser_sequence(obs, receipt):
    return check_mandatory_event_sequence(
        obs.get("steps_completed"),
        CANONICAL_BROWSER_WORKFLOW_STEPS,
        label="steps_completed",
        allow_extra_steps=True,
    )


def _no_page_errors(obs, receipt):
    return obs.get("page_errors") == [], "browser page_errors must be an empty list"


def _production_browser_path(obs, receipt):
    if obs.get("custom_simple_http_handler_used") is True:
        return False, "custom SimpleHTTPRequestHandler test fixture was used"
    if obs.get("raw_fetch_evaluate_used") is True:
        return False, "raw page.evaluate(fetch(...)) shortcut bypassed production JavaScript workflow"
    implementation_values = [
        obs.get("http_handler_class"), obs.get("server_implementation"), obs.get("request_handler"),
    ]
    implementation = " ".join(str(v).lower() for v in implementation_values if v is not None)
    if "simplehttprequesthandler" in implementation or "basehttprequesthandler" in implementation:
        return False, "custom HTTP fixture implementation is disclosed"
    interaction_values = [obs.get("browser_interaction_method"), obs.get("fetch_invocation"), obs.get("workflow_driver")]
    interaction = " ".join(str(v).lower() for v in interaction_values if v is not None)
    compact = interaction.replace(" ", "")
    if "page.evaluate" in compact and "fetch" in compact:
        return False, "raw page.evaluate(fetch(...)) interaction is disclosed"
    return True, ""


GATE_J = contract(
    "J", "browser_workflow", "Production browser workflow",
    kinds=("INTEGRATION_TEST",),
    fields=(
        fr("engine", pstr()),
        fr("steps_completed", pcoll()),
        fr("retry_idempotent_single_id", ptrue()),
        fr("persisted_history_count", pposint()),
        fr("production_server_used", ptrue()),
        fr("production_js_ui_exercised", ptrue()),
        fr("observer_controls_verified", ptrue()),
        fr("custom_simple_http_handler_used", pfalse(), required=False),
        fr("raw_fetch_evaluate_used", pfalse(), required=False),
    ),
    cross=(
        cr("steps_completed_typed_list", lambda obs, receipt: (
            isinstance(obs.get("steps_completed"), list) and bool(obs.get("steps_completed"))
            and all(isinstance(step, str) and step.strip() for step in obs.get("steps_completed")),
            "steps_completed must be a non-empty list of step names",
        )),
        cr("mandatory_browser_event_sequence", _mandatory_browser_sequence),
        cr("no_page_errors", _no_page_errors),
        cr("production_browser_path", _production_browser_path),
    ),
)

BROWSER_CONTRACTS = (GATE_J,)
