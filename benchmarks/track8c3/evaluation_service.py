"""Protected EvaluationService for controlled Track 8C.3/8C.3B algorithm comparison.

Hidden problem state lives on the service instance, not in a process-global
registry. ``close()`` / context-manager exit / weak-reference finalization
release that state. Immutable sealed problem tables may be reused across
evaluations of the same problem; each service still owns an isolated ledger.

The public decision-time interface never exposes hidden outcomes, realized
future costs, the oracle optimum, or the complete outcome array.
"""
from __future__ import annotations

import copy
import threading
import weakref
from dataclasses import asdict, dataclass
from typing import Any

from studio.evidence.algorithms import TraceCollector
from studio.optimizer.provenance import classify_candidate

FIELDS = ("layer_height_mm", "infill_pattern", "infill_density_pct", "wall_loops", "wall_generator",
          "ironing_type", "brim_type", "support_strategy", "rotation_deg", "layout_mode")

_LIVE_LOCK = threading.Lock()
_LIVE_SERVICES = 0
_CLOSED_SERVICES = 0


class BudgetExhausted(RuntimeError):
    """Raised when an evaluation cannot start within the preregistered budgets."""


class ServiceClosed(RuntimeError):
    """Raised when a closed evaluation service is used."""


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


@dataclass(frozen=True)
class SealedProblem:
    """Immutable reusable problem representation.

    ``outcomes`` is hidden evaluator state. Decision policies receive only
    sanitized candidate views derived from ``candidates``.
    """

    family: str
    seed: Any
    candidates: tuple[dict[str, Any], ...]
    outcomes: dict[str, dict[str, Any]]
    by_key: dict[Any, str]
    fingerprints: tuple[str, ...]

    @property
    def domain_size(self) -> int:
        return len(self.candidates)

    def feasible_count(self) -> int:
        return sum(1 for row in self.outcomes.values() if row["feasible"] and row["verified"])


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


def _config_fingerprint(config: dict[str, Any]) -> str:
    view = _observable_config_view(config)
    return repr(tuple(view[name] if name != "rotation_deg" else tuple(view[name]) for name in FIELDS))


def build_sealed_problem(problem: Any, *,
                         outcome_mutations: dict[str, dict[str, float]] | None = None) -> SealedProblem:
    """Construct the canonical domain and hidden outcome table once."""
    candidates: list[dict[str, Any]] = []
    outcomes: dict[str, dict[str, Any]] = {}
    seen_keys: set[Any] = set()
    fingerprints: list[str] = []
    baseline_observable: dict[str, Any] | None = None
    generator_meta = dict(getattr(problem, "candidate_provenance", None) or {})
    for config in problem.domain():
        key = problem.key(config)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        candidate_id = f"c{len(candidates):04d}"
        seconds, grams, cost, feasible, verified = problem.score(config)
        mutation = dict((outcome_mutations or {}).get(candidate_id) or {})
        frozen_config = copy.deepcopy(config)
        observable = _observable_config_view(frozen_config)
        is_baseline = not candidates
        if is_baseline:
            baseline_observable = dict(observable)
        meta = dict(generator_meta.get(repr(key)) or generator_meta.get(str(key)) or {})
        provenance = classify_candidate(
            observable,
            baseline_observable=baseline_observable or observable,
            baseline=is_baseline,
            generator_stage=meta.get("stage") or frozen_config.get("stage"),
            generator_identity=meta.get("generator_identity") or getattr(problem, "generator_identity", None),
            parent_candidate_id=None if is_baseline else "c0000",
            generation_rationale=meta.get("reason") or frozen_config.get("reason"),
            sequence=len(candidates),
            observations_available=0,
        )
        row = {
            "candidate_id": candidate_id,
            "key": key,
            "config": frozen_config,
            "observable": observable,
            "baseline": is_baseline,
            "provenance": provenance,
        }
        candidates.append(row)
        fingerprints.append(_config_fingerprint(frozen_config))
        outcomes[candidate_id] = {
            "seconds": float(mutation.get("seconds", seconds)),
            "grams": float(mutation.get("grams", grams)),
            "realized_cost_s": float(mutation.get("realized_cost_s", cost)),
            "feasible": bool(mutation.get("feasible", feasible)),
            "verified": bool(mutation.get("verified", verified)),
        }
    return SealedProblem(
        family=str(getattr(problem, "family", "unknown")),
        seed=getattr(problem, "seed", None),
        candidates=tuple(candidates),
        outcomes=outcomes,
        by_key={row["key"]: row["candidate_id"] for row in candidates},
        fingerprints=tuple(fingerprints),
    )


def live_service_count() -> int:
    with _LIVE_LOCK:
        return _LIVE_SERVICES


def closed_service_count() -> int:
    with _LIVE_LOCK:
        return _CLOSED_SERVICES


def reset_service_counters() -> None:
    global _LIVE_SERVICES, _CLOSED_SERVICES
    with _LIVE_LOCK:
        _LIVE_SERVICES = 0
        _CLOSED_SERVICES = 0


def _finalize_state(state_holder: dict[str, Any]) -> None:
    """Defense-in-depth cleanup if a caller forgets ``close()``."""
    state = state_holder.get("state")
    if not state or state.get("closed"):
        return
    state["closed"] = True
    state["ledger"] = []
    state["outcomes"] = {}
    state["candidates"] = ()
    state["by_key"] = {}
    state["collector"] = None
    global _LIVE_SERVICES, _CLOSED_SERVICES
    with _LIVE_LOCK:
        if _LIVE_SERVICES > 0:
            _LIVE_SERVICES -= 1
        _CLOSED_SERVICES += 1


class EvaluationService:
    """Sealed evaluation oracle facade. Instances expose no hidden state."""

    __slots__ = ("_EvaluationService__state", "_EvaluationService__finalizer", "__weakref__")

    def __init__(self, problem: Any, *, trial_budget: int, expense_budget_s: float,
                 overrun_policy: str = "first_eval_allowed", quantity: int = 1,
                 collector: TraceCollector | None = None,
                 outcome_mutations: dict[str, dict[str, float]] | None = None,
                 sealed: SealedProblem | None = None):
        if overrun_policy not in {"first_eval_allowed", "strict"}:
            raise ValueError("overrun_policy must be 'first_eval_allowed' or 'strict'")
        sealed_problem = sealed or build_sealed_problem(problem, outcome_mutations=outcome_mutations)
        if sealed is not None and outcome_mutations:
            sealed_problem = build_sealed_problem(problem, outcome_mutations=outcome_mutations)
        # Copy hidden outcomes and candidate rows so one run cannot mutate another
        # or the reusable sealed problem table.
        outcomes = {cid: dict(row) for cid, row in sealed_problem.outcomes.items()}
        candidates = tuple(
            {
                **row,
                "config": copy.deepcopy(row["config"]),
                "observable": dict(row["observable"]),
                "provenance": copy.deepcopy(row.get("provenance") or {}),
            }
            for row in sealed_problem.candidates
        )
        state = {
            "candidates": candidates,
            "outcomes": outcomes,
            "by_key": dict(sealed_problem.by_key),
            "trial_budget": int(trial_budget),
            "expense_budget_s": float(expense_budget_s),
            "overrun_policy": overrun_policy,
            "quantity": int(quantity),
            "ledger": [],
            "spent_s": 0.0,
            "selected_candidate_id": None,
            "collector": collector,
            "problem_family": sealed_problem.family,
            "problem_seed": sealed_problem.seed,
            "domain_size": sealed_problem.domain_size,
            "closed": False,
            "cancelled": False,
            "search_pool_ids": [row["candidate_id"] for row in candidates],
            "expansion_log": [],
            "by_id": {row["candidate_id"]: row for row in candidates},
            "cost_cache": {},
        }
        object.__setattr__(self, "_EvaluationService__state", state)
        holder = {"state": state}
        finalizer = weakref.finalize(self, _finalize_state, holder)
        object.__setattr__(self, "_EvaluationService__finalizer", finalizer)
        global _LIVE_SERVICES
        with _LIVE_LOCK:
            _LIVE_SERVICES += 1

    def close(self) -> None:
        """Release hidden state and per-evaluation ledger deterministically."""
        state = object.__getattribute__(self, "_EvaluationService__state")
        if state.get("closed"):
            return
        finalizer = object.__getattribute__(self, "_EvaluationService__finalizer")
        if finalizer.alive:
            finalizer()
        else:
            _finalize_state({"state": state})

    def cancel(self) -> None:
        self._state()["cancelled"] = True

    def __enter__(self) -> "EvaluationService":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def _state(self) -> dict[str, Any]:
        state = object.__getattribute__(self, "_EvaluationService__state")
        if state.get("closed"):
            raise ServiceClosed("evaluation service is closed")
        return state

    def available_candidates(self) -> list[dict[str, Any]]:
        """Sanitized observable candidates: identity, config, and provenance."""
        state = self._state()
        allowed = set(state.get("search_pool_ids") or [])
        rows = []
        for row in state["candidates"]:
            if allowed and row["candidate_id"] not in allowed:
                continue
            payload = {
                "candidate_id": row["candidate_id"],
                "config": copy.deepcopy(row["config"]),
                "observable": dict(row["observable"]),
                "baseline": row["baseline"],
                "provenance": copy.deepcopy(row.get("provenance") or {}),
            }
            rows.append(payload)
        return rows

    def restrict_search_pool(self, candidate_ids: list[str]) -> None:
        state = self._state()
        known = {row["candidate_id"] for row in state["candidates"]}
        if len(candidate_ids) != len(set(candidate_ids)):
            raise ValueError("search pool restriction rejects duplicate candidate IDs")
        unknown = [cid for cid in candidate_ids if cid not in known]
        if unknown:
            raise KeyError(f"unknown candidate: {unknown[0]!r}")
        if not candidate_ids:
            raise ValueError("search pool restriction cannot be empty")
        current = set(state.get("search_pool_ids") or [])
        requested = set(candidate_ids)
        if current and not requested.issubset(current):
            raise ValueError("search pool restriction cannot widen the active pool")
        state["search_pool_ids"] = list(candidate_ids)
        state["domain_size"] = len(candidate_ids)

    def expand_search_pool(self, candidate_ids: list[str], *, parent_candidate_id: str | None, rationale: str) -> list[str]:
        """Add legal domain members after observations. Requires a verified incumbent."""
        state = self._state()
        history = state["ledger"]
        if not history:
            raise RuntimeError("sequential expansion requires at least one evaluated candidate")
        feasible = [entry for entry in history if entry.feasible and entry.verified]
        if not feasible:
            raise RuntimeError("sequential expansion requires a verified feasible incumbent")
        incumbent = min(feasible, key=lambda entry: entry.seconds)
        if parent_candidate_id is not None and parent_candidate_id != incumbent.candidate_id:
            raise RuntimeError("expansion parent must match the verified incumbent")
        known = {row["candidate_id"] for row in state["candidates"]}
        if len(candidate_ids) != len(set(candidate_ids)):
            raise ValueError("search pool expansion rejects duplicate candidate IDs")
        unknown = [cid for cid in candidate_ids if cid not in known]
        if unknown:
            raise KeyError(f"unknown candidate: {unknown[0]!r}")
        added = []
        current = list(state.get("search_pool_ids") or [])
        seen = set(current)
        observations = len(history)
        for cid in candidate_ids:
            if cid in seen:
                continue
            current.append(cid)
            seen.add(cid)
            added.append(cid)
            for row in state["candidates"]:
                if row["candidate_id"] == cid:
                    provenance = dict(row.get("provenance") or {})
                    provenance["stage"] = "E_local_refinement"
                    provenance["stage_source"] = "observation_conditioned_expansion"
                    provenance["parent_candidate_id"] = incumbent.candidate_id
                    provenance["generation_rationale"] = rationale
                    provenance["observations_available_at_generation"] = observations
                    row["provenance"] = provenance
                    break
        state["search_pool_ids"] = current
        state["domain_size"] = len(current)
        if added:
            state["expansion_log"].append({
                "parent_candidate_id": incumbent.candidate_id,
                "added": list(added),
                "observations_available": observations,
                "rationale": rationale,
            })
        return added

    def expansion_log(self) -> list[dict[str, Any]]:
        return copy.deepcopy(self._state().get("expansion_log") or [])

    def observable_features(self, candidate: Any) -> dict[str, Any]:
        row = self._row(candidate)
        return dict(row["observable"])

    def candidate_id_for_key(self, key: Any) -> str | None:
        return self._state()["by_key"].get(key)

    def candidate_id_for_config(self, config: dict[str, Any]) -> str | None:
        view = _observable_config_view(config)
        for row in self._state()["candidates"]:
            if row["observable"] == view:
                return row["candidate_id"]
        cid = config.get("candidate_id")
        if isinstance(cid, str):
            try:
                self._row(cid)
                return cid
            except KeyError:
                return None
        return None

    def key_for(self, candidate: Any) -> Any:
        return self._row(candidate)["key"]

    def config_for(self, candidate: Any) -> dict[str, Any]:
        return copy.deepcopy(self._row(candidate)["config"])

    def domain_size(self) -> int:
        return int(self._state()["domain_size"])

    def _row(self, candidate: Any) -> dict[str, Any]:
        state = self._state()
        if isinstance(candidate, dict):
            cid = candidate.get("candidate_id")
        else:
            cid = candidate
        row = (state.get("by_id") or {}).get(cid)
        if row is not None:
            return row
        raise KeyError(f"unknown candidate: {cid!r}")

    def predict_cost(self, candidate: Any) -> float:
        """Observable-only rough evaluation-cost prediction in seconds."""
        state = self._state()
        cid = candidate.get("candidate_id") if isinstance(candidate, dict) else candidate
        cached = (state.get("cost_cache") or {}).get(cid)
        if cached is not None:
            return cached
        obs = self._row(candidate)["observable"]
        layer = max(0.08, float(obs.get("layer_height_mm") or 0.2))
        density = float(obs.get("infill_density_pct") or 0) / 100.0
        walls = float(obs.get("wall_loops") or 2)
        support = 0.15 if obs.get("support_strategy") not in {None, "none"} else 0.0
        value = round(0.25 + 0.20 / layer * 0.2 + density * 0.4 + walls * 0.05 + support, 4)
        state.setdefault("cost_cache", {})[cid] = value
        return value

    def production_quantity(self) -> int:
        return self._state()["quantity"]

    def remaining_budget(self) -> dict[str, float]:
        state = self._state()
        return {
            "trial_budget_remaining": max(0, state["trial_budget"] - len(state["ledger"])),
            "expense_budget_remaining_s": round(state["expense_budget_s"] - state["spent_s"], 6),
        }

    def can_afford_predicted(self, candidate: Any) -> bool:
        """Predicted-cost affordability under the preregistered overrun policy."""
        state = self._state()
        if state.get("cancelled"):
            return False
        if len(state["ledger"]) >= state["trial_budget"]:
            return False
        predicted = self.predict_cost(candidate)
        if state["overrun_policy"] == "first_eval_allowed" and not state["ledger"]:
            return True
        return state["spent_s"] + predicted <= state["expense_budget_s"] + 1e-9

    def evaluate(self, candidate: Any) -> dict[str, Any]:
        """Invoke the sealed evaluator for exactly one candidate."""
        state = self._state()
        if state.get("cancelled"):
            raise BudgetExhausted("evaluation cancelled")
        row = self._row(candidate)
        cid = row["candidate_id"]
        allowed = set(state.get("search_pool_ids") or [])
        if allowed and cid not in allowed:
            raise KeyError(f"candidate {cid!r} is outside the active evaluation pool")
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

    def domain_fully_evaluated(self) -> bool:
        state = self._state()
        evaluated = {entry.candidate_id for entry in state["ledger"]}
        active = set(state.get("search_pool_ids") or [])
        return bool(active) and active.issubset(evaluated)

    def legal_domain_size(self) -> int:
        return len(self._state()["candidates"])

    def active_pool_exhausted(self) -> bool:
        return self.domain_fully_evaluated()

    def globally_exhausted(self) -> bool:
        evaluated = {entry.candidate_id for entry in self._state()["ledger"]}
        return len(evaluated) >= len(self._state()["candidates"])

    def domain_has_feasible(self) -> bool | None:
        """Return True/False only when the entire domain has been observed."""
        if not self.domain_fully_evaluated():
            return None
        return any(entry.feasible and entry.verified for entry in self._state()["ledger"])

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
                   outcome_mutations: dict[str, dict[str, float]] | None = None,
                   sealed: SealedProblem | None = None) -> EvaluationService:
    return EvaluationService(
        problem,
        trial_budget=trial_budget,
        expense_budget_s=expense_budget_s,
        overrun_policy=overrun_policy,
        quantity=quantity,
        collector=collector,
        outcome_mutations=outcome_mutations,
        sealed=sealed,
    )
