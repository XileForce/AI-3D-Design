"""Typed native decision records. Fastest observed is diagnostic only."""
from __future__ import annotations

from typing import Any


def native_decision(
    *,
    requested_engine: str,
    executed_engine: str,
    native_selected_id: Any,
    native_fingerprint: str | None,
    eligible: list[Any],
    vetoes: list[Any],
    abstained: bool,
    stopping_reason: str | None,
    fallback_used: bool,
    fastest_observed: dict[str, Any] | None,
) -> dict[str, Any]:
    selected = None if abstained or native_selected_id is None else {
        "candidate_id": native_selected_id,
        "fingerprint": native_fingerprint,
    }
    return {
        "requested_engine": requested_engine,
        "executed_engine": executed_engine,
        "native_selected": selected,
        "eligible": list(eligible),
        "vetoes": list(vetoes),
        "abstained": bool(abstained or native_selected_id is None),
        "stopping_reason": stopping_reason,
        "fallback_used": bool(fallback_used),
        "fastest_observed_diagnostic": fastest_observed,
        "granted_fastest_as_native": False,
    }


def from_pairwise(native: dict[str, Any], pool: list[dict[str, Any]], log: list[dict[str, Any]], engine: str) -> dict[str, Any]:
    selected = native.get("selected")
    fingerprint = None
    if isinstance(selected, int) and 0 <= selected < len(pool):
        fingerprint = pool[selected].get("configuration_fingerprint")
    fastest = None
    feasible = [row for row in log if row.get("status") == "SUCCEEDED" and row.get("duration_s") is not None]
    if feasible:
        fastest = min(feasible, key=lambda row: float(row["duration_s"]))
    return native_decision(
        requested_engine=engine,
        executed_engine=engine,
        native_selected_id=selected,
        native_fingerprint=fingerprint,
        eligible=[row.get("index") for row in feasible],
        vetoes=[row.get("index") for row in log if row.get("status") != "SUCCEEDED"],
        abstained=selected is None,
        stopping_reason=native.get("stopping_reason"),
        fallback_used=False,
        fastest_observed=fastest,
    )
