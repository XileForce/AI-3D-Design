"""Bounded geometry-aware proposals. A proposal is not an applied slicer setting."""

from __future__ import annotations

from typing import Any

from studio.optimizer.space import propose_candidates


def generate_hierarchical_candidates(config: dict[str, Any], brief: Any, features: dict[str, Any] | None = None, *, capacity: int = 32) -> dict[str, Any]:
    features = features or {}
    produced = propose_candidates(config, brief, features)
    policy = str(config.get("support_policy") or getattr(brief, "support_policy", "automatic"))
    top_area = float(((features.get("inferred") or {}).get("top_horizontal_area_mm2") or 0))
    rows = []
    unavailable = list((produced.get("space") or {}).get("exclusions") or [])
    for proposal in produced["proposals"]:
        if policy == "strict_support_free" and proposal.get("supports"):
            unavailable.append({"parameter": "supports", "reason": "Strict support-free does not silently enable support."})
            continue
        if proposal.get("family") == "surface" and top_area <= 0:
            unavailable.append({"parameter": "ironing_type", "reason": "No exposed top area was observed, so ironing is not proposed."})
            continue
        stage = "A_baseline" if proposal.get("family") == "baseline" else ("C_interaction" if proposal.get("family") == "interaction" else "B_exploration")
        rows.append({**proposal, "stage": stage, "applied": False, "verified": False})
    if len(rows) > 1:
        rows[1]["stage"] = rows[1].get("stage") or "B_exploration"
    return {
        "capacity": int(capacity),
        "proposals": rows[: max(1, int(capacity))],
        "truncated": len(rows) > int(capacity),
        "unavailable": unavailable,
        "stages_present": sorted({row["stage"] for row in rows[:capacity]}),
        "note": "These are legal proposals. None has been sliced or applied.",
    }
