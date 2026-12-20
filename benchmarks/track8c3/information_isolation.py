"""Track 8C.3 Phase H — adversarial information-isolation verification.

Tests all 7 leakage invariants across EVERY registered adapter and writes
``reports/track8c3_information_isolation.json``. A failure of any invariant
for any adapter is recorded as a violation, never hidden.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from benchmarks.track7e2.problems import Problem
from benchmarks.track8c3.adapters.base import ADAPTER_REGISTRY, run_adapter
from benchmarks.track8c3.evaluation_service import create_service

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "reports" / "track8c3_information_isolation.json"

PROBLEMS = (("separable", 0), ("mixed", 1), ("conditional", 2))
TRIAL_BUDGET = 5
PUBLIC_API = {
    "available_candidates", "observable_features", "candidate_id_for_key", "candidate_id_for_config",
    "key_for", "config_for", "predict_cost", "production_quantity", "remaining_budget",
    "can_afford_predicted", "evaluate", "observed_history", "ledger", "mark_selected", "summary",
    "close", "cancel", "domain_size", "domain_fully_evaluated", "domain_has_feasible",
    "restrict_search_pool", "expand_search_pool", "expansion_log",
    "legal_domain_size", "active_pool_exhausted", "globally_exhausted",
}
FORBIDDEN_OUTCOME_KEYS = {"seconds", "grams", "realized_cost_s", "feasible", "verified"}


def _deep_scan(obj: Any, forbidden: set[str], path: str = "") -> list[str]:
    """Find forbidden outcome keys anywhere inside a returned object graph."""
    hits: list[str] = []
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key in forbidden:
                hits.append(f"{path}.{key}")
            hits.extend(_deep_scan(value, forbidden, f"{path}.{key}"))
    elif isinstance(obj, (list, tuple)):
        for index, value in enumerate(obj):
            hits.extend(_deep_scan(value, forbidden, f"{path}[{index}]"))
    return hits


def _all_candidate_ids(problem: Problem) -> list[str]:
    service = create_service(problem, trial_budget=1, expense_budget_s=1e6)
    return [row["candidate_id"] for row in service.available_candidates()]


def _prefix_k(order: list[str]) -> int:
    return max(1, len(order) // 2)


def check_structural_isolation() -> dict[str, Any]:
    """Invariants 4 & 5: hidden state is never exposed through the public interface."""
    problem = Problem("separable", 0)
    service = create_service(problem, trial_budget=2, expense_budget_s=1e6)
    public = {name for name in dir(service) if not name.startswith("_")}
    unexpected = sorted(public - PUBLIC_API)
    try:
        vars(service)
        vars_error = None
    except TypeError:
        vars_error = "TypeError"
    candidates = service.available_candidates()
    leaks_in_candidates = _deep_scan(candidates, FORBIDDEN_OUTCOME_KEYS)
    observable = service.observable_features(candidates[0])
    leaks_in_features = _deep_scan(observable, FORBIDDEN_OUTCOME_KEYS)
    # observed_history before any evaluation must be empty: no outcome array access.
    pre_history = service.observed_history()
    service.evaluate(candidates[0]["candidate_id"])
    history = service.observed_history()
    history_only_evaluated = len(history) == 1 and history[0]["candidate_id"] == candidates[0]["candidate_id"]
    # Summary ledger must not cover unevaluated candidates.
    summary = service.summary()
    ledger_covers_only_evaluated = len(summary.ledger) == 1
    ok = (
        not unexpected
        and vars_error == "TypeError"
        and not leaks_in_candidates
        and not leaks_in_features
        and not pre_history
        and history_only_evaluated
        and ledger_covers_only_evaluated
    )
    return {
        "ok": bool(ok),
        "unexpected_public_attributes": unexpected,
        "vars_raises_typeerror": vars_error == "TypeError",
        "leaks_in_available_candidates": leaks_in_candidates,
        "leaks_in_observable_features": leaks_in_features,
        "pre_evaluation_history_empty": not pre_history,
        "history_covers_only_evaluated": history_only_evaluated,
        "ledger_covers_only_evaluated": ledger_covers_only_evaluated,
    }


def run_isolation_campaign(problems=PROBLEMS, trial_budget: int = TRIAL_BUDGET) -> dict[str, Any]:
    started = time.perf_counter()
    structural = check_structural_isolation()
    per_adapter: dict[str, Any] = {}

    for engine_id in ADAPTER_REGISTRY:
        adapter_results: dict[str, Any] = {}
        for family, seed in problems:
            problem = Problem(family, seed)
            base = run_adapter(engine_id, problem, trial_budget=trial_budget)
            order = base.evaluation_order
            k = _prefix_k(order)
            protected = list(dict.fromkeys(order[:k]))
            candidate_ids = _all_candidate_ids(problem)
            unprotected = [cid for cid in candidate_ids if cid not in protected]

            row: dict[str, Any] = {"family": family, "seed": seed, "base_eval_order": order, "k": k, "trace_verified": base.trace_verified}

            # Invariant 1: hidden future realized costs cannot change prior decisions.
            cost_mutations = {cid: {"realized_cost_s": 37.5} for cid in unprotected}
            cost_run = run_adapter(engine_id, problem, trial_budget=trial_budget, outcome_mutations=cost_mutations)
            row["i1_cost_prefix_identical"] = cost_run.evaluation_order[:k] == order[:k]

            # Invariant 2: hidden unevaluated objective values cannot change earlier selections.
            obj_mutations = {cid: {"seconds": 1.0} for cid in unprotected}
            obj_run = run_adapter(engine_id, problem, trial_budget=trial_budget, outcome_mutations=obj_mutations)
            row["i2_objective_prefix_identical"] = obj_run.evaluation_order[:k] == order[:k]
            # Decisions up to the first actually-observed altered outcome must match.
            first_altered_positions = [
                idx for idx, cid in enumerate(obj_run.evaluation_order) if cid in set(unprotected)
            ]
            # If the first altered outcome is observed at index k, the decision
            # that selected that candidate at index k must still match. Only
            # later decisions may diverge.
            boundary = first_altered_positions[0] if first_altered_positions else len(obj_run.evaluation_order)
            inclusive = min(len(order), boundary + 1) if first_altered_positions else len(order)
            row["i2_decisions_identical_until_altered_observed"] = obj_run.evaluation_order[:inclusive] == order[:inclusive]

            # Invariant 3: metamorphic prefix-equivalence across combined outcome alterations.
            combined = {cid: {"seconds": 1.0, "grams": 0.5, "realized_cost_s": 19.0, "feasible": False} for cid in unprotected}
            meta_run = run_adapter(engine_id, problem, trial_budget=trial_budget, outcome_mutations=combined)
            row["i3_metamorphic_prefix_identical"] = meta_run.evaluation_order[:k] == order[:k]
            first_altered_positions = [
                idx for idx, cid in enumerate(meta_run.evaluation_order) if cid in set(unprotected)
            ]
            boundary = first_altered_positions[0] if first_altered_positions else len(meta_run.evaluation_order)
            inclusive = min(len(order), boundary + 1) if first_altered_positions else len(order)
            row["i3_decisions_identical_until_altered_observed"] = meta_run.evaluation_order[:inclusive] == order[:inclusive]

            # Invariant 6: pre-existing confirmation records cannot influence development.
            confirmation_service = create_service(problem, trial_budget=trial_budget, expense_budget_s=1e6)
            for cid in candidate_ids[:3]:
                confirmation_service.evaluate(cid)
            confirm_run = run_adapter(engine_id, problem, trial_budget=trial_budget)
            row["i6_confirmation_isolated"] = confirm_run.evaluation_order == order

            adapter_results[f"{family}:{seed}"] = row

        ok_flags = [
            value
            for row in adapter_results.values()
            for key, value in row.items()
            if key.startswith(("i1_", "i2_", "i3_", "i6_"))
        ]
        per_adapter[engine_id] = {
            "problems": adapter_results,
            "all_behavioral_invariants_ok": all(ok_flags) and all(r["trace_verified"] for r in adapter_results.values()),
        }

    # Invariant 7: post-hoc reconstruction cannot mutate prior decisions/ledger.
    recon = check_reconstruction_immutability()

    invariants = {
        "I1_hidden_future_costs": all(row["i1_cost_prefix_identical"] for a in per_adapter.values() for row in a["problems"].values()),
        "I2_hidden_objective_values": all(row["i2_objective_prefix_identical"] and row["i2_decisions_identical_until_altered_observed"] for a in per_adapter.values() for row in a["problems"].values()),
        "I3_metamorphic_prefix_equivalence": all(row["i3_metamorphic_prefix_identical"] and row["i3_decisions_identical_until_altered_observed"] for a in per_adapter.values() for row in a["problems"].values()),
        "I4_generation_cannot_query_hidden": structural["ok"],
        "I5_no_complete_outcome_array_access": structural["ok"],
        "I6_confirmation_isolated_from_development": all(row["i6_confirmation_isolated"] for a in per_adapter.values() for row in a["problems"].values()),
        "I7_reconstruction_cannot_mutate": recon["ok"],
    }
    report = {
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "trial_budget": trial_budget,
        "problems": [f"{f}:{s}" for f, s in problems],
        "adapter_count": len(per_adapter),
        "structural_isolation": structural,
        "reconstruction_immutability": recon,
        "per_adapter": per_adapter,
        "invariants": invariants,
        "all_invariants_ok": all(invariants.values()),
        "duration_s": round(time.perf_counter() - started, 2),
    }
    REPORT.write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
    print(json.dumps({"all_invariants_ok": report["all_invariants_ok"], "invariants": invariants,
                      "adapter_count": report["adapter_count"], "duration_s": report["duration_s"]}, indent=2))
    return report


def check_reconstruction_immutability() -> dict[str, Any]:
    """Invariant 7: reconstruction consumes frozen copies and cannot mutate state."""
    import dataclasses

    problem = Problem("separable", 0)
    service = create_service(problem, trial_budget=3, expense_budget_s=1e6)
    ids = [row["candidate_id"] for row in service.available_candidates()[:3]]
    for cid in ids:
        service.evaluate(cid)
    before = service.ledger()
    # Post-hoc metric reconstruction on copies.
    ledger_copy = service.ledger()
    total_seconds = sum(row["seconds"] for row in ledger_copy)
    mean_cost = sum(row["realized_cost_s"] for row in ledger_copy) / len(ledger_copy)
    reconstruction = {"total_seconds": total_seconds, "mean_realized_cost_s": mean_cost, "count": len(ledger_copy)}
    # Mutating a returned copy must not affect the service (copies are defensive dicts).
    ledger_copy[0]["seconds"] = -1.0
    after = service.ledger()
    copy_isolated = before == after
    # White-box check: internal entries are frozen dataclass instances.
    internal = service._state()["ledger"]
    entries_are_frozen_dataclasses = bool(internal) and all(dataclasses.is_dataclass(e) for e in internal)
    frozen_mutation_blocked = False
    try:
        internal[0].seconds = -1.0  # type: ignore[misc]
    except dataclasses.FrozenInstanceError:
        frozen_mutation_blocked = True
    # Re-running reconstruction after all mutation attempts: service state unchanged.
    final = service.ledger()
    return {
        "ok": bool(copy_isolated and entries_are_frozen_dataclasses and frozen_mutation_blocked and final == before),
        "copy_mutation_did_not_affect_service": copy_isolated,
        "ledger_entries_are_frozen_dataclasses": entries_are_frozen_dataclasses,
        "frozen_dataclass_mutation_blocked": frozen_mutation_blocked,
        "service_state_unchanged_after_reconstruction": final == before,
        "reconstruction_output": reconstruction,
    }


def main() -> int:
    report = run_isolation_campaign()
    return 0 if report["all_invariants_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
