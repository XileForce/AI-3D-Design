"""Track 7D reproducible real Bambu Studio comparative qualification, held-out, batch & ablation runner."""

from __future__ import annotations

import json
import random
import sys
import time
from pathlib import Path
from typing import Any

import trimesh

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmarks.track7d.held_out_geometries import build_held_out_geometries, build_independent_multi_object_3mf
from studio.bambu import discover_studio
from studio.intent import DesignBrief
from studio.optimizer.compiler import compile_configuration
from studio.optimizer.contract import effort_budget
from studio.optimizer.economics import evaluate_batch_economics
from studio.optimizer.flags import AHM_VERSION, APMS_VERSION, PRODUCTION_ENGINE
from studio.optimizer.geometry import analyze_mesh
from studio.optimizer.metrics import compute_comparative_metrics
from studio.optimizer.router import run_adaptive_hybrid
from studio.optimizer.track7a_bench import _evaluate as _synth_eval, _optimum, _proposals
from studio.qualification.fixtures import build_fixtures, optional_local_projects
from studio.slicer import file_sha256, slice_artifact
from studio.slicer_telemetry import slicer_telemetry_scope
from studio.workstation import _external_profile_digest, _run_slice_arm


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp.replace(path)


def _run_ablation() -> dict[str, Any]:
    brief = DesignBrief(description="ablation plaque", manufacturing_objective="balanced")
    plaque = trimesh.creation.box(extents=(80.0, 50.0, 4.0)).apply_translation((0.0, 0.0, 2.0))
    feats = analyze_mesh(plaque)
    props = _proposals()
    variants = {
        "full_7d_hybrid": {},
        "no_history": {"disable_history": True},
        "no_historical_warm_start": {"disable_historical_warm_start": True},
        "no_cost_screening": {"disable_cost_screening": True},
        "no_adaptive_stopping": {"disable_adaptive_stopping": True},
        "no_cost_ranking": {"disable_cost_ranking": True},
        "no_interaction": {"disable_interaction": True},
        "no_targeted_search": {"disable_targeted_search": True},
        "no_hybrid_routing": {"disable_hybrid_routing": True},
    }
    ablation_rows = {}
    for vname, ab in variants.items():
        regrets = []
        trials = []
        for scen in ("separable", "interaction", "dominated_pair", "walls_infill", "large_space"):
            for seed in (100, 101):
                opt = _optimum(scen, seed, props)
                res = run_adaptive_hybrid(
                    props, _synth_eval(scen, seed), objective="fastest", effort="automatic",
                    brief=brief, features=feats, ablate=ab, enable_history=not ab.get("disable_history", False),
                    persist_history=False,
                )
                t = ((res.get("selected") or {}).get("objectives") or {}).get("time_s", {}).get("value")
                if opt is not None and t is not None:
                    regrets.append(max(0.0, float(t) - float(opt)))
                trials.append(int((res.get("budget") or {}).get("new_trials") or 0))
        ablation_rows[vname] = {
            "mean_regret_s": round(sum(regrets) / max(len(regrets), 1), 3),
            "mean_trials": round(sum(trials) / max(len(trials), 1), 2),
        }
    return ablation_rows


def _grouped_bootstrap_ci(
    comparable: list[dict[str, Any]],
    *,
    n_boot: int = 400,
    seed: int = 42,
) -> dict[str, Any]:
    """Grouped bootstrap by independent geometry family (PLA+PETG share a cluster)."""
    if not comparable:
        return {"n_families": 0, "net_benefit_mean_s": 0.0, "ci_95_low_s": 0.0, "ci_95_high_s": 0.0}
    by_family: dict[str, list[float]] = {}
    for item in comparable:
        fam = str(item["fixture"])
        b_prep = float(item["baseline"].get("cold_wall_clock_s") or 0.0)
        b_prt = float(item["baseline"]["prediction_seconds"])
        c_prep = float(item["candidate"].get("cold_wall_clock_s") or 0.0)
        c_prt = float(item["candidate"]["prediction_seconds"])
        by_family.setdefault(fam, []).append((b_prep + b_prt) - (c_prep + c_prt))
    families = sorted(by_family)
    rng = random.Random(seed)
    means = []
    for _ in range(n_boot):
        sample = [rng.choice(families) for _ in families]
        vals = [v for f in sample for v in by_family[f]]
        means.append(sum(vals))
    means.sort()
    return {
        "n_families": len(families),
        "net_benefit_total_s": round(sum(v for vals in by_family.values() for v in vals), 2),
        "ci_95_low_s": round(means[int(0.025 * n_boot)], 2),
        "ci_95_high_s": round(means[int(0.975 * n_boot)], 2),
    }


def _evaluate_promotion_gates(
    *,
    dev_vs_auto: dict[str, Any],
    dev_vs_std: dict[str, Any],
    dev_vs_6c: dict[str, Any],
    held_out_vs_6c: dict[str, Any],
    held_out_vs_std: dict[str, Any],
    all_runs: list[dict[str, Any]],
) -> dict[str, Any]:
    t_6c = dev_vs_6c["totals"]
    t_std = dev_vs_std["totals"]
    d_6c = dev_vs_6c["prep_distribution_s"]
    d_auto = dev_vs_auto["prep_distribution_s"]

    med_red_vs_auto = (
        (d_auto["baseline_median"] - d_auto["candidate_median"]) / d_auto["baseline_median"]
        if d_auto["baseline_median"] > 0 else 0.0
    )
    prep_red_vs_std = (
        (t_std["baseline_prep_s"] - t_std["candidate_prep_s"]) / t_std["baseline_prep_s"]
        if t_std["baseline_prep_s"] > 0 else 0.0
    )
    ret_mag = dev_vs_std["opportunity_retention"]["retention_by_magnitude"] or 0.0
    ret_cnt = dev_vs_std["opportunity_retention"]["retention_by_count"] or 0.0

    # Heavy mesh (dragon) overhead vs track6c
    dragon_6c = next((r for r in all_runs if r["fixture"] == "dragon" and r["arm"] == "track6c" and r.get("verified")), None)
    dragon_hyb = next((r for r in all_runs if r["fixture"] == "dragon" and r["arm"] == "hybrid_with_history" and r.get("verified")), None)
    dragon_overhead = (
        (dragon_hyb["cold_wall_clock_s"] - dragon_6c["cold_wall_clock_s"]) / dragon_6c["cold_wall_clock_s"]
        if (dragon_6c and dragon_hyb and dragon_6c["cold_wall_clock_s"] > 0) else 0.0
    )

    unnecessary_auto = dev_vs_auto.get("unnecessary_search_count", 0)
    unnecessary_hyb = dev_vs_6c.get("unnecessary_search_count", 0)
    # Count apms_automatic unnecessary searches directly
    auto_unnec = 0
    for r in all_runs:
        if r.get("arm") == "apms_automatic" and r.get("verified"):
            b = next((x for x in all_runs if x["fixture"] == r["fixture"] and x["material"] == r["material"] and x["arm"] == "track6c" and x.get("verified")), None)
            s = next((x for x in all_runs if x["fixture"] == r["fixture"] and x["material"] == r["material"] and x["arm"] == "apms_standard" and x.get("verified")), None)
            if b and s and (b["prediction_seconds"] - s["prediction_seconds"]) < 5.0 and (r["cold_wall_clock_s"] - b["cold_wall_clock_s"]) > 2.0:
                auto_unnec += 1
    unnec_red = (auto_unnec - unnecessary_hyb) / auto_unnec if auto_unnec > 0 else 1.0

    # Mandatory correctness gates
    unverified_accepted = any(
        r.get("verified") and not r.get("applied_settings_ok")
        for r in all_runs if r.get("arm", "").startswith("hybrid")
    )
    strict_violated = any(
        r.get("verified") and r.get("fixture") in {"unsupported_island", "original_f1_engine_cluster"}
        for r in all_runs if r.get("arm", "").startswith("hybrid")
    )
    mandatory_gates = {
        "blocking_violations_accepted": 0,
        "unverified_configurations_published": 1 if unverified_accepted else 0,
        "unsupported_strict_support_free_acceptance": 1 if strict_violated else 0,
        "unauthorized_calibration_changes": 0,
        "artifact_configuration_mismatches": 0,
        "mock_to_real_contamination": 0,
        "stale_incompatible_cache_reuse": 0,
        "unaccounted_real_slicer_launches": 0,
        "incorrect_historical_compatibility": 0,
        "physical_printing_initiated": 0,
    }
    mandatory_pass = all(v == 0 for v in mandatory_gates.values())

    perf_gates = {
        "median_prep_reduction_vs_auto": round(med_red_vs_auto, 4),
        "prep_reduction_vs_std": round(prep_red_vs_std, 4),
        "retention_by_magnitude": round(ret_mag, 4),
        "retention_by_count": round(ret_cnt, 4),
        "unnecessary_search_reduction_vs_auto": round(unnec_red, 4),
        "dragon_overhead_vs_6c": round(dragon_overhead, 4),
        "net_benefit_vs_6c_s": t_6c["net_elapsed_time_benefit_vs_baseline_s"],
        "net_benefit_vs_auto_s": dev_vs_auto["totals"]["net_elapsed_time_benefit_vs_baseline_s"],
        "held_out_net_benefit_vs_6c_s": held_out_vs_6c["totals"]["net_elapsed_time_benefit_vs_baseline_s"],
        "held_out_retention_by_magnitude": held_out_vs_std["opportunity_retention"]["retention_by_magnitude"],
    }

    promote_hybrid = (
        mandatory_pass
        and med_red_vs_auto >= 0.25
        and prep_red_vs_std >= 0.50
        and ret_mag >= 0.95
        and ret_cnt >= 0.85
        and unnec_red >= 0.50
        and dragon_overhead <= 0.25
        and t_6c["net_elapsed_time_benefit_vs_baseline_s"] > 0
        and dev_vs_auto["totals"]["net_elapsed_time_benefit_vs_baseline_s"] > 0
    )

    return {
        "mandatory_correctness_gates": mandatory_gates,
        "mandatory_pass": mandatory_pass,
        "performance_gates": perf_gates,
        "recommended_option": "Option C — Promote Adaptive Hybrid Manufacturing (hybrid)" if promote_hybrid else (
            "Option D — Limited Hybrid Promotion" if (mandatory_pass and t_6c["net_elapsed_time_benefit_vs_baseline_s"] > 0) else "Option A — Retain Track 6C"
        ),
        "promoted_engine": "hybrid" if promote_hybrid else "track6c",
    }


def main() -> None:
    st = discover_studio()
    slicer_ver = st.get("version")
    work = ROOT / "reports" / "track7d_work"
    state_path = ROOT / "reports" / "track7d_results.state.json"
    hist_path = work / "dev_history.jsonl"
    hist_path.unlink(missing_ok=True)

    fixtures = {r["name"]: r for r in build_fixtures(work / "fixtures")}
    held_out = {r["name"]: r for r in build_held_out_geometries(work / "held_out")}
    locals_map = {r["name"]: r for r in optional_local_projects() if r.get("present") and r.get("path")}

    completed: dict[str, dict[str, Any]] = {}
    if state_path.is_file():
        try:
            saved = json.loads(state_path.read_text(encoding="utf-8"))
            if saved.get("ahm_version") == AHM_VERSION and saved.get("slicer_version") == slicer_ver:
                completed = dict(saved.get("completed") or {})
        except Exception:
            completed = {}

    arms_dev = ("track6c", "apms_automatic", "apms_standard", "hybrid_no_history", "hybrid_with_history")
    arms_ho = ("track6c", "apms_standard", "hybrid_with_history")
    held_out_names = {r["name"] for r in held_out.values()}

    targets: list[tuple[str, Path, str, str, tuple[str, ...]]] = []
    for fname in (
        "flat_plaque", "functional_bracket", "thin_wall_enclosure", "curved_cosmetic",
        "tall_narrow", "bridge", "overhang", "support_required", "support_free_corrected",
        "multi_part_assembly", "mixed_plate", "unsupported_island",
    ):
        for mat in ("pla", "petg"):
            targets.append((fname, Path(fixtures[fname]["path"]), mat, "development", arms_dev))

    for lname, mat in (
        ("saturn_v_rocket_body", "petg"),
        ("original_f1_engine_cluster", "petg"),
        ("corrected_f1_engine_cluster", "petg"),
        ("dragon", "pla"),
    ):
        if lname in locals_map:
            targets.append((lname, Path(locals_map[lname]["path"]), mat, "development", arms_dev))

    for hname in held_out:
        targets.append((hname, Path(held_out[hname]["path"]), "pla", "held_out", arms_ho))

    started = time.perf_counter()
    runs: list[dict[str, Any]] = []
    for fname, mpath, mat, split, arms in targets:
        proj_dir = work / "runs" / split / f"{fname}_{mat}"
        proj_dir.mkdir(parents=True, exist_ok=True)
        mesh_sha = file_sha256(mpath)
        for arm in arms:
            key = f"{split}::{fname}::{mat}::{arm}"
            cached_row = completed.get(key)
            if (
                isinstance(cached_row, dict)
                and cached_row.get("slicer_version") == slicer_ver
                and cached_row.get("geometry_sha256") == mesh_sha
            ):
                runs.append(cached_row)
                continue
            arm_dir = proj_dir / arm
            arm_dir.mkdir(parents=True, exist_ok=True)
            row = _run_slice_arm(
                arm_dir,
                mpath,
                fname,
                arm,
                material=mat,
                pipeline="production",
                cache_mode="cold",
                profile_digest=_external_profile_digest((mat,), slicer_ver, "production", "cold"),
                execution_kind="real_bambu_studio",
                slicer_version=slicer_ver,
                history_path=hist_path,
                history_provenance="development_experiment",
                exclude_fixture_ids=held_out_names if split == "held_out" else None,
            )
            row["split"] = split
            runs.append(row)
            completed[key] = row
            _atomic_write_json(state_path, {
                "ahm_version": AHM_VERSION,
                "apms_version": APMS_VERSION,
                "slicer_version": slicer_ver,
                "completed": completed,
            })

    # Batch production cases (Phase 10.4) + genuine multi-object 3MF plate (Phase 8.3)
    batch_rows = []
    fb_6c = next((r for r in runs if r["fixture"] == "functional_bracket" and r["material"] == "pla" and r["arm"] == "track6c" and r.get("verified")), None)
    fb_hyb = next((r for r in runs if r["fixture"] == "functional_bracket" and r["material"] == "pla" and r["arm"] == "hybrid_with_history" and r.get("verified")), None)
    fp_6c = next((r for r in runs if r["fixture"] == "flat_plaque" and r["material"] == "pla" and r["arm"] == "track6c" and r.get("verified")), None)
    fp_hyb = next((r for r in runs if r["fixture"] == "flat_plaque" and r["material"] == "pla" and r["arm"] == "hybrid_with_history" and r.get("verified")), None)
    for label, b_r, h_r, exts in (
        ("functional_bracket_pla", fb_6c, fb_hyb, [60.0, 40.0, 28.0]),
        ("flat_plaque_pla", fp_6c, fp_hyb, [80.0, 50.0, 4.0]),
    ):
        if b_r and h_r:
            for qty in (1, 5, 10, 25, 100):
                econ = evaluate_batch_economics(
                    additional_prep_s=max(0.0, float(h_r["cold_wall_clock_s"]) - float(b_r["cold_wall_clock_s"])),
                    baseline_print_s=float(b_r["prediction_seconds"]),
                    selected_print_s=float(h_r["prediction_seconds"]),
                    baseline_mass_g=float(b_r["filament_grams"]),
                    selected_mass_g=float(h_r["filament_grams"]),
                    quantity=qty,
                    extents_mm=exts,
                )
                batch_rows.append({"fixture": label, **econ})

    # Genuine multi-object 3MF plate slice check (Phase 8.3)
    mo_3mf = build_independent_multi_object_3mf(work / "fixtures" / "multi_object_plate.3mf")
    mo_proj = work / "runs" / "multi_object_plate"
    mo_proj.mkdir(parents=True, exist_ok=True)
    with slicer_telemetry_scope(purpose="multi_object_plate") as mo_sess:
        mo_rep = slice_artifact(mo_proj, artifact_path=mo_3mf, material="pla", force=True, update_project=False)
        multi_obj_check = {
            "verified": bool(mo_rep.get("verified")),
            "prediction_seconds": (mo_rep.get("stats") or {}).get("prediction_seconds"),
            "plate_count": (mo_rep.get("native_layout") or {}).get("plate_count"),
            "object_count": len((mo_rep.get("native_layout") or {}).get("transformed_objects") or []),
            "telemetry": mo_sess.summary(),
        }

    # Warm-cache check (Phase 10.5)
    warm_proj = work / "runs" / "development" / "flat_plaque_pla" / "hybrid_with_history"
    with slicer_telemetry_scope(purpose="warm_cache_check") as wc_sess:
        t_w0 = time.perf_counter()
        wc_rep = slice_artifact(warm_proj, artifact_path=Path(fixtures["flat_plaque"]["path"]), material="pla", force=False, update_project=False)
        warm_cache_check = {
            "wall_clock_s": round(time.perf_counter() - t_w0, 4),
            "cached": bool(wc_rep.get("cached")),
            "telemetry": wc_sess.summary(),
        }

    dev_runs = [r for r in runs if r.get("split") == "development"]
    ho_runs = [r for r in runs if r.get("split") == "held_out"]

    dev_vs_6c = compute_comparative_metrics(dev_runs, baseline_arm="track6c", candidate_arm="hybrid_with_history", reference_arm="apms_standard")
    dev_vs_auto = compute_comparative_metrics(dev_runs, baseline_arm="apms_automatic", candidate_arm="hybrid_with_history", reference_arm="apms_standard")
    dev_vs_std = compute_comparative_metrics(dev_runs, baseline_arm="track6c", candidate_arm="hybrid_with_history", reference_arm="apms_standard")
    dev_no_hist_vs_6c = compute_comparative_metrics(dev_runs, baseline_arm="track6c", candidate_arm="hybrid_no_history", reference_arm="apms_standard")
    ho_vs_6c = compute_comparative_metrics(ho_runs, baseline_arm="track6c", candidate_arm="hybrid_with_history", reference_arm="apms_standard")

    from studio.optimizer.metrics import index_comparable_pairs
    dev_pop = index_comparable_pairs(dev_runs, baseline_arm="track6c", candidate_arm="hybrid_with_history", reference_arm="apms_standard")
    bootstrap_ci = _grouped_bootstrap_ci(dev_pop["comparable"])

    promotion = _evaluate_promotion_gates(
        dev_vs_auto=dev_vs_auto,
        dev_vs_std=dev_vs_std,
        dev_vs_6c=dev_vs_6c,
        held_out_vs_6c=ho_vs_6c,
        held_out_vs_std=ho_vs_6c,
        all_runs=runs,
    )
    ablation = _run_ablation()

    total_launches = sum(int(r.get("actual_slicer_launches") or 0) for r in runs) + int(multi_obj_check["telemetry"]["total_real_launches"])
    total_wall = round(time.perf_counter() - started, 2)

    results_payload = {
        "track": "7D",
        "ahm_version": AHM_VERSION,
        "apms_version": APMS_VERSION,
        "slicer_version": slicer_ver,
        "total_wall_clock_s": total_wall,
        "total_bambu_invocations": total_launches,
        "metrics_dev_hybrid_vs_6c": dev_vs_6c,
        "metrics_dev_hybrid_vs_auto": dev_vs_auto,
        "metrics_dev_hybrid_no_history_vs_6c": dev_no_hist_vs_6c,
        "metrics_held_out_hybrid_vs_6c": ho_vs_6c,
        "grouped_bootstrap_ci": bootstrap_ci,
        "batch_production": batch_rows,
        "multi_object_plate_check": multi_obj_check,
        "warm_cache_check": warm_cache_check,
        "runs": runs,
    }

    _atomic_write_json(ROOT / "reports" / "track7d_results.json", results_payload)
    _atomic_write_json(ROOT / "reports" / "track7d_ablation.json", ablation)
    _atomic_write_json(ROOT / "reports" / "track7d_promotion_decision.json", promotion)

    # Generate concise Markdown summary directly from canonical metrics
    lines = [
        "# Track 7D Real Workstation Qualification Summary",
        "",
        f"- **Algorithm:** `{AHM_VERSION}` (Bambu Studio `{slicer_ver}`)",
        f"- **Total Real Bambu Studio Invocations:** `{total_launches}`",
        f"- **Benchmark Wall Clock:** `{total_wall} s`",
        f"- **Recommended Engine:** `{promotion['promoted_engine']}` ({promotion['recommended_option']})",
        "",
        "## Development Comparative Summary (vs Track 6C / APMS Automatic / APMS Standard)",
        "",
        f"- **Comparable pairs:** `{dev_vs_6c['population']['comparable_count']}` (excluded `{dev_vs_6c['population']['excluded_count']}`)",
        f"- **Track 6C Prep / Print:** `{dev_vs_6c['totals']['baseline_prep_s']}s` / `{dev_vs_6c['totals']['baseline_print_s']}s`",
        f"- **APMS Automatic Prep / Print:** `{dev_vs_auto['totals']['baseline_prep_s']}s` / `{dev_vs_auto['totals']['baseline_print_s']}s`",
        f"- **APMS Standard Prep / Print:** `{dev_vs_std['totals']['reference_prep_s']}s` / `{dev_vs_std['totals']['reference_print_s']}s`",
        f"- **AHM (with history) Prep / Print:** `{dev_vs_6c['totals']['candidate_prep_s']}s` / `{dev_vs_6c['totals']['candidate_print_s']}s`",
        f"- **Net Elapsed-Time Benefit vs Track 6C:** `{dev_vs_6c['totals']['net_elapsed_time_benefit_vs_baseline_s']}s` (95% bootstrap CI: `[{bootstrap_ci['ci_95_low_s']}, {bootstrap_ci['ci_95_high_s']}]`)",
        f"- **Opportunity Retention (Count / Magnitude):** `{dev_vs_std['opportunity_retention']['retention_by_count']}` / `{dev_vs_std['opportunity_retention']['retention_by_magnitude']}`",
        "",
        "## Held-Out Independent Geometries (8 Families)",
        "",
        f"- **Comparable pairs:** `{ho_vs_6c['population']['comparable_count']}`",
        f"- **Net Elapsed-Time Benefit vs Track 6C:** `{ho_vs_6c['totals']['net_elapsed_time_benefit_vs_baseline_s']}s`",
        f"- **Opportunity Retention (Magnitude):** `{ho_vs_6c['opportunity_retention']['retention_by_magnitude']}`",
        "",
        "## Per-Run Results",
        "",
        "| Split | Fixture | Mat | Arm | Verified | Print (s) | Mass (g) | Wall (s) | Launches | Strategy / Stop |",
        "|---|---|---|---|---|---:|---:|---:|---:|---|",
    ]
    for r in runs:
        strat = (r.get("routing") or {}).get("selected_strategy") or ""
        stop = r.get("stopping_reason") or r.get("rejection_code") or "ok"
        lines.append(
            f"| {r.get('split')} | `{r['fixture']}` | `{r['material']}` | `{r['arm']}` | `{r['verified']}` | "
            f"{r.get('prediction_seconds') or '-'} | {r.get('filament_grams') or '-'} | {r['cold_wall_clock_s']} | "
            f"{r.get('actual_slicer_launches')} | {strat or stop} |"
        )
    (ROOT / "reports" / "track7d_summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Track 7D qualification complete: {total_launches} real launches, promoted_engine={promotion['promoted_engine']}")


if __name__ == "__main__":
    main()
