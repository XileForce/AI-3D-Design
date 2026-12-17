"""Measure a clean frozen checkout without importing the current optimizer."""

import argparse
import json
import subprocess
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

REVISION = "7f9213402ca1c98dddb3d78a9ceb285eb34ec211"


def measure(seed):
    from benchmarks.track7e1.problems import BUDGETS, FAMILIES, Problem
    from studio.optimizer.router import run_adaptive_hybrid
    from studio.optimizer.space import propose_candidates

    rows = []
    for family in FAMILIES:
        problem = Problem(family, seed)
        domain = {problem.key(cfg): problem.score(cfg) for cfg in problem.domain()}
        exact = min((values[0] for values in domain.values() if all(values[3:])), default=None)
        proposals = propose_candidates(problem.base, problem.brief, problem.features)["proposals"]
        for budget in BUDGETS:
            from threading import Event

            cancel = Event()
            calls = []

            def evaluate(cfg):
                time_s, grams, cost, feasible, verified = domain[problem.key(cfg)]
                calls.append(cost)
                if family == "cancel":
                    cancel.set()
                return {
                    "verified": feasible and verified,
                    "stats": {"prediction_seconds": time_s, "filament_grams": grams, "plate_count": 1},
                    "eval_seconds": cost,
                    "applied_settings": {"ok": True, "mismatches": [], "missing": []} if verified else None,
                    "toolpath_inspection": {
                        "support_extrusion_segments": int(cfg["supports"]),
                        "ironing_extrusion_segments": int(problem.key(cfg)[5] != "no ironing"),
                    },
                }

            result = run_adaptive_hybrid(proposals, evaluate, brief=problem.brief, features=problem.features,
                                         objective="fastest", max_trials=budget, max_seconds=900,
                                         enable_history=False, persist_history=False, cancel_event=cancel)
            selection = result.get("selected")
            time_s = domain[problem.key(result["registry"][selection["fingerprint"]])][0] if selection else None
            rows.append([family, seed, budget, len(calls), (time_s - exact) / exact if time_s is not None and exact else None])
    return rows


def main():
    from benchmarks.track7e1.problems import FINAL_SEEDS
    from studio.optimizer import router

    parser = argparse.ArgumentParser()
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    checkout = args.checkout.resolve()
    if (not Path(router.__file__).resolve().is_relative_to(checkout)
            or subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=checkout, text=True).strip() != REVISION
            or subprocess.check_output(["git", "status", "--porcelain"], cwd=checkout, text=True).strip()):
        raise SystemExit("Run from a clean frozen checkout at " + REVISION)
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        rows = [row for batch in pool.map(measure, FINAL_SEEDS) for row in batch]
    args.output.write_text(json.dumps({"revision": REVISION, "rows": rows}), encoding="utf-8")
    print(f"{len(rows)} frozen runs, {sum(row[3] > row[2] for row in rows)} exceeded requested budget")


if __name__ == "__main__":
    main()
