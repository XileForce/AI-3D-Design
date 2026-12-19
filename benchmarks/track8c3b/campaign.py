"""Checkpointed Track 8C.3B experimental campaign runner."""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from benchmarks.track7e1.problems import FAMILIES
from benchmarks.track8c3.adapters.base import ENGINE_IDS, run_adapter
from benchmarks.track8c3.evaluation_service import build_sealed_problem
from benchmarks.track8c3b.metrics import normalized_regret, opportunity_retained, summarize
from benchmarks.track8c3b.populations import POPULATION_SPECS, make_problem, meaningful_identity, seeds_for

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "reports"
WORK = ROOT / "benchmarks" / "track8c3b" / "work"
PROGRESS = REPORTS / "track8c3b_progress.json"

PRIMARY_BUDGET = 8
FIXED_BUDGETS = (1, 2, 3, 4, 5, 6, 8, 10, 12, 18, 32)
EXPENSE_BUDGETS = (5.0, 15.0, 30.0, 60.0, 120.0, 300.0)
QUANTITIES = (1, 5, 10, 25, 100)


def _sha_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")
    last_error = None
    for _ in range(8):
        try:
            tmp.replace(path)
            return
        except PermissionError as exc:
            last_error = exc
            time.sleep(0.05)
    if last_error is not None:
        raise last_error


def write_progress(payload: dict[str, Any]) -> None:
    write_json(PROGRESS, payload)


def oracle_for(problem) -> dict[str, Any]:
    best = None
    best_key = None
    feasible = 0
    baseline = problem.score(problem.baseline)
    for cfg in problem.domain():
        seconds, grams, cost, ok, verified = problem.score(cfg)
        if ok and verified:
            feasible += 1
            if best is None or seconds < best:
                best = float(seconds)
                best_key = problem.key(cfg)
    return {
        "oracle_seconds": best,
        "feasible_count": feasible,
        "baseline_seconds": float(baseline[0]),
        "baseline_feasible": bool(baseline[3] and baseline[4]),
        "domain_size": None,
        "best_key": best_key,
    }


def evaluate_instance(job: dict[str, Any]) -> dict[str, Any]:
    family = job["family"]
    seed = job["seed"]
    split = job["split"]
    kind = job["kind"]
    engines = job["engines"]
    budget = int(job["budget"])
    expense = float(job.get("expense_budget_s") or 1.0e6)
    quantity = job.get("quantity")
    problem = make_problem(family, seed, kind=kind, split=split)
    if quantity is not None:
        from dataclasses import replace
        problem.brief = replace(problem.brief, expected_production_quantity=int(quantity), print_quantity=int(quantity))
    identity = meaningful_identity(problem)
    oracle = oracle_for(problem)
    sealed = build_sealed_problem(problem)
    oracle["domain_size"] = sealed.domain_size
    rows = []
    hybrid_evals = None
    ordered_engines = list(engines)
    if "HYBRID_CURRENT" in ordered_engines:
        ordered_engines = ["HYBRID_CURRENT"] + [e for e in ordered_engines if e != "HYBRID_CURRENT"]
    for engine_id in ordered_engines:
        trial_budget = budget
        if job.get("matched_to_hybrid") and engine_id != "HYBRID_CURRENT" and hybrid_evals is not None:
            trial_budget = max(0, int(hybrid_evals))
        t0 = time.perf_counter()
        try:
            result = run_adapter(
                engine_id,
                problem,
                trial_budget=trial_budget,
                expense_budget_s=expense,
                sealed=sealed,
                quantity=quantity,
            )
            error = result.error
        except Exception as exc:
            result = None
            error = f"{type(exc).__name__}: {exc}"
        elapsed = time.perf_counter() - t0
        if engine_id == "HYBRID_CURRENT" and result is not None:
            hybrid_evals = result.eval_count
        selected_seconds = None
        selected_feasible = False
        selected_grams = None
        if result is not None and result.selected_candidate_id is not None:
            # Reconstruct selected outcome from sealed hidden table via a closed-over score
            # of the matching candidate config. The campaign records independent eligibility.
            for row in sealed.candidates:
                if row["candidate_id"] == result.selected_candidate_id:
                    outcome = sealed.outcomes[row["candidate_id"]]
                    selected_seconds = float(outcome["seconds"])
                    selected_grams = float(outcome["grams"])
                    selected_feasible = bool(outcome["feasible"] and outcome["verified"])
                    break
        regret = normalized_regret(
            selected_seconds, oracle["baseline_seconds"], oracle["oracle_seconds"], selected_feasible,
        )
        retention = opportunity_retained(
            selected_seconds, oracle["baseline_seconds"], oracle["oracle_seconds"],
            selected_feasible, oracle["baseline_feasible"],
        )
        rows.append({
            "engine_id": engine_id,
            "trial_budget": trial_budget,
            "expense_budget_s": expense,
            "eval_count": None if result is None else result.eval_count,
            "evaluation_order": None if result is None else result.evaluation_order,
            "selected_candidate_id": None if result is None else result.selected_candidate_id,
            "native_selected_candidate_id": None if result is None else result.native_selected_candidate_id,
            "best_observed_candidate_id": None if result is None else result.best_observed_candidate_id,
            "fallback_used": None if result is None else result.fallback_used,
            "selection_status": None if result is None else result.selection_status,
            "selection_source": None if result is None else result.selection_source,
            "selected_seconds": selected_seconds,
            "selected_grams": selected_grams,
            "selected_feasible": selected_feasible,
            "normalized_regret": regret,
            "opportunity_retention": retention,
            "realized_expense_s": None if result is None else result.summary.get("realized_expense_s"),
            "algorithm_overhead_s": round(elapsed, 6),
            "trace_verified": None if result is None else result.trace_verified,
            "stopping_reason": None if result is None else result.stopping_reason,
            "error": error,
        })
    return {
        "job_id": job["job_id"],
        "split": split,
        "kind": kind,
        "family": family,
        "seed": seed,
        "identity": identity,
        "oracle": {k: v for k, v in oracle.items() if k != "best_key"},
        "quantity": int(getattr(problem.brief, "expected_production_quantity", 1) or 1),
        "rows": rows,
    }


def _jobs_for(split: str, *, kind: str, engines: tuple[str, ...], budget: int,
              expense_budget_s: float = 1.0e6, matched_to_hybrid: bool = False,
              quantity: int | None = None, families: tuple[str, ...] | None = None,
              limit_per_family: int | None = None) -> list[dict[str, Any]]:
    jobs = []
    seeds = seeds_for(split)
    if limit_per_family is not None:
        seeds = seeds[:limit_per_family]
    for family in (families or FAMILIES):
        for seed in seeds:
            job_id = f"{split}:{kind}:{family}:{seed}:b{budget}:e{expense_budget_s}:q{quantity}:m{int(matched_to_hybrid)}"
            jobs.append({
                "job_id": job_id,
                "split": split,
                "kind": kind,
                "family": family,
                "seed": seed,
                "engines": list(engines),
                "budget": budget,
                "expense_budget_s": expense_budget_s,
                "matched_to_hybrid": matched_to_hybrid,
                "quantity": quantity,
            })
    return jobs


def _shard_path(campaign_id: str, job_id: str) -> Path:
    digest = hashlib.sha256(job_id.encode("utf-8")).hexdigest()[:16]
    return WORK / campaign_id / f"{digest}.json.gz"


def _write_shard(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as handle:
        json.dump(payload, handle, default=str)
    tmp.replace(path)


def _read_shard(path: Path) -> dict[str, Any]:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return json.load(handle)


def run_jobs(campaign_id: str, jobs: list[dict[str, Any]], *, workers: int | None = None,
             phase: str = "campaign") -> list[dict[str, Any]]:
    workers = workers or max(1, min(3, (os.cpu_count() or 2) - 1))
    pending = []
    completed = []
    for job in jobs:
        path = _shard_path(campaign_id, job["job_id"])
        if path.exists():
            try:
                completed.append(_read_shard(path))
                continue
            except (OSError, json.JSONDecodeError):
                pass
        pending.append(job)
    started = time.perf_counter()
    failed = 0
    write_progress({
        "current_phase": phase,
        "campaign_identity": campaign_id,
        "expected_instances": len(jobs),
        "completed_instances": len(completed),
        "expected_comparisons": len(jobs) * len(jobs[0]["engines"]) if jobs else 0,
        "completed_comparisons": len(completed) * (len(jobs[0]["engines"]) if jobs else 0),
        "failed_evaluations": 0,
        "pending_evaluations": len(pending),
        "runtime_s": 0.0,
        "throughput_instances_per_s": 0.0,
        "estimated_remaining_s": None,
        "current_memory": None,
        "peak_memory": None,
        "last_verified_checkpoint": str(WORK / campaign_id),
        "blocking_dependency": None,
    })
    if pending:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(evaluate_instance, job): job for job in pending}
            done = 0
            for future in as_completed(futures):
                job = futures[future]
                try:
                    payload = future.result()
                except Exception as exc:
                    failed += 1
                    payload = {
                        "job_id": job["job_id"],
                        "split": job["split"],
                        "kind": job["kind"],
                        "family": job["family"],
                        "seed": job["seed"],
                        "error": f"{type(exc).__name__}: {exc}",
                        "traceback": traceback.format_exc(),
                        "rows": [],
                    }
                _write_shard(_shard_path(campaign_id, job["job_id"]), payload)
                completed.append(payload)
                done += 1
                elapsed = time.perf_counter() - started
                rate = done / elapsed if elapsed else 0.0
                remaining = (len(pending) - done) / rate if rate else None
                if done % 25 == 0 or done == len(pending):
                    write_progress({
                        "current_phase": phase,
                        "campaign_identity": campaign_id,
                        "expected_instances": len(jobs),
                        "completed_instances": len(completed),
                        "expected_comparisons": len(jobs) * len(job["engines"]),
                        "completed_comparisons": sum(len(row.get("rows") or []) for row in completed),
                        "failed_evaluations": failed,
                        "pending_evaluations": len(pending) - done,
                        "runtime_s": round(elapsed, 3),
                        "throughput_instances_per_s": round(rate, 4),
                        "estimated_remaining_s": None if remaining is None else round(remaining, 1),
                        "last_verified_checkpoint": str(_shard_path(campaign_id, job["job_id"])),
                        "blocking_dependency": None,
                    })
    return completed


def aggregate_campaign(instances: list[dict[str, Any]]) -> dict[str, Any]:
    by_engine: dict[str, dict[str, list]] = {}
    invalid = 0
    missing = 0
    hard = 0
    for instance in instances:
        oracle = instance.get("oracle") or {}
        for row in instance.get("rows") or []:
            engine = row["engine_id"]
            bucket = by_engine.setdefault(engine, {
                "regret": [], "retention": [], "evals": [], "expense": [], "overhead": [],
                "benefit": [], "feasible_selected": 0, "n": 0, "missing": 0, "invalid": 0,
            })
            bucket["n"] += 1
            if row.get("selected_feasible"):
                bucket["feasible_selected"] += 1
            if row.get("selected_candidate_id") and not row.get("selected_feasible"):
                bucket["invalid"] += 1
                invalid += 1
                hard += 1
            if row.get("selection_status") == "FEASIBLE_CONFIGURATION_SELECTED" and not row.get("selected_feasible"):
                bucket["invalid"] += 1
            if row.get("normalized_regret") is None and oracle.get("oracle_seconds") is not None:
                missing += 1
                bucket["missing"] += 1
            if row.get("normalized_regret") is not None:
                bucket["regret"].append(float(row["normalized_regret"]))
            if row.get("opportunity_retention") is not None:
                bucket["retention"].append(float(row["opportunity_retention"]))
            if row.get("eval_count") is not None:
                bucket["evals"].append(float(row["eval_count"]))
            if row.get("realized_expense_s") is not None:
                bucket["expense"].append(float(row["realized_expense_s"]))
            if row.get("algorithm_overhead_s") is not None:
                bucket["overhead"].append(float(row["algorithm_overhead_s"]))
            baseline = oracle.get("baseline_seconds")
            selected = row.get("selected_seconds")
            if baseline is not None and selected is not None and row.get("selected_feasible"):
                bucket["benefit"].append(float(baseline) - float(selected))
            elif oracle.get("oracle_seconds") is not None:
                bucket["benefit"].append(0.0)
    summary = {}
    for engine, bucket in by_engine.items():
        summary[engine] = {
            "n": bucket["n"],
            "regret": summarize(bucket["regret"]),
            "opportunity_retention": summarize(bucket["retention"]),
            "evaluations": summarize(bucket["evals"]),
            "expense_s": summarize(bucket["expense"]),
            "overhead_s": summarize(bucket["overhead"]),
            "net_benefit_s": summarize(bucket["benefit"]),
            "invalid_selections": bucket["invalid"],
            "missing": bucket["missing"],
            "eligible_selection_rate": None if not bucket["n"] else round(bucket["feasible_selected"] / bucket["n"], 6),
        }
    return {
        "instances": len(instances),
        "invalid_feasible_selections": invalid,
        "hard_constraint_violations": hard,
        "unexplained_missing_cases": missing,
        "engines": summary,
    }


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", required=True, choices=sorted(POPULATION_SPECS))
    parser.add_argument("--kind", default="enriched")
    parser.add_argument("--budget", type=int, default=PRIMARY_BUDGET)
    parser.add_argument("--campaign-id", default=None)
    parser.add_argument("--workers", type=int, default=None)
    parser.add_argument("--limit-per-family", type=int, default=None)
    parser.add_argument("--matched-hybrid", action="store_true")
    parser.add_argument("--expense", type=float, default=1.0e6)
    parser.add_argument("--quantity", type=int, default=None)
    args = parser.parse_args()
    engines = tuple(ENGINE_IDS)
    campaign_id = args.campaign_id or f"{args.split}-{args.kind}-b{args.budget}"
    jobs = _jobs_for(
        args.split, kind=args.kind, engines=engines, budget=args.budget,
        expense_budget_s=args.expense, matched_to_hybrid=args.matched_hybrid,
        quantity=args.quantity, limit_per_family=args.limit_per_family,
    )
    instances = run_jobs(campaign_id, jobs, workers=args.workers, phase=args.split)
    report = aggregate_campaign(instances)
    report["campaign_id"] = campaign_id
    report["split"] = args.split
    report["kind"] = args.kind
    report["budget"] = args.budget
    write_json(REPORTS / f"track8c3b_{args.split}.json", report)
    print(json.dumps({"campaign_id": campaign_id, "instances": report["instances"],
                      "invalid": report["invalid_feasible_selections"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
