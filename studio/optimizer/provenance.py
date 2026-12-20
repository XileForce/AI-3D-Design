"""Observable candidate provenance for hierarchical manufacturing search.

Generator stages are preserved when a candidate was produced by the hierarchical
generator. Reference-domain candidates receive interaction-order classification
from observable parameter deltas versus the baseline. Hidden outcomes are never
used.
"""
from __future__ import annotations

from typing import Any

POOL_KEYS = (
    "layer_height_mm",
    "infill_pattern",
    "infill_density_pct",
    "wall_loops",
    "wall_generator",
    "ironing_type",
    "brim_type",
    "support_strategy",
    "rotation_deg",
    "layout_mode",
)

STAGE_FROM_ORDER = {
    0: "A_baseline",
    1: "B_single_change",
    2: "C_pairwise_interaction",
}

GENERATOR_STAGES = (
    "A_baseline",
    "B_single_change",
    "C_pairwise_interaction",
    "D_higher_order",
    "E_local_refinement",
    "E_sequential_refinement",
    "F_pareto_alternative",
)


def _norm(value: Any) -> Any:
    if isinstance(value, list):
        return tuple(value)
    return value


def parameter_changes(baseline: dict[str, Any], candidate: dict[str, Any], keys: tuple[str, ...] = POOL_KEYS) -> list[dict[str, Any]]:
    changes = []
    for key in keys:
        left = _norm(baseline.get(key))
        right = _norm(candidate.get(key))
        if left != right:
            changes.append({"parameter": key, "from": left, "to": right})
    return changes


def interaction_order(changes: list[dict[str, Any]]) -> int:
    return len(changes)


def stage_from_interaction_order(order: int, *, baseline: bool) -> str:
    if baseline or order <= 0:
        return "A_baseline"
    if order == 1:
        return "B_single_change"
    if order == 2:
        return "C_pairwise_interaction"
    return "D_higher_order"


def classify_candidate(
    observable: dict[str, Any],
    *,
    baseline_observable: dict[str, Any],
    baseline: bool,
    generator_stage: str | None = None,
    generator_identity: str | None = None,
    parent_candidate_id: str | None = None,
    generation_rationale: str | None = None,
    sequence: int | None = None,
    observations_available: int = 0,
) -> dict[str, Any]:
    """Return observable provenance. Does not invent generator stages."""
    changes = parameter_changes(baseline_observable, observable)
    order = 0 if baseline else interaction_order(changes)
    if generator_stage in GENERATOR_STAGES:
        stage = generator_stage
        stage_source = "generator"
    else:
        stage = None
        stage_source = "unavailable"
    return {
        "generator_identity": generator_identity,
        "stage": stage,
        "stage_source": stage_source,
        "interaction_order": order,
        "interaction_order_stage": stage_from_interaction_order(order, baseline=baseline),
        "parent_candidate_id": parent_candidate_id if not baseline else None,
        "parameter_changes": changes,
        "generation_rationale": generation_rationale,
        "conditional_activation": any(
            change["parameter"] == "support_strategy" for change in changes
        ),
        "creation_sequence": sequence,
        "observations_available_at_generation": int(observations_available),
    }


def hierarchical_stage_for_search(row: dict[str, Any]) -> str | None:
    """Stage used by hierarchical schedulers.

    Prefer genuine generator provenance. Fall back to observable interaction
    order, which is a real property of the configuration rather than a fabricated
    generator label.
    """
    stage = row.get("stage")
    if stage in GENERATOR_STAGES:
        return str(stage)
    order_stage = row.get("interaction_order_stage")
    if order_stage in GENERATOR_STAGES or order_stage in STAGE_FROM_ORDER.values() or order_stage == "D_higher_order":
        return str(order_stage)
    return None
