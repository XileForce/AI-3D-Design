"""Checkpointed Track 8C.3C campaign runner with isolated campaign identity."""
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
from benchmarks.track8c3c.economics import break_even_quantity, repeated_manufacturing, single_build_economics, summarize_jobs
from benchmarks.track8c3c.populations import POPULATION_SPECS, diversity_report, make_problem, seeds_for
from benchmarks.track8c3b.populations import meaningful_identity

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "reports" / "track8c3c"
WORK = ROOT / "benchmarks" / "track8c3c" / "work"
PROGRESS = ROOT / "reports" / "track8c3c_progress.json"

PRIMARY_BUDGET = 8
FIXED_BUDGETS = (1, 2, 3, 4, 5, 6, 8, 10, 12, 18, 32)
EXPENSE_BUDGETS = (5.0, 15.0, 30.0, 60.0, 120.0, 300.0)
QUANTITIES = (1, 5, 10, 25, 100)

PRIMARY_ENGINES = (
    "TRACK6C_BASELINE",
    "HYBRID_CURRENT",
    "PAIRWISE",
    "HIERARCHICAL_PAIRWISE",
    "COST_AWARE_HIERARCHICAL_PAIRWISE",
    "GEOMETRY_WEIGHTED_MAXIMIN",
    "MAXIMIN",
    "AMS_EXPERIMENTAL",
    "AMS_ADAPTIVE",
    "MOSAIC_EXPERIMENTAL",
    "MOSAIC_ADAPTIVE",
    "MOSAIC_RANDOM_EXPERT",
    "MOSAIC_DETERMINISTIC_PORTFOLIO",
    "SEQUENTIAL_REFINEMENT",
    "EXTRA_TREES_STYLE_SMBO",
    "RANDOM_FEASIBLE",
    "APMS_AUTOMATIC",
    "APMS_STANDARD",
)


def _sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha_json(payload: Any) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def source_fingerprint() -> str:
    paths = [
        ROOT / "studio" / "optimizer" / "mosaic.py",
        ROOT / "studio" / "optimizer" / "ams.py",
        ROOT / "studio" / "optimizer" / "challengers_8c.py",
        ROOT / "studio" / "optimizer" / "provenance.py",
        ROOT / "benchmarks" / "track8c3" / "adapters" / "base.py",
        ROOT / "benchmarks" / "track8c3" / "evaluation_service.py",
        ROOT / "benchmarks" / "track8c3c" / "campaign.py",
        ROOT / "benchmarks" / "track8c3c" / "populations.py",
        ROOT / "benchmarks" / "track8c3c" / "economics.py",
    ]
    digest = hashlib.sha256()
    for path in paths:
        digest.update(path.read_bytes())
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


def independent_regret(selected_seconds, baseline_seconds, oracle_seconds, selected_feasible):
    if oracle_seconds is None:
        return None
    if not selected_feasible or selected_seconds is None:
        return 1.0
    denom = max(1e-9, abs(baseline_seconds - oracle_seconds) if baseline_seconds != oracle_seconds else max(abs(baseline_seconds), 1.0))
    return max(0.0, float(selected_seconds) - float(oracle_seconds)) / denom


def independent_retention(selected_seconds, baseline_seconds, oracle_seconds, selected_feasible, baseline_feasible):
    if oracle_seconds is None:
        return None
    opportunity = (baseline_seconds - oracle_seconds) if baseline_feasible else None
    if opportunity is None or opportunity <= 1e-9:
        return 1.0 if selected_feasible else 0.0
    if not selected_feasible or selected_seconds is None:
        return 0.0
    retained = (baseline_seconds - selected_seconds) / opportunity
    return float(max(0.0, min(1.0, retained)))


def oracle_for(problem) -> dict[str, Any]:
    best = None
    feasible = 0
    baseline = problem.score(problem.baseline)
    for cfg in problem.domain():
        seconds, grams, cost, ok, verified = problem.score(cfg)
        if ok and verified:
            feasible += 1
            if best is None or seconds < best:
                best = float(seconds)
    inferred = ((problem.features or {}).get("inferred") or {})
    return {
        "oracle_seconds": best,
        "feasible_count": feasible,
        "baseline_seconds": float(baseline[0]),
        "baseline_grams": float(baseline[1]),
        "baseline_feasible": bool(baseline[3] and baseline[4]),
        "baseline_prep_s": 1.0,
        "footprint_mm2": inferred.get("footprint_mm2"),
        "domain_size": None,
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
    problem_fp = _sha_json({"identity": identity, "oracle_seconds": oracle["oracle_seconds"], "domain": sealed.domain_size})
    rows = []
    hybrid_evals = None
    ordered_engines = list(engines)
    if "HYBRID_CURRENT" in ordered_engines:
        ordered_engines = ["HYBRID_CURRENT"] + [e for e in ordered_engines if e != "HYBRID_CURRENT"]
    qty = int(quantity or getattr(problem.brief, "expected_production_quantity", 1) or 1)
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
                quantity=qty,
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
        evaluated_outcomes = {}
        if result is not None:
            for cid in result.evaluation_order:
                outcome = sealed.outcomes[cid]
                evaluated_outcomes[cid] = {
                    "seconds": float(outcome["seconds"]),
                    "grams": float(outcome["grams"]),
                    "feasible": bool(outcome["feasible"]),
                    "verified": bool(outcome["verified"]),
                    "realized_cost_s": float(outcome["realized_cost_s"]),
                }
            if result.selected_candidate_id is not None:
                outcome = sealed.outcomes[result.selected_candidate_id]
                selected_seconds = float(outcome["seconds"])
                selected_grams = float(outcome["grams"])
                selected_feasible = bool(outcome["feasible"] and outcome["verified"])
        regret = independent_regret(selected_seconds, oracle["baseline_seconds"], oracle["oracle_seconds"], selected_feasible)
        retention = independent_retention(
            selected_seconds, oracle["baseline_seconds"], oracle["oracle_seconds"],
            selected_feasible, oracle["baseline_feasible"],
        )
        expense_s = None if result is None else result.summary.get("realized_expense_s")
        econ = single_build_economics(
            baseline_seconds=oracle["baseline_seconds"],
            selected_seconds=selected_seconds,
            baseline_feasible=oracle["baseline_feasible"],
            selected_feasible=selected_feasible,
            baseline_prep_s=float(oracle["baseline_prep_s"]),
            optimized_prep_s=float(expense_s or 0.0) + float(elapsed),
            evaluation_s=float(expense_s or 0.0),
            search_overhead_s=float(elapsed),
            shared_baseline_eval_s=float(oracle["baseline_prep_s"]),
        )
        repeated = repeated_manufacturing(
            quantity=qty,
            baseline_seconds=oracle["baseline_seconds"],
            selected_seconds=selected_seconds,
            baseline_feasible=oracle["baseline_feasible"],
            selected_feasible=selected_feasible,
            baseline_prep_s=float(oracle["baseline_prep_s"]),
            optimized_prep_s=float(expense_s or 0.0) + float(elapsed),
            footprint_mm2=oracle.get("footprint_mm2"),
            baseline_grams=oracle.get("baseline_grams"),
            selected_grams=selected_grams,
        )
        rows.append({
            "engine_id": engine_id,
            "trial_budget": trial_budget,
            "expense_budget_s": expense,
            "eval_count": None if result is None else result.eval_count,
            "evaluation_order": None if result is None else result.evaluation_order,
            "evaluated_outcomes": evaluated_outcomes,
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
            "realized_expense_s": expense_s,
            "algorithm_overhead_s": round(elapsed, 6),
            "gross_manufacturing_savings_s": econ["gross_manufacturing_savings_s"],
            "net_elapsed_benefit_s": econ["net_elapsed_benefit_s"],
            "incremental_preparation_expense_s": econ["incremental_preparation_expense_s"],
            "economically_unjustified": econ["economically_unjustified"],
            "infeasible_baseline_recovery": econ["infeasible_baseline_recovery"],
            "repeated": repeated,
            "break_even_quantity": break_even_quantity(
                baseline_seconds=oracle["baseline_seconds"] if oracle["baseline_feasible"] else None,
                selected_seconds=selected_seconds if selected_feasible else None,
                incremental_prep_s=float(econ["incremental_preparation_expense_s"] or 0.0),
                footprint_mm2=oracle.get("footprint_mm2"),
            ),
            "trace_verified": None if result is None else result.trace_verified,
            "stopping_reason": None if result is None else result.stopping_reason,
            "error": error,
        })
    return {
        "job_id": job["job_id"],
        "campaign_id": job["campaign_id"],
        "split": split,
        "kind": kind,
        "family": family,
        "seed": seed,
        "identity": identity,
        "problem_fingerprint": problem_fp,
        "source_fingerprint": job["source_fingerprint"],
        "protocol_fingerprint": job["protocol_fingerprint"],
        "engine_set_fingerprint": job["engine_set_fingerprint"],
        "registered_engines": list(engines),
        "oracle": {k: v for k, v in oracle.items()},
        "quantity": qty,
        "checkpoint_compatible": True,
        "rows": rows,
    }


def _jobs_for(campaign_id: str, split: str, *, kind: str, engines: tuple[str, ...], budget: int,
              expense_budget_s: float = 1.0e6, matched_to_hybrid: bool = False,
              quantity: int | None = None, families: tuple[str, ...] | None = None,
              limit_per_family: int | None = None, protocol_fingerprint: str,
              source_fp: str) -> list[dict[str, Any]]:
    jobs = []
    seeds = seeds_for(split)
    if limit_per_family is not None:
        seeds = seeds[:limit_per_family]
    engine_fp = _sha_json(list(engines))
    for family in (families or FAMILIES):
        for seed in seeds:
            job_id = f"{campaign_id}:{family}:{seed}:b{budget}:e{expense_budget_s}:q{quantity}:m{int(matched_to_hybrid)}"
            jobs.append({
                "job_id": job_id,
                "campaign_id": campaign_id,
                "split": split,
                "kind": kind,
                "family": family,
                "seed": seed,
                "engines": list(engines),
                "budget": budget,
                "expense_budget_s": expense_budget_s,
                "matched_to_hybrid": matched_to_hybrid,
                "quantity": quantity,
                "protocol_fingerprint": protocol_fingerprint,
                "source_fingerprint": source_fp,
                "engine_set_fingerprint": engine_fp,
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


def checkpoint_compatible(payload: dict[str, Any], job: dict[str, Any]) -> bool:
    if payload.get("job_id") != job["job_id"]:
        return False
    if payload.get("campaign_id") != job["campaign_id"]:
        return False
    if payload.get("source_fingerprint") != job["source_fingerprint"]:
        return False
    if payload.get("protocol_fingerprint") != job["protocol_fingerprint"]:
        return False
    if payload.get("engine_set_fingerprint") != job["engine_set_fingerprint"]:
        return False
    if payload.get("quantity") != int(job.get("quantity") or payload.get("quantity") or 1) and job.get("quantity") is not None:
        return False
    if set(payload.get("registered_engines") or []) != set(job["engines"]):
        return False
    if not payload.get("problem_fingerprint"):
        return False
    rows = payload.get("rows") or []
    if len(rows) != len(job["engines"]):
        return False
    return True


def run_jobs(campaign_id: str, jobs: list[dict[str, Any]], *, workers: int | None = None,
             phase: str = "campaign") -> list[dict[str, Any]]:
    workers = workers or max(1, min(3, (os.cpu_count() or 2) - 1))
    pending = []
    completed = []
    reused = 0
    rejected = 0
    for job in jobs:
        path = _shard_path(campaign_id, job["job_id"])
        if path.exists():
            try:
                payload = _read_shard(path)
                if checkpoint_compatible(payload, job):
                    completed.append(payload)
                    reused += 1
                    continue
                rejected += 1
            except (OSError, json.JSONDecodeError):
                rejected += 1
        pending.append(job)
    started = time.perf_counter()
    failed = 0
    write_json(PROGRESS, {
        "current_phase": phase,
        "campaign_identity": campaign_id,
        "expected_instances": len(jobs),
        "completed_instances": len(completed),
        "reused_checkpoints": reused,
        "rejected_checkpoints": rejected,
        "pending_evaluations": len(pending),
        "failed_evaluations": 0,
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
                        "campaign_id": campaign_id,
                        "split": job["split"],
                        "kind": job["kind"],
                        "family": job["family"],
                        "seed": job["seed"],
                        "error": f"{type(exc).__name__}: {exc}",
                        "traceback": traceback.format_exc(),
                        "rows": [],
                        "registered_engines": job["engines"],
                        "source_fingerprint": job["source_fingerprint"],
                        "protocol_fingerprint": job["protocol_fingerprint"],
                        "engine_set_fingerprint": job["engine_set_fingerprint"],
                        "checkpoint_compatible": False,
                    }
                _write_shard(_shard_path(campaign_id, job["job_id"]), payload)
                completed.append(payload)
                done += 1
                if done % 25 == 0 or done == len(pending):
                    elapsed = time.perf_counter() - started
                    rate = done / elapsed if elapsed else 0.0
                    remaining = (len(pending) - done) / rate if rate else None
                    write_json(PROGRESS, {
                        "current_phase": phase,
                        "campaign_identity": campaign_id,
                        "expected_instances": len(jobs),
                        "completed_instances": len(completed),
                        "failed_evaluations": failed,
                        "pending_evaluations": len(pending) - done,
                        "runtime_s": round(elapsed, 3),
                        "throughput_instances_per_s": round(rate, 4),
                        "estimated_remaining_s": None if remaining is None else round(remaining, 1),
                    })
    return completed


def _summarize(values: list[float]) -> dict[str, float | None]:
    if not values:
        return {"n": 0, "mean": None, "median": None, "p90": None, "p95": None, "worst": None}
    ordered = sorted(values)
    n = len(ordered)
    def q(p):
        idx = min(n - 1, max(0, int(round((n - 1) * p))))
        return ordered[idx]
    return {
        "n": n,
        "mean": sum(ordered) / n,
        "median": ordered[n // 2] if n % 2 else 0.5 * (ordered[n // 2 - 1] + ordered[n // 2]),
        "p90": q(0.90),
        "p95": q(0.95),
        "worst": ordered[-1],
    }


def aggregate_campaign(instances: list[dict[str, Any]]) -> dict[str, Any]:
    by_engine: dict[str, dict[str, list]] = {}
    invalid = 0
    missing = 0
    hard = 0
    econ_rows: dict[str, list] = {}
    for instance in instances:
        oracle = instance.get("oracle") or {}
        if instance.get("error") and not instance.get("rows"):
            missing += 1
        for row in instance.get("rows") or []:
            engine = row["engine_id"]
            bucket = by_engine.setdefault(engine, {
                "regret": [], "retention": [], "evals": [], "expense": [], "overhead": [],
                "gross": [], "net": [], "feasible_selected": 0, "n": 0, "missing": 0, "invalid": 0,
                "positive_net": 0, "unjustified": 0,
            })
            bucket["n"] += 1
            if row.get("selected_feasible"):
                bucket["feasible_selected"] += 1
            if row.get("selected_candidate_id") and not row.get("selected_feasible"):
                bucket["invalid"] += 1
                invalid += 1
                hard += 1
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
            if row.get("gross_manufacturing_savings_s") is not None:
                bucket["gross"].append(float(row["gross_manufacturing_savings_s"]))
            if row.get("net_elapsed_benefit_s") is not None:
                bucket["net"].append(float(row["net_elapsed_benefit_s"]))
                if float(row["net_elapsed_benefit_s"]) > 0:
                    bucket["positive_net"] += 1
            if row.get("economically_unjustified"):
                bucket["unjustified"] += 1
            econ_rows.setdefault(engine, []).append({
                "gross_manufacturing_savings_s": row.get("gross_manufacturing_savings_s"),
                "net_elapsed_benefit_s": row.get("net_elapsed_benefit_s"),
                "incremental_preparation_expense_s": row.get("incremental_preparation_expense_s"),
                "economically_unjustified": row.get("economically_unjustified"),
                "infeasible_baseline_recovery": row.get("infeasible_baseline_recovery"),
            })
    summary = {}
    for engine, bucket in by_engine.items():
        summary[engine] = {
            "n": bucket["n"],
            "regret": _summarize(bucket["regret"]),
            "opportunity_retention": _summarize(bucket["retention"]),
            "evaluations": _summarize(bucket["evals"]),
            "expense_s": _summarize(bucket["expense"]),
            "overhead_s": _summarize(bucket["overhead"]),
            "gross_benefit_s": _summarize(bucket["gross"]),
            "net_benefit_s": _summarize(bucket["net"]),
            "invalid_selections": bucket["invalid"],
            "missing": bucket["missing"],
            "eligible_selection_rate": None if not bucket["n"] else round(bucket["feasible_selected"] / bucket["n"], 6),
            "positive_net_jobs": bucket["positive_net"],
            "positive_net_fraction": None if not bucket["n"] else round(bucket["positive_net"] / bucket["n"], 6),
            "economically_unjustified_fraction": None if not bucket["n"] else round(bucket["unjustified"] / bucket["n"], 6),
            "economics": summarize_jobs(econ_rows.get(engine) or []),
        }
    identities = [(instance.get("identity") or {}).get("input") for instance in instances]
    return {
        "instances": len(instances),
        "unique_inputs": len({item for item in identities if item}),
        "invalid_feasible_selections": invalid,
        "hard_constraint_violations": hard,
        "unexplained_missing_cases": missing,
        "engines": summary,
    }


def archive_campaign(campaign_id: str, instances: list[dict[str, Any]]) -> dict[str, Any]:
    folder = WORK / campaign_id
    folder.mkdir(parents=True, exist_ok=True)
    archive = folder / "instances.jsonl.gz"
    with gzip.open(archive, "wt", encoding="utf-8") as handle:
        for row in instances:
            handle.write(json.dumps(row, default=str) + "\n")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    manifest = {
        "campaign_id": campaign_id,
        "instances": len(instances),
        "archive": str(archive.relative_to(ROOT)).replace("\\", "/"),
        "sha256": digest,
        "bytes": archive.stat().st_size,
    }
    write_json(folder / "archive_manifest.json", manifest)
    return manifest


def campaign_report_dir(campaign_id: str) -> Path:
    return REPORTS / campaign_id


def run_campaign(*, campaign_id: str, split: str, kind: str, budget: int,
                 engines: tuple[str, ...] | None = None, expense: float = 1.0e6,
                 quantity: int | None = None, matched_hybrid: bool = False,
                 limit_per_family: int | None = None, workers: int | None = None,
                 protocol_fingerprint: str = "unfrozen") -> dict[str, Any]:
    engines = engines or PRIMARY_ENGINES
    source_fp = source_fingerprint()
    jobs = _jobs_for(
        campaign_id, split, kind=kind, engines=tuple(engines), budget=budget,
        expense_budget_s=expense, matched_to_hybrid=matched_hybrid, quantity=quantity,
        limit_per_family=limit_per_family, protocol_fingerprint=protocol_fingerprint,
        source_fp=source_fp,
    )
    instances = run_jobs(campaign_id, jobs, workers=workers, phase=campaign_id)
    report = aggregate_campaign(instances)
    report.update({
        "campaign_id": campaign_id,
        "split": split,
        "kind": kind,
        "budget": budget,
        "expense_budget_s": expense,
        "quantity": quantity,
        "expected_population": len(jobs),
        "actual_population": len(instances),
        "engine_set_fingerprint": _sha_json(list(engines)),
        "protocol_fingerprint": protocol_fingerprint,
        "source_fingerprint": source_fp,
        "executed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "engines_registered": list(engines),
    })
    out_dir = campaign_report_dir(campaign_id)
    write_json(out_dir / "summary.json", report)
    archive = archive_campaign(campaign_id, instances)
    report["archive"] = archive
    write_json(out_dir / "summary.json", report)
    return report


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--campaign-id", required=True)
    parser.add_argument("--split", required=True, choices=sorted(POPULATION_SPECS))
    parser.add_argument("--kind", default="interaction")
    parser.add_argument("--budget", type=int, default=PRIMARY_BUDGET)
    parser.add_argument("--workers", type=int, default=None)
    parser.add_argument("--limit-per-family", type=int, default=None)
    parser.add_argument("--matched-hybrid", action="store_true")
    parser.add_argument("--expense", type=float, default=1.0e6)
    parser.add_argument("--quantity", type=int, default=None)
    parser.add_argument("--protocol-fingerprint", default="unfrozen")
    args = parser.parse_args()
    report = run_campaign(
        campaign_id=args.campaign_id,
        split=args.split,
        kind=args.kind,
        budget=args.budget,
        expense=args.expense,
        quantity=args.quantity,
        matched_hybrid=args.matched_hybrid,
        limit_per_family=args.limit_per_family,
        workers=args.workers,
        protocol_fingerprint=args.protocol_fingerprint,
    )
    print(json.dumps({"campaign_id": report["campaign_id"], "instances": report["instances"],
                      "invalid": report["invalid_feasible_selections"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
