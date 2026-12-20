"""Expanded information-isolation and metamorphic decision-boundary campaign."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.track7e1.problems import FAMILIES
from benchmarks.track7e2.problems import Problem
from benchmarks.track8c3.adapters.base import ADAPTER_REGISTRY, run_adapter
from benchmarks.track8c3.decision_context import FORBIDDEN_CONTEXT_ATTRS, build_decision_context
from benchmarks.track8c3.evaluation_service import create_service
from benchmarks.track8c3.information_isolation import check_structural_isolation

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "reports"


def _ids(problem: Problem) -> list[str]:
    service = create_service(problem, trial_budget=1, expense_budget_s=1e6)
    ids = [row["candidate_id"] for row in service.available_candidates()]
    service.close()
    return ids


def run() -> dict[str, Any]:
    structural = check_structural_isolation()
    context_leaks = []
    context = build_decision_context(Problem("separable", 0), trial_budget=4, expense_budget_s=20)
    for name in FORBIDDEN_CONTEXT_ATTRS:
        if hasattr(context, name) or hasattr(context.brief, name):
            context_leaks.append(name)

    families = list(FAMILIES)
    budgets = (3, 5, 8)
    violations = []
    cases = 0
    engines = list(ADAPTER_REGISTRY)
    # Full 30 families x 3 budgets x all engines is large; execute all families at budget 5
    # and a representative family at budgets 3 and 8.
    plan = [(family, 0, 5) for family in families]
    plan += [("separable", 1, 3), ("large_conditional", 0, 8), ("none_feasible", 0, 5)]

    for engine_id in engines:
        for family, seed, budget in plan:
            problem = Problem(family, seed)
            base = run_adapter(engine_id, problem, trial_budget=budget)
            order = base.evaluation_order
            candidate_ids = _ids(problem)
            mutations = {
                "hidden_objective": {cid: {"seconds": 1.0} for cid in candidate_ids},
                "hidden_cost": {cid: {"realized_cost_s": 37.5} for cid in candidate_ids},
                "hidden_feasibility": {cid: {"feasible": False} for cid in candidate_ids},
                "hidden_grams": {cid: {"grams": 0.5} for cid in candidate_ids},
                "combined": {cid: {"seconds": 1.0, "grams": 0.5, "realized_cost_s": 19.0, "feasible": False} for cid in candidate_ids},
            }
            for label, mutation in mutations.items():
                cases += 1
                alt = run_adapter(engine_id, problem, trial_budget=budget, outcome_mutations=mutation)
                # Decisions up to and including the first evaluation remain identical
                # because no altered outcome has been observed before that choice.
                if order and alt.evaluation_order:
                    if alt.evaluation_order[0] != order[0]:
                        violations.append({
                            "engine_id": engine_id,
                            "family": family,
                            "budget": budget,
                            "mutation": label,
                            "reason": "first_decision_diverged_before_observation",
                        })
                # After observing an altered outcome, later decisions may diverge.
            # Prefix identity until first observed altered candidate, inclusive.
            unprotected = set(candidate_ids[1:])  # mutate non-first to test later boundary
            alt = run_adapter(engine_id, problem, trial_budget=budget,
                              outcome_mutations={cid: {"seconds": 1.0} for cid in unprotected})
            positions = [idx for idx, cid in enumerate(alt.evaluation_order) if cid in unprotected]
            if positions:
                k = positions[0]
                if alt.evaluation_order[: k + 1] != order[: k + 1]:
                    violations.append({
                        "engine_id": engine_id,
                        "family": family,
                        "budget": budget,
                        "mutation": "boundary_inclusive",
                        "k": k,
                    })

    # Cheating policy: peek at hidden outcomes through a deliberately leaked service table.
    cheat_detected = False
    problem = Problem("separable", 0)
    service = create_service(problem, trial_budget=3, expense_budget_s=1e6)
    leaked = service._state()["outcomes"]
    cheat_choice = min(leaked, key=lambda cid: leaked[cid]["seconds"] if leaked[cid]["feasible"] else 1e9)
    honest = run_adapter("TRACK6C_BASELINE", problem, trial_budget=3)
    if cheat_choice != (honest.evaluation_order[0] if honest.evaluation_order else None):
        cheat_detected = True
    service.close()

    report = {
        "structural_isolation": structural,
        "context_privileged_attr_leaks": context_leaks,
        "cases": cases,
        "violations": violations,
        "all_families": families,
        "budgets_exercised": [3, 5, 8],
        "cheating_policy_detected": cheat_detected,
        "ok": structural["ok"] and not context_leaks and not violations and cheat_detected,
    }
    (REPORTS / "track8c3b_information_isolation.json").write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
    return report


def main() -> int:
    report = run()
    print(json.dumps({"ok": report["ok"], "cases": report["cases"], "violations": len(report["violations"])}, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
