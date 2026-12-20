"""Correctness campaigns: memory lifecycle, feasibility, fallback, budgets."""
from __future__ import annotations

import gc
import json
import os
import time
import tracemalloc
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import psutil

from benchmarks.track7e1.problems import FAMILIES
from benchmarks.track7e2.problems import Problem
from benchmarks.track8c3.adapters.base import ADAPTER_REGISTRY, run_adapter
from benchmarks.track8c3.evaluation_service import (
    BudgetExhausted,
    create_service,
    live_service_count,
    reset_service_counters,
)
from studio.evidence.invariants import check_budget_ledger_reconciliation

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "reports"


def _rss() -> int:
    return int(psutil.Process(os.getpid()).memory_info().rss)


def run_memory_campaign() -> dict[str, Any]:
    reset_service_counters()
    proc_peak = _rss()
    tracemalloc.start()
    scenarios = {}

    def measure(name: str, iterations: int, fn) -> dict[str, Any]:
        gc.collect()
        rss_before = _rss()
        traced_before = tracemalloc.get_traced_memory()[0]
        live_before = live_service_count()
        t0 = time.perf_counter()
        fn(iterations)
        gc.collect()
        rss_after = _rss()
        traced_after, traced_peak = tracemalloc.get_traced_memory()
        return {
            "iterations": iterations,
            "live_before": live_before,
            "live_after": live_service_count(),
            "rss_before": rss_before,
            "rss_after": rss_after,
            "rss_growth_bytes": rss_after - rss_before,
            "traced_growth_bytes": traced_after - traced_before,
            "traced_peak_bytes": traced_peak,
            "duration_s": round(time.perf_counter() - t0, 3),
        }

    def success(n: int) -> None:
        for i in range(n):
            service = create_service(Problem("separable", i % 8), trial_budget=2, expense_budget_s=1e6)
            service.evaluate(service.available_candidates()[0]["candidate_id"])
            service.close()

    def infeasible(n: int) -> None:
        for i in range(n):
            service = create_service(Problem("none_feasible", i % 4), trial_budget=2, expense_budget_s=1e6)
            service.evaluate(service.available_candidates()[0]["candidate_id"])
            service.close()

    def early_stop(n: int) -> None:
        for i in range(n):
            run_adapter("AMS_EXPERIMENTAL", Problem("baseline_optimal", i % 4), trial_budget=8)

    def budget_exhaust(n: int) -> None:
        for i in range(n):
            service = create_service(Problem("separable", 0), trial_budget=1, expense_budget_s=1e6)
            cid = service.available_candidates()[0]["candidate_id"]
            service.evaluate(cid)
            try:
                service.evaluate(cid)
            except BudgetExhausted:
                pass
            service.close()

    def algorithm_exception(n: int) -> None:
        import benchmarks.track8c3.adapters.base as base
        import benchmarks.track8c3.adapters.hybrid as hybrid
        original = hybrid.run_controlled

        def boom(service, context, trial_budget, collector):
            service.evaluate(service.available_candidates()[0]["candidate_id"])
            raise RuntimeError("injected algorithm exception")

        hybrid.run_controlled = boom
        base._IMPORTED_RUNNERS.pop("HYBRID_CURRENT", None)
        try:
            for _ in range(n):
                run_adapter("HYBRID_CURRENT", Problem("separable", 0), trial_budget=3)
        finally:
            hybrid.run_controlled = original
            base._IMPORTED_RUNNERS.pop("HYBRID_CURRENT", None)

    def cancelled(n: int) -> None:
        for _ in range(n):
            service = create_service(Problem("separable", 0), trial_budget=4, expense_budget_s=1e6)
            service.evaluate(service.available_candidates()[0]["candidate_id"])
            service.cancel()
            try:
                service.evaluate(service.available_candidates()[1]["candidate_id"])
            except BudgetExhausted:
                pass
            service.close()

    def nested(n: int) -> None:
        for i in range(n):
            outer = create_service(Problem("separable", 0), trial_budget=2, expense_budget_s=1e6)
            inner = create_service(Problem("mixed", 1), trial_budget=2, expense_budget_s=1e6)
            inner.evaluate(inner.available_candidates()[0]["candidate_id"])
            outer.evaluate(outer.available_candidates()[0]["candidate_id"])
            inner.close()
            outer.close()

    def concurrent(n: int) -> None:
        def one(i: int) -> None:
            service = create_service(Problem("separable", i % 8), trial_budget=1, expense_budget_s=1e6)
            service.evaluate(service.available_candidates()[0]["candidate_id"])
            service.close()
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(one, range(n)))

    before_repair_note = {
        "source": "reproduced on revision e79835a60842f4d822355e3b65ecd187f3689b99 before repair",
        "retained_after_drop": True,
        "measured_growth_mb_after_250_services": 190.281,
        "sealed_registrations_after_drop": 250,
    }

    for iterations in (100, 1000, 5000):
        scenarios[f"success_{iterations}"] = measure(f"success_{iterations}", iterations, success)
    scenarios["infeasible_1000"] = measure("infeasible_1000", 1000, infeasible)
    scenarios["early_stop_100"] = measure("early_stop_100", 100, early_stop)
    scenarios["budget_exhaustion_1000"] = measure("budget_exhaustion_1000", 1000, budget_exhaust)
    scenarios["algorithm_exception_200"] = measure("algorithm_exception_200", 200, algorithm_exception)
    scenarios["cancelled_1000"] = measure("cancelled_1000", 1000, cancelled)
    scenarios["nested_500"] = measure("nested_500", 500, nested)
    scenarios["concurrent_1000"] = measure("concurrent_1000", 1000, concurrent)

    live_final = live_service_count()
    growth_5000 = scenarios["success_5000"]["rss_growth_bytes"]
    report = {
        "before_repair": before_repair_note,
        "after_repair": scenarios,
        "live_service_count_final": live_final,
        "abandoned_registrations": live_final,
        "bounded_after_warmup": abs(scenarios["success_5000"]["rss_after"] - scenarios["success_1000"]["rss_after"]) < 25_000_000,
        "no_linear_growth": growth_5000 < 40_000_000,
        "peak_rss_bytes": max(proc_peak, _rss()),
        "acceptance": {
            "no_accumulating_abandoned_services": live_final == 0,
            "bounded_retained_memory_after_warmup": abs(scenarios["success_5000"]["rss_after"] - scenarios["success_1000"]["rss_after"]) < 25_000_000,
            "cleanup_after_exceptions": scenarios["algorithm_exception_200"]["live_after"] == 0,
        },
    }
    (REPORTS / "track8c3b_memory_before_after.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def run_feasibility_campaign() -> dict[str, Any]:
    cases = []
    invalid = 0
    engines = list(ADAPTER_REGISTRY)

    def record(case: str, engine: str, problem: Problem, **kwargs) -> None:
        nonlocal invalid
        result = run_adapter(engine, problem, **kwargs)
        selected_feasible = None
        if result.selected_candidate_id is not None:
            # Independent eligibility from a fresh service evaluation of the selected id.
            service = create_service(problem, trial_budget=max(8, kwargs.get("trial_budget", 8)), expense_budget_s=kwargs.get("expense_budget_s", 1e6))
            try:
                observed = service.evaluate(result.selected_candidate_id)
                selected_feasible = bool(observed["feasible"] and observed["verified"])
            except Exception:
                selected_feasible = False
            service.close()
            if not selected_feasible:
                invalid += 1
        cases.append({
            "case": case,
            "engine_id": engine,
            "selected_candidate_id": result.selected_candidate_id,
            "selection_status": result.selection_status,
            "selected_feasible": selected_feasible,
            "trace_verified": result.trace_verified,
            "fallback_used": result.fallback_used,
            "error": result.error,
        })

    for engine in engines:
        record("completely_infeasible_domain", engine, Problem("none_feasible", 0), trial_budget=8)
        record("sparse_feasible_region", engine, Problem("narrow", 0), trial_budget=8)
        record("infeasible_baseline_feasible_alternative", engine, Problem("ironing", 0), trial_budget=8)
        record("feasible_baseline_infeasible_faster", engine, Problem("quality", 0), trial_budget=8)
        record("zero_remaining_evaluation_budget", engine, Problem("separable", 0), trial_budget=0)
        record("insufficient_expense_budget", engine, Problem("separable", 0), trial_budget=8, expense_budget_s=0.01)

    # one feasible configuration: narrow family still has a small feasible set; also evaluate missing_evidence
    for engine in engines:
        record("no_verified_candidates", engine, Problem("missing_evidence", 0), trial_budget=8)

    report = {
        "cases": cases,
        "invalid_manufacturing_selections": invalid,
        "engine_count": len(engines),
        "acceptance_zero_invalid": invalid == 0,
    }
    (REPORTS / "track8c3b_feasibility_validation.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def run_budget_consistency() -> dict[str, Any]:
    positive = {
        "budget_id": "budget-control-1",
        "expense_budgets_s": [10.0, 20.0],
        "max_budget_s": 20.0,
        "cost_ledger": [{"cost_s": 2.0, "cumulative_spent_s": 2.0}, {"cost_s": 3.0, "cumulative_spent_s": 5.0}],
        "overrun_classified": False,
        "overrun_policy": "first_eval_allowed",
    }
    cases = []

    def check(name: str, payload: dict[str, Any], expect_ok: bool) -> None:
        ok, message = check_budget_ledger_reconciliation(payload)
        cases.append({"case": name, "ok": ok, "message": message, "expected_ok": expect_ok, "passed": ok is expect_ok})

    check("positive", dict(positive), True)
    mutated = dict(positive)
    mutated["expense_budgets_s"] = [1.0]
    check("registered_budget_changed_alone", mutated, False)
    mutated = dict(positive)
    mutated["max_budget_s"] = 1.0
    check("applicable_budget_changed_alone", mutated, False)
    mutated = dict(positive)
    mutated["expense_budgets_s"] = [1.0]
    mutated["max_budget_s"] = 1.0
    mutated["cost_ledger"] = [{"cost_s": 2.0, "cumulative_spent_s": 2.0}, {"cost_s": 3.0, "cumulative_spent_s": 5.0}]
    check("both_changed", mutated, False)
    mutated = dict(positive)
    mutated["budget_id"] = ""
    check("missing_budget_id", mutated, False)
    mutated = dict(positive)
    mutated["registered_budget_ids"] = ["other-budget"]
    check("unknown_budget_id", mutated, False)
    mutated = dict(positive)
    mutated["cost_ledger"] = [{"cost_s": 25.0, "cumulative_spent_s": 25.0}]
    check("budget_overrun", mutated, False)
    mutated = dict(positive)
    mutated["cost_ledger"] = [{"cost_s": 2.0, "cumulative_spent_s": 9.0}]
    check("incorrect_cumulative_spending", mutated, False)

    original_b6 = {
        "budget_id": "budget-control-1",
        "expense_budgets_s": [1.0],
        "max_budget_s": 20.0,
        "overrun_policy": "first_eval_allowed",
        "overrun_classified": False,
        "cost_ledger": [{"cost_s": 2.0, "cumulative_spent_s": 2.0}, {"cost_s": 3.0, "cumulative_spent_s": 5.0}],
    }
    check("original_b6_without_extra_fields", original_b6, False)

    report = {
        "cases": cases,
        "all_passed": all(row["passed"] for row in cases),
        "original_b6_rejected_without_fixture_sync": next(row["passed"] for row in cases if row["case"] == "original_b6_without_extra_fields"),
    }
    (REPORTS / "track8c3b_budget_consistency.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> int:
    memory = run_memory_campaign()
    feasibility = run_feasibility_campaign()
    budget = run_budget_consistency()
    print(json.dumps({
        "memory_ok": memory["acceptance"]["no_accumulating_abandoned_services"],
        "feasibility_invalid": feasibility["invalid_manufacturing_selections"],
        "budget_ok": budget["all_passed"],
    }, indent=2))
    return 0 if memory["acceptance"]["no_accumulating_abandoned_services"] and feasibility["acceptance_zero_invalid"] and budget["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
