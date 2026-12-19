"""Contracts for observer lifecycle, queue durability, and gaming deferral."""

from __future__ import annotations

from studio.evidence.capabilities.common import contract, cr, fr, ordered_timestamps, peq, pposint, prange, pstr, ptrue
from studio.evidence.predicates import is_strict_int, is_strict_str


def _worker_identity(obs, receipt):
    pid = obs.get("worker_pid")
    wid = obs.get("worker_id")
    has_pid = is_strict_int(pid) and pid > 0
    has_wid = is_strict_str(wid) and bool(wid.strip())
    if not (has_pid or has_wid):
        return False, "worker_pid positive integer or worker_id non-empty string is required"
    heartbeat_wid = obs.get("heartbeat_worker_id")
    if has_wid and heartbeat_wid != wid:
        return False, "heartbeat_worker_id does not match worker_id"
    return True, ""


def _lifecycle_order(obs, receipt):
    return ordered_timestamps(obs, ["worker_started_at_utc", "heartbeat_at_utc", "worker_stopped_at_utc"], strict_first=True)


def _queue_accounting(obs, receipt):
    keys = ["jobs_inserted", "jobs_persisted", "jobs_reconstructed_after_restart", "jobs_completed"]
    if any(not is_strict_int(obs.get(k)) or obs.get(k) <= 0 for k in keys):
        return False, "queue population counters are missing or not positive strict integers"
    inserted = obs["jobs_inserted"]
    if any(obs[k] != inserted for k in keys[1:]):
        return False, "persisted, reconstructed, and completed job counts do not exactly reconstruct inserted jobs"
    return True, ""


def _gaming_order(obs, receipt):
    ok, message = ordered_timestamps(obs, [
        "gaming_enabled_at_utc", "inspection_received_at_utc", "deferred_at_utc", "gaming_cleared_at_utc", "completed_at_utc"
    ], strict_first=True)
    if not ok:
        return ok, message
    from studio.evidence.predicates import parse_utc_timestamp

    deferred = parse_utc_timestamp(obs.get("deferred_at_utc"))
    cleared = parse_utc_timestamp(obs.get("gaming_cleared_at_utc"))
    if deferred is None or cleared is None or deferred >= cleared:
        return False, "deferred_at_utc must be strictly before gaming_cleared_at_utc"
    return True, ""


GATE_D = contract(
    "D", "observer_lifecycle", "Read-only observer lifecycle",
    kinds=("LIVE_TELEMETRY", "INTEGRATION_TEST"),
    fields=(
        fr("worker_started", ptrue()),
        fr("heartbeat_verified", ptrue()),
        fr("worker_stopped", ptrue()),
        fr("worker_healthy", ptrue()),
        fr("read_only", ptrue()),
        fr("printer_commands_issued", peq(0)),
        fr("worker_pid", pposint(), required=False),
        fr("worker_id", pstr(), required=False),
        fr("heartbeat_age_s", prange(0.0, 60.0)),
    ),
    cross=(cr("worker_identity_match", _worker_identity), cr("lifecycle_chronology", _lifecycle_order)),
)

GATE_F = contract(
    "F", "inspection_queue_durability", "Inspection queue durability across restart",
    kinds=("INTEGRATION_TEST",),
    fields=(
        fr("survived_restart", ptrue()),
        fr("completed_exactly_once", ptrue()),
        fr("jobs_inserted", pposint()),
        fr("duplicate_results", peq(0)),
    ),
    cross=(cr("exactly_once_queue_accounting", _queue_accounting),),
)

GATE_G = contract(
    "G", "gaming_deferral", "Observer deferral while gaming",
    kinds=("INTEGRATION_TEST",),
    fields=(
        fr("deferred_while_gaming", ptrue()),
        fr("resumed_after_clear", ptrue()),
        fr("dropped_frames", peq(0)),
        fr("logical_results_count", peq(1)),
    ),
    cross=(cr("gaming_deferral_chronology", _gaming_order),),
)

OBSERVER_CONTRACTS = (GATE_D, GATE_F, GATE_G)
