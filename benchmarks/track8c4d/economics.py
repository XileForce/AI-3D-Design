"""Equal-terms preparation cost reconstruction."""
from __future__ import annotations

from typing import Any


def standalone_cold_cost(requests: list[dict[str, Any]]) -> dict[str, Any]:
    """Charge each policy for distinct required slices in its own logical cache."""
    seen: dict[str, float | None] = {}
    unknown = False
    total = 0.0
    for row in requests:
        key = str(row.get("cost_key") or "")
        cost = row.get("fresh_slice_s")
        if not key or cost is None:
            unknown = True
            continue
        if key not in seen:
            seen[key] = float(cost)
            total += float(cost)
    return {
        "standalone_cold_s": None if unknown else total,
        "known_partial_s": total if unknown and seen else None,
        "unknown_total": unknown,
        "unique_slices": len(seen),
        "unknown": unknown,
        "classification": "partial_known_cost" if unknown else "reference_cost_table",
    }


def replay_order_invariant(arms: dict[str, list[dict[str, Any]]], orders: list[list[str]]) -> dict[str, Any]:
    scores = []
    for order in orders:
        scores.append({arm: standalone_cold_cost(arms[arm])["standalone_cold_s"] for arm in order})
    first = scores[0]
    invariant = all(score == first for score in scores)
    return {"invariant": invariant, "scores": scores}


def net_seconds_saved(baseline_s: float | None, selected_s: float | None, baseline_prep_s: float | None, policy_prep_s: float | None) -> float | None:
    if None in {baseline_s, selected_s, baseline_prep_s, policy_prep_s}:
        return None
    return float(baseline_s) - float(selected_s) - (float(policy_prep_s) - float(baseline_prep_s))
