"""Contracts for evidence-system integrity, negative acceptance, and safety gates."""

from __future__ import annotations

from studio.evidence.capabilities.common import (
    contract, cr, fr, pbool, pcoll, penum, peq, pfalse, pnonnegint, pposint, pstr, ptrue,
)
from studio.evidence.predicates import is_strict_bool, is_strict_int


def _timestamp_order(obs, receipt_or_context):
    from studio.evidence.predicates import parse_utc_timestamp

    receipt = receipt_or_context.get("receipt") if isinstance(receipt_or_context.get("receipt"), dict) else receipt_or_context
    start = parse_utc_timestamp(receipt.get("started_at_utc"))
    finish = parse_utc_timestamp(receipt.get("finished_at_utc"))
    return start is not None and finish is not None and start <= finish, "receipt timestamps are missing or out of order"


def _registered_sources(obs, receipt):
    sources = obs.get("registered_execution_sources", obs.get("execution_sources"))
    if isinstance(sources, (list, tuple)):
        valid = bool(sources) and all(isinstance(item, str) and item.strip() for item in sources)
    elif isinstance(sources, dict):
        valid = bool(sources) and all(
            isinstance(key, str) and key.strip() and isinstance(value, str) and value.strip()
            for key, value in sources.items()
        )
    else:
        valid = False
    return valid, "registered execution sources are missing, empty, or not typed non-empty strings"


def _mutation_arithmetic(obs, receipt):
    names = ["mutations_registered", "mutations_attempted", "mutations_executed", "mutations_detected", "mutations_undetected", "unexpected_exceptions"]
    if any(not is_strict_int(obs.get(k)) or obs.get(k) < 0 for k in names):
        return False, "mutation counters are not nonnegative strict integers"
    reg, att, exe, det, und, exc = [obs[k] for k in names]
    if exe == 0:
        return False, "zero mutations were executed"
    if det == 0:
        return False, "zero mutations were detected"
    if not det <= exe <= att <= reg:
        return False, "mutation counts violate detected <= executed <= attempted <= registered"
    if det + und != exe:
        return False, "detected + undetected does not reconstruct executed mutation count"
    return True, ""


GATE_A = contract(
    "A", "evidence_integrity", "Evidence integrity architecture",
    kinds=("INTEGRATION_TEST", "UNIT_TEST"),
    fields=(
        fr("typed_validation_active", ptrue()),
        fr("presence_only_removed", ptrue()),
        fr("unconditional_pass_paths", peq(0)),
        fr("hardcoded_booleans_removed", ptrue()),
    ),
    cross=(cr("registered_execution_sources", _registered_sources),),
    scope="Typed validation evidence is required; a lone hardcoded_booleans_removed boolean is not acceptance evidence.",
)

GATE_B = contract(
    "B", "evidence_provenance", "Evidence provenance and lineage",
    kinds=("INTEGRATION_TEST", "UNIT_TEST"),
    fields=(
        fr("receipt.schema_version", penum(1, 2)),
        fr("source_fingerprint", pstr()),
        fr("input_fingerprint", pstr()),
        fr("configuration_fingerprint", pstr()),
        fr("lineage_verified", ptrue()),
        fr("conflicting_duplicates", peq(0)),
    ),
    cross=(
        cr("timestamp_order", _timestamp_order),
    ),
)

GATE_C = contract(
    "C", "negative_acceptance", "Negative acceptance and mutation detection",
    kinds=("INTEGRATION_TEST", "UNIT_TEST"),
    fields=(
        fr("mutations_registered", pposint()),
        fr("mutations_attempted", pposint()),
        fr("mutations_executed", pposint()),
        fr("mutations_detected", pposint()),
        fr("mutations_undetected", peq(0)),
        fr("unexpected_exceptions", peq(0)),
    ),
    cross=(cr("mutation_count_reconstruction", _mutation_arithmetic),),
)

GATE_Y = contract(
    "Y", "production_safety_defaults", "Production safety defaults",
    kinds=("INTEGRATION_TEST", "UNIT_TEST"),
    fields=(
        fr("production_engine", peq("track6c")),
        fr("history_influence_enabled", pfalse()),
        fr("readonly_printer", ptrue()),
        fr("experimental_opt_in_verified", ptrue()),
        fr("printer_control_unavailable_via_observer", ptrue()),
    ),
)

SAFETY_CONTRACTS = (GATE_A, GATE_B, GATE_C, GATE_Y)
