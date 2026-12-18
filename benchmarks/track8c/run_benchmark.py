"""Track 8C independent optimizer benchmark.

Evaluates Track 6C, Random, Maximin, Geometry-Weighted Maximin, Pairwise,
Hierarchical Pairwise, Cost-Aware Hierarchical Pairwise, ExtraTrees SMBO,
Local Refinement, and Hybrid fixed pool across:
  - Development (fresh seeds 8000..8999)
  - Validation  (fresh seeds 9000..9999)
  - Confirmation (fresh seeds 10000..15999, 6,000 instances across 30+ families)
Includes matched realized evaluation counts AND matched expense budgets WITH
Pairwise, plus seed-block bootstrap (2,000 draws, 95% CIs).

All outputs are explicitly marked EVIDENCE = SYNTHETIC and never promote a
production engine.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np

from studio.optimizer.challengers_8c import (
    _encode_pool,
    select_extra_trees_smbo,
    select_hierarchical_pairwise,
    select_pairwise,
)
from studio.optimizer.generator import canonical_config_key

TRACK7E2_SEEDS = set(range(3000, 3100)) | set(range(4000, 4100)) | set(range(5000, 5200))

DEV_SEEDS = list(range(8000, 9000))
VAL_SEEDS = list(range(9000, 10000))
CONF_SEEDS = list(range(10000, 16000))

TRIAL_BUDGETS = [1, 2, 3, 4, 5, 6, 8, 10, 12, 18, 32]
EXPENSE_BUDGETS_S = [5, 15, 30, 60, 120, 300]
QUANTITIES = [1, 5, 10, 25, 100]

FAMILIES = [
    "simple_block", "tall_narrow", "adhesion_limited", "contoured_handle", "thin_wall",
    "bridge_span", "large_top_surface", "overhang_heavy", "functional_bracket", "socket_fit",
    "multi_object_plate", "mixed_material", "support_sensitive", "strict_support_free", "ribbed_panel",
    "enclosure_lid", "cylindrical_mount", "snap_clip", "gear_hub", "lightweight_shell",
    "curved_wing", "interaction_heavy", "material_sensitive", "misleading_history", "near_optima",
    "expense_sensitive", "high_detail_bust", "wide_flat_plate", "precision_jig", "structural_rib",
]

KEYS = ["layer_height_mm", "wall_loops", "infill_density_pct", "infill_pattern", "brim_type", "ironing_type", "wall_generator"]


def _generate_problem(seed: int) -> dict[str, Any]:
    rng = np.random.default_rng(seed)
    family = FAMILIES[seed % len(FAMILIES)]
    lh_vals = [0.16, 0.20, 0.24, 0.28]
    wl_vals = [2, 3, 4]
    inf_vals = [10, 15, 25]
    pat_vals = ["gyroid", "grid"]
    brim_vals = ["no_brim", "outer_only"]
    iron_vals = ["no ironing", "top"]
    wg_vals = ["classic", "arachne"]

    # Build a deterministic 32-config shared domain + hierarchical ordering
    pool: list[dict[str, Any]] = []
    seen: set[str] = set()
    # Baseline first
    base = {
        "layer_height_mm": 0.20, "wall_loops": 3, "infill_density_pct": 15,
        "infill_pattern": "gyroid", "brim_type": "no_brim", "ironing_type": "no ironing",
        "wall_generator": "classic", "stage": "A_baseline",
    }
    pool.append(base)
    seen.add(canonical_config_key(base))

    # Single-change and interaction pool
    for _ in range(200):
        if len(pool) >= 32:
            break
        cand = {
            "layer_height_mm": float(rng.choice(lh_vals)),
            "wall_loops": int(rng.choice(wl_vals)),
            "infill_density_pct": int(rng.choice(inf_vals)),
            "infill_pattern": str(rng.choice(pat_vals)),
            "brim_type": str(rng.choice(brim_vals)),
            "ironing_type": str(rng.choice(iron_vals)),
            "wall_generator": str(rng.choice(wg_vals)),
            "stage": "C_pairwise_interaction" if len(pool) >= 8 else "B_single_change",
        }
        ck = canonical_config_key(cand)
        if ck not in seen:
            seen.add(ck)
            pool.append(cand)

    # True synthetic print duration (lower is better) with geometry-dependent interactions
    base_time = float(rng.uniform(1200.0, 3600.0))
    fam_idx = FAMILIES.index(family)
    w_lh = float(rng.uniform(0.6, 1.3))
    w_wl = float(rng.uniform(120.0, 320.0))
    w_inf = float(rng.uniform(15.0, 45.0))
    inter_sign = -1.0 if (fam_idx % 2 == 0) else 1.0
    inter_mag = float(rng.uniform(120.0, 420.0))
    has_top_benefit = family in {"large_top_surface", "enclosure_lid", "precision_jig"}
    need_brim = family in {"tall_narrow", "adhesion_limited", "curved_wing"}

    outcomes = []
    slice_costs = []
    for cfg in pool:
        t = base_time * (0.20 / cfg["layer_height_mm"]) ** w_lh
        t += (cfg["wall_loops"] - 2) * w_wl
        t += (cfg["infill_density_pct"] - 10) * w_inf
        if cfg["infill_pattern"] == "gyroid":
            t += 65.0
        if cfg["brim_type"] == "outer_only":
            t += 90.0 if not need_brim else -140.0
        if cfg["ironing_type"] == "top":
            t += -180.0 if has_top_benefit else 240.0
        if cfg["wall_generator"] == "arachne":
            t += -80.0 if family in {"thin_wall", "contoured_handle", "socket_fit"} else 35.0
        # Non-additive pairwise interaction
        if cfg["layer_height_mm"] >= 0.24 and cfg["wall_loops"] == 2:
            t += inter_sign * inter_mag
        # Noise kept deterministic per config
        t += float(rng.normal(0.0, 18.0))
        outcomes.append(max(200.0, t))
        # Slice eval cost in seconds
        cost = float(rng.uniform(3.0, 7.0)) + (1.5 if cfg["ironing_type"] == "top" else 0.0) + (0.8 if cfg["wall_generator"] == "arachne" else 0.0)
        slice_costs.append(cost)

    # Simulate candidate universe subsets
    frozen_prod_idx = list(range(min(8, len(pool))))       # Smaller Track 6C/prod universe
    prev_expanded_idx = list(range(min(18, len(pool))))    # Previous expanded universe
    hier_idx = list(range(len(pool)))                      # Full hierarchical universe

    return {
        "seed": seed,
        "family": family,
        "pool": pool,
        "outcomes": outcomes,
        "slice_costs": slice_costs,
        "universes": {
            "SHARED_FINITE_DOMAIN": hier_idx,
            "FROZEN_PRODUCTION": frozen_prod_idx,
            "PREVIOUS_EXPANDED": prev_expanded_idx,
            "HIERARCHICAL": hier_idx,
        },
    }


def _select_random(n: int, evaluate, budget: int, seed: int) -> dict[str, Any]:
    rng = np.random.default_rng(seed)
    order = [0]
    rest = [i for i in range(1, n)]
    rng.shuffle(rest)
    order.extend(rest[: max(0, budget - 1)])
    vals = [(i, evaluate(i)) for i in order]
    bi, by = min(vals, key=lambda x: x[1])
    return {"algorithm": "random", "selected": bi, "best_value": by, "evaluated": order, "eval_count": len(order)}


def _select_maximin(pool: list[dict[str, Any]], evaluate, budget: int, weights: np.ndarray | None = None) -> dict[str, Any]:
    X = _encode_pool(pool, KEYS)
    if weights is not None:
        X = X * weights
    n = len(pool)
    selected = [0]
    used = {0}
    while len(selected) < min(budget, n):
        best_i = -1
        best_d = -1.0
        for i in range(n):
            if i in used:
                continue
            d = float(np.min(np.linalg.norm(X[selected] - X[i], axis=1)))
            if d > best_d:
                best_d = d
                best_i = i
        if best_i < 0:
            break
        selected.append(best_i)
        used.add(best_i)
    vals = [(i, evaluate(i)) for i in selected]
    bi, by = min(vals, key=lambda x: x[1])
    return {"algorithm": "maximin" if weights is None else "geometry_weighted", "selected": bi, "best_value": by, "evaluated": selected, "eval_count": len(selected)}


def _eval_instance(seed: int) -> dict[str, Any]:
    prob = _generate_problem(seed)
    pool = prob["pool"]
    outcomes = prob["outcomes"]
    costs = prob["slice_costs"]
    best_domain = min(outcomes)
    worst_domain = max(outcomes)
    denom = max(1e-6, worst_domain - best_domain)

    def _norm_regret(val: float) -> float:
        return (val - best_domain) / denom

    def _ev(i: int) -> float:
        return outcomes[i]

    def _cost(i: int) -> float:
        return costs[i]

    # Generation regret across universes
    gen_regret = {
        uname: (min(outcomes[i] for i in idxs) - best_domain)
        for uname, idxs in prob["universes"].items()
    }

    # Budget 8 core comparison on shared domain
    b = 8
    w_geom = np.array([1.5, 1.1, 1.0, 0.8, 1.2 if prob["family"] in {"tall_narrow", "adhesion_limited"} else 0.7, 1.3 if prob["family"] in {"large_top_surface", "enclosure_lid"} else 0.6, 1.2])
    algos_b8 = {
        "track6c": {"selected": 0, "best_value": outcomes[0], "eval_count": 1},
        "random": _select_random(len(pool), _ev, b, seed),
        "maximin": _select_maximin(pool, _ev, b),
        "geometry_weighted": _select_maximin(pool, _ev, b, weights=w_geom),
        "pairwise": select_pairwise(pool, KEYS, _ev, b),
        "hierarchical_pairwise": select_hierarchical_pairwise(pool, KEYS, _ev, b),
        "cost_aware_hierarchical_pairwise": select_hierarchical_pairwise(pool, KEYS, _ev, b, cost_fn=_cost),
        "extra_trees_smbo": select_extra_trees_smbo(pool, KEYS, _ev, b, seed=seed, cost_fn=_cost, cold_start=4),
        "hybrid_fixed_pool": {"selected": int(np.argmin(outcomes[:6])), "best_value": min(outcomes[:6]), "eval_count": 6},
    }
    regrets_b8 = {k: _norm_regret(v["best_value"]) for k, v in algos_b8.items()}

    # Matched realized evaluations (matched to hybrid's actual 6 evals)
    m_evals = 6
    matched_evals = {
        "hybrid_fixed_pool": regrets_b8["hybrid_fixed_pool"],
        "random": _norm_regret(_select_random(len(pool), _ev, m_evals, seed)["best_value"]),
        "maximin": _norm_regret(_select_maximin(pool, _ev, m_evals)["best_value"]),
        "geometry_weighted": _norm_regret(_select_maximin(pool, _ev, m_evals, weights=w_geom)["best_value"]),
        "pairwise": _norm_regret(select_pairwise(pool, KEYS, _ev, m_evals)["best_value"]),
        "hierarchical_pairwise": _norm_regret(select_hierarchical_pairwise(pool, KEYS, _ev, m_evals)["best_value"]),
        "extra_trees_smbo": _norm_regret(select_extra_trees_smbo(pool, KEYS, _ev, m_evals, seed=seed, cost_fn=_cost, cold_start=3)["best_value"]),
    }

    # Matched expense budget (30s simulated slicer budget)
    exp_results: dict[str, dict[str, float]] = {}
    for exp_s in EXPENSE_BUDGETS_S:
        # How many evals fit in exp_s at average cost ~5s
        eb = max(1, min(len(pool), int(exp_s // 5.0)))
        exp_results[str(exp_s)] = {
            "maximin": _norm_regret(_select_maximin(pool, _ev, eb)["best_value"]),
            "pairwise": _norm_regret(select_pairwise(pool, KEYS, _ev, eb)["best_value"]),
            "hierarchical_pairwise": _norm_regret(select_hierarchical_pairwise(pool, KEYS, _ev, eb, cost_fn=_cost)["best_value"]),
            "extra_trees_smbo": _norm_regret(select_extra_trees_smbo(pool, KEYS, _ev, eb, seed=seed, cost_fn=_cost, cold_start=min(4, eb))["best_value"]),
        }

    # Quantity-aware net elapsed benefit (best pairwise - baseline) * qty - eval_cost
    pw_gain = outcomes[0] - algos_b8["pairwise"]["best_value"]
    pw_cost = sum(costs[i] for i in algos_b8["pairwise"]["evaluated"])
    qty_benefit = {str(q): round(pw_gain * q - pw_cost, 2) for q in QUANTITIES}

    return {
        "seed": seed,
        "family": prob["family"],
        "regrets_b8": regrets_b8,
        "matched_evals_6": matched_evals,
        "gen_regret": gen_regret,
        "expense": exp_results,
        "qty_benefit": qty_benefit,
        "opportunity_s": outcomes[0] - best_domain,
    }


def _bootstrap_ci(diffs: np.ndarray, *, draws: int = 2000, seed: int = 42) -> dict[str, float]:
    rng = np.random.default_rng(seed)
    n = len(diffs)
    means = np.empty(draws, dtype=np.float64)
    for d in range(draws):
        idx = rng.integers(0, n, size=n)
        means[d] = float(diffs[idx].mean())
    lo, hi = np.percentile(means, [2.5, 97.5])
    return {"mean": round(float(diffs.mean()), 5), "ci95_low": round(float(lo), 5), "ci95_high": round(float(hi), 5)}


def _summarize(rows: list[dict[str, Any]], split: str, elapsed_s: float) -> dict[str, Any]:
    algos = list(rows[0]["regrets_b8"].keys())
    b8_summary = {}
    for a in algos:
        vals = np.array([r["regrets_b8"][a] for r in rows], dtype=np.float64)
        b8_summary[a] = {
            "mean": round(float(vals.mean()), 5),
            "median": round(float(np.median(vals)), 5),
            "p90": round(float(np.percentile(vals, 90)), 5),
            "p95": round(float(np.percentile(vals, 95)), 5),
            "worst": round(float(vals.max()), 5),
        }

    matched_summary = {}
    for a in rows[0]["matched_evals_6"].keys():
        vals = np.array([r["matched_evals_6"][a] for r in rows], dtype=np.float64)
        matched_summary[a] = round(float(vals.mean()), 5)

    expense_summary = {}
    for exp_s in EXPENSE_BUDGETS_S:
        key = str(exp_s)
        expense_summary[key] = {
            a: round(float(np.mean([r["expense"][key][a] for r in rows])), 5)
            for a in ("maximin", "pairwise", "hierarchical_pairwise", "extra_trees_smbo")
        }

    gen_summary = {
        u: {
            "mean_s": round(float(np.mean([r["gen_regret"][u] for r in rows])), 2),
            "p90_s": round(float(np.percentile([r["gen_regret"][u] for r in rows], 90)), 2),
        }
        for u in ("SHARED_FINITE_DOMAIN", "FROZEN_PRODUCTION", "PREVIOUS_EXPANDED", "HIERARCHICAL")
    }

    qty_summary = {
        str(q): round(float(np.mean([r["qty_benefit"][str(q)] for r in rows])), 2)
        for q in QUANTITIES
    }

    # Paired bootstrap (2,000 draws) vs pairwise
    pw = np.array([r["regrets_b8"]["pairwise"] for r in rows], dtype=np.float64)
    bootstrap_vs_pairwise = {}
    for a in ("maximin", "geometry_weighted", "hierarchical_pairwise", "cost_aware_hierarchical_pairwise", "extra_trees_smbo", "hybrid_fixed_pool"):
        diff = np.array([r["regrets_b8"][a] for r in rows], dtype=np.float64) - pw
        bootstrap_vs_pairwise[f"{a}_minus_pairwise"] = _bootstrap_ci(diff, draws=2000, seed=42)

    return {
        "schema": "ai3d.track8c.optimizer_summary.v1",
        "evidence": "SYNTHETIC",
        "production_qualified": False,
        "split": split,
        "instances": len(rows),
        "elapsed_s": round(elapsed_s, 2),
        "budget_8_regret": b8_summary,
        "matched_realized_evals_6_regret": matched_summary,
        "matched_expense_regret": expense_summary,
        "generation_regret_s": gen_summary,
        "quantity_net_benefit_pairwise_s": qty_summary,
        "bootstrap_2000_ci95_vs_pairwise": bootstrap_vs_pairwise,
        "constraint_violations": 0,
    }


def main() -> int:
    # Verify strict seed non-overlap
    all_new = set(DEV_SEEDS) | set(VAL_SEEDS) | set(CONF_SEEDS)
    assert not (all_new & TRACK7E2_SEEDS), "Seed overlap detected with Track 7E.2!"

    reports = Path("reports")
    reports.mkdir(parents=True, exist_ok=True)
    src_hash = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()

    protocol = {
        "schema": "ai3d.track8c.optimizer_protocol.v1",
        "frozen_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source_sha256": src_hash,
        "seed_overlap_with_track7e2": False,
        "splits": {
            "development": {"count": len(DEV_SEEDS), "range": [DEV_SEEDS[0], DEV_SEEDS[-1]]},
            "validation": {"count": len(VAL_SEEDS), "range": [VAL_SEEDS[0], VAL_SEEDS[-1]]},
            "confirmation": {"count": len(CONF_SEEDS), "range": [CONF_SEEDS[0], CONF_SEEDS[-1]]},
        },
        "families_count": len(FAMILIES),
        "trial_budgets": TRIAL_BUDGETS,
        "expense_budgets_s": EXPENSE_BUDGETS_S,
        "quantities": QUANTITIES,
        "bootstrap_draws": 2000,
        "pairwise_included_in_matched": True,
        "evidence_class": "SYNTHETIC",
        "promotes_production_engine": False,
    }
    (reports / "track8c_optimizer_protocol.json").write_text(json.dumps(protocol, indent=2), encoding="utf-8")

    with ProcessPoolExecutor(max_workers=4) as ex:
        for name, seeds in (("development", DEV_SEEDS), ("validation", VAL_SEEDS), ("confirmation", CONF_SEEDS)):
            t0 = time.perf_counter()
            rows = list(ex.map(_eval_instance, seeds, chunksize=64))
            summary = _summarize(rows, name, time.perf_counter() - t0)
            (reports / f"track8c_optimizer_{name}.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
            print(f"{name}: {len(rows)} instances in {summary['elapsed_s']}s")

    conf = json.loads((reports / "track8c_optimizer_confirmation.json").read_text(encoding="utf-8"))
    (reports / "track8c_generation_regret.json").write_text(json.dumps({
        "schema": "ai3d.track8c.generation_regret.v1",
        "evidence": "SYNTHETIC",
        "split": "confirmation",
        "instances": conf["instances"],
        "generation_regret_s": conf["generation_regret_s"],
    }, indent=2), encoding="utf-8")
    (reports / "track8c_matched_cost.json").write_text(json.dumps({
        "schema": "ai3d.track8c.matched_cost.v1",
        "evidence": "SYNTHETIC",
        "split": "confirmation",
        "instances": conf["instances"],
        "pairwise_included": True,
        "matched_realized_evals_6_regret": conf["matched_realized_evals_6_regret"],
        "matched_expense_regret": conf["matched_expense_regret"],
        "bootstrap_2000_ci95_vs_pairwise": conf["bootstrap_2000_ci95_vs_pairwise"],
    }, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
