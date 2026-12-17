"""Track 7C reproducible real Bambu Studio comparative qualification & ablation runner."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import trimesh

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from studio.bambu import discover_studio
from studio.intent import DesignBrief
from studio.optimizer.apms_track7a import run_apms as run_apms_7a
from studio.optimizer.compiler import compile_configuration
from studio.optimizer.contract import effort_budget
from studio.optimizer.flags import APMS_VERSION, PRODUCTION_ENGINE, TRACK7A_APMS_VERSION
from studio.optimizer.geometry import analyze_mesh
from studio.optimizer.search import run_apms as run_apms_7c
from studio.optimizer.space import propose_candidates
from studio.optimizer.track7a_bench import _evaluate as _synth_eval, _optimum, _proposals, run_track7a_suite
from studio.qualification.fixtures import build_fixtures, optional_local_projects
from studio.workstation import _external_profile_digest, _run_slice_arm


def _build_held_out_fixtures(folder: Path) -> list[dict[str, Any]]:
    folder.mkdir(parents=True, exist_ok=True)
    # 1. Held-out flanged pipe collar (stepped cylinder with flange)
    base = trimesh.creation.cylinder(radius=22.0, height=6.0, sections=48).apply_translation((0, 0, 3.0))
    neck = trimesh.creation.cylinder(radius=12.0, height=20.0, sections=48).apply_translation((0, 0, 13.0))
    bore = trimesh.creation.cylinder(radius=7.5, height=30.0, sections=48).apply_translation((0, 0, 12.0))
    collar = trimesh.boolean.difference([trimesh.boolean.union([base, neck], engine="manifold"), bore], engine="manifold")
    collar_p = folder / "held_out_flanged_collar.stl"
    collar.export(collar_p)

    # 2. Held-out finned heatsink plaque
    plate = trimesh.creation.box(extents=(60.0, 40.0, 4.0)).apply_translation((0, 0, 2.0))
    fins = [trimesh.creation.box(extents=(60.0, 2.4, 14.0)).apply_translation((0, y, 9.0)) for y in (-14.0, -7.0, 0.0, 7.0, 14.0)]
    sink = trimesh.boolean.union([plate, *fins], engine="manifold")
    sink_p = folder / "held_out_heatsink.stl"
    sink.export(sink_p)
    return [
        {"name": "held_out_flanged_collar", "path": str(collar_p)},
        {"name": "held_out_heatsink", "path": str(sink_p)},
    ]


def _run_ablation(real_runs: list[dict[str, Any]]) -> dict[str, Any]:
    """Run Phase 9 ablation on synthetic benchmark & real-run replay summaries."""
    brief = DesignBrief(description="ablation plaque", manufacturing_objective="balanced")
    plaque = trimesh.creation.box(extents=(80.0, 50.0, 4.0)).apply_translation((0, 0, 2.0))
    feats = analyze_mesh(plaque)
    base_raw = compile_configuration(
        {
            "material": "pla", "nozzle_mm": 0.4, "layer_height_mm": 0.20, "wall_loops": 4,
            "top_shell_layers": 5, "bottom_shell_layers": 4, "infill_density_pct": 20,
            "infill_pattern": "gyroid", "seam_position": "aligned", "brim_type": "auto_brim",
            "support_strategy": "none", "supports": False, "support_policy": "automatic",
            "objective": "fastest", "locked_structural": {"min_wall_loops": 3},
            "advanced_settings": {"overrides": {"ironing_type": "no ironing", "enable_wrapping_detection": "1", "interlocking_beam": "0", "wall_generator": "classic"}},
            "process_settings": [],
        },
        {"family": "baseline", "name": "baseline"},
    )
    base_raw["baseline_shell_thickness_mm"] = dict(base_raw["shell_thickness_mm"])
    props = _proposals()
    variants = {
        "full_7c_automatic": {},
        "no_cost_screening": {"disable_cost_screening": True},
        "no_adaptive_stopping": {"disable_adaptive_stopping": True},
        "no_cost_ranking": {"disable_cost_ranking": True},
        "no_neighborhood": {"disable_neighborhood": True},
        "no_interaction": {"disable_interaction": True},
    }
    ablation_rows = {}
    for vname, ab in variants.items():
        regrets = []
        trials = []
        for scen in ("separable", "interaction", "dominated_pair", "walls_infill", "large_space"):
            for seed in (100, 101):
                opt = _optimum(scen, seed, props)
                res = run_apms_7c(
                    props, _synth_eval(scen, seed), objective="fastest",
                    budget=effort_budget("automatic"), brief=brief, features=feats, ablate=ab,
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


def main() -> None:
    st = discover_studio()
    slicer_ver = st.get("version")
    work = ROOT / "reports" / "track7c_work"
    state_path = ROOT / "reports" / "track7c_results.state.json"
    fixtures = {r["name"]: r for r in build_fixtures(work / "fixtures")}
    held_out = {r["name"]: r for r in _build_held_out_fixtures(work / "held_out")}
    locals_map = {r["name"]: r for r in optional_local_projects() if r.get("present") and r.get("path")}

    completed: dict[str, dict[str, Any]] = {}
    if state_path.is_file():
        try:
            saved = json.loads(state_path.read_text(encoding="utf-8"))
            if saved.get("apms_version") == APMS_VERSION and saved.get("slicer_version") == slicer_ver:
                completed = dict(saved.get("completed") or {})
        except Exception:
            completed = {}

    # Core real Bambu Studio comparative matrix (production e2e, cold-cache isolated)
    targets: list[tuple[str, Path, str, str, tuple[str, ...]]] = []
    for fname in (
        "flat_plaque", "functional_bracket", "thin_wall_enclosure", "curved_cosmetic",
        "tall_narrow", "bridge", "overhang", "support_required", "support_free_corrected",
        "multi_part_assembly", "mixed_plate", "unsupported_island",
    ):
        for mat in ("pla", "petg"):
            arms = ("track6c", "apms_automatic", "apms_standard")
            targets.append((fname, Path(fixtures[fname]["path"]), mat, "production", arms))

    for lname, mat in (
        ("saturn_v_rocket_body", "petg"),
        ("original_f1_engine_cluster", "petg"),
        ("corrected_f1_engine_cluster", "petg"),
        ("dragon", "pla"),
    ):
        if lname in locals_map:
            targets.append((lname, Path(locals_map[lname]["path"]), mat, "production", ("track6c", "apms_automatic", "apms_standard")))

    for hname in ("held_out_flanged_collar", "held_out_heatsink"):
        targets.append((hname, Path(held_out[hname]["path"]), "pla", "production", ("track6c", "apms_automatic", "apms_standard")))

    # Add representative apms_exceptional + isolated comparison
    targets.append(("flat_plaque", Path(fixtures["flat_plaque"]["path"]), "pla", "isolated", ("track6c", "apms_automatic", "apms_standard")))
    targets.append(("functional_bracket", Path(fixtures["functional_bracket"]["path"]), "pla", "production", ("apms_exceptional",)))

    started = time.perf_counter()
    runs: list[dict[str, Any]] = []
    for fname, mpath, mat, pipe, arms in targets:
        pdir = work / "runs" / f"{fname}_{mat}_{pipe}"
        pdir.mkdir(parents=True, exist_ok=True)
        pdig = _external_profile_digest((mat,), slicer_ver, pipe, "cold")
        for arm in arms:
            key = f"{fname}::{mat}::{pipe}::{arm}"
            if key in completed:
                runs.append(completed[key])
                continue
            row = _run_slice_arm(
                pdir, mpath, fname, arm,
                budget=None, material=mat, pipeline=pipe, cache_mode="cold",
                profile_digest=pdig, execution_kind="real_bambu_studio", slicer_version=slicer_ver,
            )
            runs.append(row)
            completed[key] = row
            state_path.write_text(json.dumps({"apms_version": APMS_VERSION, "slicer_version": slicer_ver, "completed": completed}, indent=2), encoding="utf-8")
            print(f"{key}: ver={row['verified']} time={row['prediction_seconds']}s mass={row['filament_grams']}g wall={row['cold_wall_clock_s']}s stop={row.get('stopping_reason')} rej={row.get('rejection_code')}", flush=True)

    # Warm-cache & incremental comparison on flat_plaque (PLA)
    warm_row = _run_slice_arm(
        work / "runs" / "flat_plaque_pla_production",
        Path(fixtures["flat_plaque"]["path"]),
        "flat_plaque",
        "apms_automatic",
        budget=None, material="pla", pipeline="production", cache_mode="warm",
        profile_digest=_external_profile_digest(("pla",), slicer_ver, "production", "warm"),
        execution_kind="real_bambu_studio", slicer_version=slicer_ver,
    )

    ablation = _run_ablation(runs)
    total_wall_s = round(time.perf_counter() - started, 2)
    total_launches = sum(int(r.get("actual_slicer_launches") or 0) for r in runs)

    out = {
        "track": "7C",
        "apms_version": APMS_VERSION,
        "production_engine": PRODUCTION_ENGINE,
        "slicer_version": slicer_ver,
        "total_wall_clock_s": total_wall_s,
        "total_bambu_invocations": total_launches,
        "runs": runs,
        "warm_cache_check": warm_row,
        "ablation": ablation,
    }
    (ROOT / "reports" / "track7c_results.json").write_text(json.dumps(out, indent=2), encoding="utf-8")

    # Write concise track7c_summary.md
    lines = [
        "# Track 7C Real Workstation Qualification Summary",
        "",
        f"- **Algorithm:** `{APMS_VERSION}` (`PRODUCTION_ENGINE = {PRODUCTION_ENGINE}`)",
        f"- **Bambu Studio:** `{slicer_ver}`",
        f"- **Total Bambu Studio Invocations:** `{total_launches}`",
        f"- **Warm-Cache `flat_plaque` (`apms_automatic`):** `{warm_row.get('cold_wall_clock_s')} s` (cached hits: `{warm_row.get('cache_hits')}`)",
        "",
        "| Fixture | Mat | Pipe | Arm | Verified | Time (s) | Mass (g) | Wall (s) | Launches | Stop / Rej |",
        "|---|---|---|---|---|---:|---:|---:|---:|---|",
    ]
    for r in runs:
        lines.append(
            f"| `{r['fixture']}` | `{r['material']}` | `{r['pipeline']}` | `{r['arm']}` | `{r['verified']}` | "
            f"{r.get('prediction_seconds') or '-'} | {r.get('filament_grams') or '-'} | {r.get('cold_wall_clock_s')} | "
            f"{r.get('actual_slicer_launches', 0)} | {r.get('stopping_reason') or r.get('rejection_code') or 'ok'} |"
        )
    (ROOT / "reports" / "track7c_summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("DONE:", total_launches, "invocations in", total_wall_s, "s")


if __name__ == "__main__":
    main()
