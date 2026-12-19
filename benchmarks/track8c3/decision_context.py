"""Restricted immutable decision context for Track 8C.3B adapters.

Adapters receive observable manufacturing information only. Hidden objective
values, oracle optima, family labels, and the problem scoring callable stay
inside the evaluation service / harness.
"""
from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Mapping


def _freeze(value: Any) -> Any:
    if isinstance(value, dict):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    if isinstance(value, tuple):
        return tuple(_freeze(item) for item in value)
    return value


def _brief_view(brief: Any) -> Mapping[str, Any]:
    if brief is None:
        payload = {}
    elif hasattr(brief, "as_dict"):
        payload = dict(brief.as_dict())
    elif isinstance(brief, dict):
        payload = dict(brief)
    else:
        payload = {
            "description": getattr(brief, "description", ""),
            "material": getattr(brief, "material", "pla"),
            "support_policy": getattr(brief, "support_policy", "automatic"),
            "manufacturing_objective": getattr(brief, "manufacturing_objective", "fastest"),
            "expected_production_quantity": getattr(brief, "expected_production_quantity", 1),
            "expected_loads": getattr(brief, "expected_loads", ""),
            "surface_appearance": getattr(brief, "surface_appearance", "standard"),
            "nozzle_mm": getattr(brief, "nozzle_mm", 0.4),
        }
    # Family labels and latent targets are not observable manufacturing briefs.
    payload.pop("family", None)
    payload.pop("targets", None)
    return _freeze(payload)


class ObservableBrief:
    """Attribute-accessible frozen brief for production callables."""

    __slots__ = ("_data",)

    def __init__(self, data: Mapping[str, Any]):
        object.__setattr__(self, "_data", data)

    def __getattr__(self, name: str) -> Any:
        data = object.__getattribute__(self, "_data")
        if name in data:
            return data[name]
        raise AttributeError(name)

    def as_dict(self) -> dict[str, Any]:
        return dict(object.__getattribute__(self, "_data"))


@dataclass(frozen=True)
class DecisionContext:
    brief: ObservableBrief
    features: Mapping[str, Any]
    quantity: int
    seed: int
    trial_budget: int
    expense_budget_s: float
    brief_view: Mapping[str, Any]


def build_decision_context(problem: Any, *, trial_budget: int, expense_budget_s: float,
                           quantity: int | None = None) -> DecisionContext:
    brief = getattr(problem, "brief", None)
    features = getattr(problem, "features", {}) or {}
    qty = quantity
    if qty is None:
        qty = int(getattr(brief, "expected_production_quantity", 1) or 1)
    view = _brief_view(brief)
    return DecisionContext(
        brief=ObservableBrief(view),
        features=_freeze(features),
        quantity=max(1, int(qty)),
        seed=int(getattr(problem, "seed", 0) or 0),
        trial_budget=int(trial_budget),
        expense_budget_s=float(expense_budget_s),
        brief_view=view,
    )


FORBIDDEN_CONTEXT_ATTRS = (
    "score", "domain", "targets", "family", "offset", "scale", "key", "baseline", "space",
)
