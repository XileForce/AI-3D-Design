"""Regret decomposition for a minimization objective such as print time."""

from __future__ import annotations


def decompose_regret(*, best_domain: float, best_generated: float, best_evaluated: float, selected: float) -> dict[str, float]:
    generation = best_generated - best_domain
    scheduling = best_evaluated - best_generated
    selection = selected - best_evaluated
    total = selected - best_domain
    if abs((generation + scheduling + selection) - total) > 1e-6:
        raise ValueError("Regret components do not add up.")
    return {
        "generation_regret": generation,
        "scheduling_regret": scheduling,
        "selection_regret": selection,
        "total_regret": total,
    }
