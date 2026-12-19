"""Protected EvaluationService for controlled Track 8C.3 algorithm comparison.

The service owns hidden problem state (realized costs, objective values, the
oracle-optimal candidate, hidden workload parameters) inside a module-private
sealed registry. Instances expose ONLY decision-time observables through a
narrow public interface:

- no public attribute ever contains hidden outcomes, realized future costs,
  the oracle optimum, or the complete outcome array;
- ``vars()`` on an instance raises ``TypeError`` (``__slots__`` without
  ``__dict__``);
- hidden state lives in a closure-keyed module registry keyed by an opaque
  token that is itself never exposed as a public attribute.

Budget enforcement is physical and chronological: every evaluation appends a
frozen :class:`LedgerEntry` and emits independently timestamped
:class:`TraceCollector` events. ``can_afford_predicted`` uses ONLY predicted
costs and the preregistered overrun policy; it never inspects realized costs
before they are observed.
"""
from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass
from typing import Any, Iterable

from studio.evidence.algorithms import TraceCollector

# Module-private sealed state. Keyed by an opaque per-instance token; never
# exposed through any public attribute of EvaluationService. Adapters and test
# code only ever see the public decision-time interface.
_SEALED: dict[str, dict[str, Any]] = {}

FIELDS = ("layer_height_mm", "infill_pattern", "infill_density_pct", "wall_loops", "wall_generator",
          "ironing_type", "brim_type", "support_strategy", "rotation_deg", "layout_mode")


class BudgetExhausted(RuntimeError):
    """Raised when an evaluation cannot start within the preregistered budgets."""


@dataclass(frozen=True)
class LedgerEntry:
    seq: int
    candidate_id: str
    predicted_cost_s: float
    realized_cost_s: float
    cumulative_cost_s: float
    seconds: float
    grams: float
    feasible: bool
    verified: bool
    budget_before_s: float
    budget_after_s: float
    overrun: bool
    overrun_s: float


@dataclass(frozen=True)
class EvaluationSummary:
    eval_count: int
    unique_evaluated_ids: tuple[str, ...]
    realized_expense_s: float
    overrun_count: int
    overrun_s: float
    ledger: tuple[dict[str, Any], ...]
    trace_events: tuple[dict[str, Any], ...]
    selected_candidate_id: Any
    best_feasible_candidate_id: Any
    hard_constraint_violations: tuple[str, ...]


def _observable_config_view(config: dict[str, Any]) -> dict[str, Any]:
    """Extract the observable mixed-variable view of a compiled configuration."""
    advanced = (config.get("advanced_settings") or {}).get("overrides") or {}
    return {
        "layer_height_mm": config.get("layer_height_mm"),
        "infill_pattern": config.get("infill_pattern"),
        "infill_density_pct": config.get("infill_density_pct"),
        "wall_loops": config.get("wall_loops"),
        "wall_generator": advanced.get("wall_generator", "classic"),
        "ironing_type": advanced.get("ironing_type", "no ironing"),
        "brim_type": config.get("brim_type"),
        "support_strategy": config.get("support_strategy"),
        "rotation_deg": tuple(config.get("rotation_deg") or ()),
        "layout_mode": config.get("layout_mode") or "native",
    }


class EvaluationService:
    """Sealed evaluation oracle facade. Instances expose no hidden state."""

    __slots__ = ("_EvaluationService__token",)

    def __init__(self, problem: Any, *, trial_budget: int, expense_budget_s: float,
                 overrun_policy: str = "first_eval_allowed", quantity: int = 1,
                 collector: TraceCollector | None = None,
                 outcome_mutations: dict[str, dict[str, float]] | None = None):
        if overrun_policy not in {"first_eval_allowed", "strict"}:
            raise ValueError("overrun_policy must be 'first_eval_allowed' or 'strict'")
        token = uuid.uuid4().hex
        object.__setattr__(self, "_EvaluationService__token", token)

        # Hidden state: never attached to the instance.
        candidates: list[dict[str, Any]] = []
        outcomes: dict[str, dict[str, Any]] = {}
        seen_keys: set[Any] = set()
        for index, config in enumerate(problem.domain()):
            key = problem.key(config)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            candidate_id = f"c{len(candidates):04d}"
            seconds, grams, cost, feasible, verified = problem.score(config)
            mutation = dict((outcome_mutations or {}).get(candidate_id) or {})
            row = {
                "candidate_id": candidate_id,
                "key": key,
                "config": config,
                "observable": _observable_config_view(config),
                "baseline": not candidates,
            }
            candidates.append(row)
            outcomes[candidate_id] = {
                "seconds": float(mutation.get("seconds", seconds)),
                "grams": float(mutation.get("grams", grams)),
                "realized_cost_s": float(mutation.get("realized_cost_s", cost)),
                "feasible": bool(mutation.get("feasible", feasible)),
                "verified": bool(mutation.get("verified", verified)),
            }
        _SEALED[token] = {
            "candidates": candidates,
            "outcomes": outcomes,
            "by_key": {row["key"]: row["candidate_id"] for row in candidates},
            "trial_budget": int(trial_budget),
            "expense_budget_s": float(expense_budget_s),
            "overrun_policy": overrun_policy,
            "quantity": int(quantity),
            "ledger": [],
            "spent_s": 0.0,
            "selected_candidate_id": None,
            "collector": collector,
            "problem_family": getattr(problem, "family", "unknown"),
            "problem_seed": getattr(problem, "seed", None),
        }

    # ---- internal helpers (never expose hidden rows publicly) ----

    def _state(self) -> dict[str, Any]:
        return _SEALED[object.__getattribute__(self, "_EvaluationService__token")]

    # ---- decision-time public interface ----

    def available_candidates(self) -> list[dict[str, Any]]:
        """Sanitized observable candidates: identity + effective config only."""
        return [
            {
                "candidate_id": row["candidate_id"],
                "config": row["config"],
                "observable": dict(row["observable"]),
                "baseline": row["baseline"],
            }
            for row in self._state()["candidates"]
        ]

    def observable_features(self, candidate: Any) -> dict[str, Any]:
        row = self._row(candidate)
        return dict(row["observable"])

    def candidate_id_for_key(self, key: Any) -> str | None:
        return self._state()["by_key"].get(key)

    def key_for(self, candidate: Any) -> Any:
        return self._row(candidate)["key"]

    def config_for(self, candidate: Any) -> dict[str, Any]:
        return self._row(candidate)["config"]

    def _row(self, candidate: Any) -> dict[str, Any]:
        state = self._state()
        if isinstance(candidate, dict):
            cid = candidate.get("candidate_id")
        else:
            cid = candidate
        for row in state["candidates"]:
            if row["candidate_id"] == cid:
                return row
        raise KeyError(f"unknown candidate: {cid!r}")

    def predict_cost(self, candidate: Any) -> float:
        """Observable-only rough evaluation-cost prediction in seconds.

        Uses only effective configuration features (layer height, density,
        walls, support strategy). It never references realized outcomes.
        """
        obs = self._row(candidate)["observable"]
        layer = max(0.08, float(obs.get("layer_height_mm") or 0.2))
        density = float(obs.get("infill_density_pct") or 0) / 100.0
        walls = float(obs.get("wall_loops") or 2)
        support = 0.15 if obs.get("support_strategy") not in {None, "none"} else 0.0
        return round(0.25 + 0.20 / layer * 0.2 + density * 0.4 + walls * 0.05 + support, 4)

    def production_quantity(self) -> int:
        return self._state()["quantity"]

    def remaining_budget(self) -> dict[str, float]:
        state = self._state()
        return {
            "trial_budget_remaining": max(0, state["trial_budget"] - len(state["ledger"])),
            "expense_budget_remaining_s": round(state["expense_budget_s"] - state["spent_s"], 6),
        }

    def can_afford_predicted(self, candidate: Any) -> bool:
        """Predicted-cost affordability under the preregistered overrun policy.

        NEVER inspects realized costs: uses only ``predict_cost`` and the
        already-observed ledger spend.
        """
        state = self._state()
        if len(state["ledger"]) >= state["trial_budget"]:
            return False
        predicted = self.predict_cost(candidate)
        if state["overrun_policy"] == "first_eval_allowed" and not state["ledger"]:
            return True
        return state["spent_s"] + predicted <= state["expense_budget_s"] + 1e-9

    def evaluate(self, candidate: Any) -> dict[str, Any]:
        """Invoke the sealed evaluator for exactly one candidate.

        Records a chronological ledger entry, emits trace events, and returns
        ONLY the observed outcome for this single candidate.
        """
        state = self._state()
        row = self._row(candidate)
        cid = row["candidate_id"]
        collector = state.get("collector")
        budget_before = state["expense_budget_s"] - state["spent_s"]
        if not self.can_afford_predicted(cid):
            raise BudgetExhausted(
                f"Evaluation of {cid} cannot start within trial/expense budgets "
                f"(policy={state['overrun_policy']})"
            )
        if collector is not None:
            collector.record(
                "EVALUATION_REQUESTED",
                candidate_id=cid,
                budget_state={"evaluations_completed": len(state["ledger"]), "budget_remaining_s": round(budget_before, 6)},
            )
        predicted = self.predict_cost(cid)
        outcome = dict(state["outcomes"][cid])
        realized = float(outcome["realized_cost_s"])
        state["spent_s"] += realized
        overrun = state["spent_s"] > state["expense_budget_s"] + 1e-9
        overrun_s = max(0.0, state["spent_s"] - state["expense_budget_s"]) if overrun else 0.0
        entry = LedgerEntry(
            seq=len(state["ledger"]) + 1,
            candidate_id=cid,
            predicted_cost_s=predicted,
            realized_cost_s=realized,
            cumulative_cost_s=round(state["spent_s"], 6),
            seconds=float(outcome["seconds"]),
            grams=float(outcome["grams"]),
            feasible=bool(outcome["feasible"]),
            verified=bool(outcome["verified"]),
            budget_before_s=round(budget_before, 6),
            budget_after_s=round(state["expense_budget_s"] - state["spent_s"], 6),
            overrun=overrun,
            overrun_s=round(overrun_s, 6),
        )
        state["ledger"].append(entry)
        observed = {
            "candidate_id": cid,
            "seconds": entry.seconds,
            "grams": entry.grams,
            "realized_cost_s": entry.realized_cost_s,
            "feasible": entry.feasible,
            "verified": entry.verified,
        }
        if collector is not None:
            collector.record(
                "EVALUATION_COMPLETED",
                candidate_id=cid,
                budget_state={"evaluations_completed": len(state["ledger"]), "budget_remaining_s": round(state["expense_budget_s"] - state["spent_s"], 6)},
                payload={"seconds": entry.seconds, "feasible": entry.feasible, "verified": entry.verified},
            )
            best = self._best_feasible_id(state)
            if best == cid:
                collector.record(
                    "INCUMBENT_UPDATED",
                    candidate_id=cid,
                    budget_state={"evaluations_completed": len(state["ledger"])},
                    payload={"seconds": entry.seconds},
                )
        return observed

    @staticmethod
    def _best_feasible_id(state: dict[str, Any]) -> str | None:
        best_id, best_seconds = None, None
        for entry in state["ledger"]:
            if entry.feasible and entry.verified and (best_seconds is None or entry.seconds < best_seconds):
                best_id, best_seconds = entry.candidate_id, entry.seconds
        return best_id

    def observed_history(self) -> list[dict[str, Any]]:
        """Already-evaluated outcomes only, in chronological order."""
        return [
            {
                "candidate_id": entry.candidate_id,
                "seconds": entry.seconds,
                "grams": entry.grams,
                "realized_cost_s": entry.realized_cost_s,
                "feasible": entry.feasible,
                "verified": entry.verified,
            }
            for entry in self._state()["ledger"]
        ]

    def ledger(self) -> list[dict[str, Any]]:
        """Frozen ledger dicts (defensive copies; reconstruction cannot mutate them)."""
        return [asdict(entry) for entry in self._state()["ledger"]]

    def mark_selected(self, candidate_id: Any) -> None:
        self._state()["selected_candidate_id"] = candidate_id

    def summary(self) -> EvaluationSummary:
        state = self._state()
        ledger = tuple(asdict(entry) for entry in state["ledger"])
        trace = tuple(state["collector"].to_dicts()) if state.get("collector") is not None else ()
        violations: list[str] = []
        for entry in state["ledger"]:
            if entry.seq > state["trial_budget"]:
                violations.append(f"trial_budget_exceeded_at_seq_{entry.seq}")
        unique_ids = tuple(dict.fromkeys(entry.candidate_id for entry in state["ledger"]))
        return EvaluationSummary(
            eval_count=len(state["ledger"]),
            unique_evaluated_ids=unique_ids,
            realized_expense_s=round(state["spent_s"], 6),
            overrun_count=sum(1 for entry in state["ledger"] if entry.overrun),
            overrun_s=round(max((entry.overrun_s for entry in state["ledger"]), default=0.0), 6),
            ledger=ledger,
            trace_events=trace,
            selected_candidate_id=state.get("selected_candidate_id"),
            best_feasible_candidate_id=self._best_feasible_id(state),
            hard_constraint_violations=tuple(violations),
        )


def create_service(problem: Any, *, trial_budget: int, expense_budget_s: float,
                   overrun_policy: str = "first_eval_allowed", quantity: int = 1,
                   collector: TraceCollector | None = None,
                   outcome_mutations: dict[str, dict[str, float]] | None = None) -> EvaluationService:
    return EvaluationService(
        problem,
        trial_budget=trial_budget,
        expense_budget_s=expense_budget_s,
        overrun_policy=overrun_policy,
        quantity=quantity,
        collector=collector,
        outcome_mutations=outcome_mutations,
    )
