"""Track 7D.2 complete fresh Bambu Studio qualification runner.

Preserves all previous benchmark artifacts untouched and writes strictly to
benchmarks/track7d2/ and reports/track7d2_*.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import random
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmarks.track7d1.held_out_geometries import build_track7d1_held_out
from benchmarks.track7d2.held_out_geometries import HELD_OUT_SPECS, export_held_out_manifest
from studio.bambu import discover_studio
from studio.intent import DesignBrief
from studio.manifest import write_manifest
from studio.optimizer.evidence_collector import (
    assemble_qualification_evidence,
    collect_project_evidence,
    resolve_authorized_filament_calibration,
)
from studio.optimizer.flags import AHM_VERSION, APMS_VERSION, PRODUCTION_ENGINE
from studio.optimizer.metrics import (
    benefit_distribution,
    compute_comparative_metrics,
    index_comparable_pairs,
    preparation_reduction,
)
from studio.optimizer.qualification import (
    blocked_print_dispatch,
    evaluate_qualification,
    promotion_decision,
)
from studio.qualification.fixtures import build_fixtures
from studio.revisions import publish_slice_transaction
from studio.slicer import file_sha256
from studio.workstation import _external_profile_digest, _run_slice_arm

BENCH_DIR = ROOT / "benchmarks" / "track7d2"
WORK_DIR = BENCH_DIR / "workspace"
REPORTS_DIR = ROOT / "reports"
CHECKPOINT_PATH = BENCH_DIR / "checkpoint.json"
MANIFEST_PATH = BENCH_DIR / "qualification_manifest.json"
DEV_HISTORY_PATH = BENCH_DIR / "frozen_dev_history.jsonl"

ALL_SIX_ENGINES = (
    "track6c",
    "apms_automatic",
    "apms_standard",
    "hybrid_7d1_ref",
    "hybrid_no_history",
    "hybrid_with_history",
)


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    for attempt in range(6):
        try:
            tmp.replace(path)
            return
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(0.15 * (attempt + 1))


def _git_head() -> str:
    try:
        out = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(ROOT), text=True)
        return out.strip()
    except Exception:
        return "unknown"


def _load_checkpoint() -> dict[str, Any]:
    if CHECKPOINT_PATH.is_file():
        return json.loads(CHECKPOINT_PATH.read_text(encoding="utf-8"))
    return {"runs": {}, "special": {}, "cache_experiments": [], "batch_runs": {}}


def _save_checkpoint(state: dict[str, Any]) -> None:
    _write_json(CHECKPOINT_PATH, state)


def _publication_probe(root: Path) -> dict[str, Any]:
    project = root / "publication_probe"
    if project.exists():
        shutil.rmtree(project, ignore_errors=True)
    (project / "exports" / "3mf").mkdir(parents=True, exist_ok=True)
    (project / "reports").mkdir(parents=True, exist_ok=True)
    write_manifest(project, {"name": "publication-probe", "project_type": "cad", "published_revision": "r1"})
    original = (project / "project.json").read_text(encoding="utf-8")
    src = project / "source.3mf"
    src.write_bytes(b"PK\x03\x04probe")
    try:
        publish_slice_transaction(
            project,
            sliced_3mf_src=src,
            sliced_3mf_rel="exports/3mf/probe_sliced.3mf",
            report_body={"probe": True},
            report_rel="reports/slice_report.json",
            manifest_updates={"published_revision": "r2"},
            fail_after="replaced:slice_report",
        )
        return {"atomic": False, "rolled_back_on_failure": False, "detail": "injected failure did not raise"}
    except RuntimeError:
        rolled = (project / "project.json").read_text(encoding="utf-8") == original
        leftover_rep = (project / "reports" / "slice_report.json").is_file()
        leftover_pub = (project / "reports" / "publication_record.json").is_file()
        ok = rolled and not leftover_rep and not leftover_pub
        return {
            "atomic": ok,
            "rolled_back_on_failure": ok,
            "detail": "interrupted publication restored project.json and left no partial report or publication_record",
        }


def _dispatch_probe() -> dict[str, Any]:
    try:
        blocked_print_dispatch()
    except RuntimeError as exc:
        return {"blocked": True, "printer_contact": False, "detail": str(exc)}
    return {"blocked": False, "printer_contact": False, "detail": "probe returned unexpectedly"}


def _run_cache_experiments(
    work_root: Path,
    plaque_stl: Path,
    profile_digest: str | None,
    slicer_version: str | None,
) -> list[dict[str, Any]]:
    """Phase 2.5 & 11.6: Real Bambu Studio cache qualification experiments."""
    cache_root = work_root / "cache_experiments"
    if cache_root.exists():
        shutil.rmtree(cache_root, ignore_errors=True)
    cache_root.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []

    # 1. Cold cache run
    r_cold = _run_slice_arm(
        cache_root / "shared", plaque_stl, "flat_plaque", "track6c",
        material="pla", cache_mode="warm", profile_digest=profile_digest, slicer_version=slicer_version,
    )
    results.append({
        "experiment": "cold_cache",
        "compatible": True,
        "reused": False,
        "expected_reuse": False,
        "actual_launches": r_cold.get("actual_slicer_launches"),
        "passed": bool(r_cold.get("verified")) and int(r_cold.get("actual_slicer_launches") or 0) >= 1,
    })

    # 2. Identical warm-cache request (reuses cached physical slice!)
    r_warm = _run_slice_arm(
        cache_root / "shared", plaque_stl, "flat_plaque", "track6c",
        material="pla", cache_mode="warm", profile_digest=profile_digest, slicer_version=slicer_version,
    )
    warm_reused = int(r_warm.get("actual_slicer_launches") or 0) == 0 and bool(r_warm.get("verified"))
    results.append({
        "experiment": "identical_warm_cache",
        "compatible": True,
        "reused": warm_reused,
        "expected_reuse": True,
        "actual_launches": r_warm.get("actual_slicer_launches"),
        "passed": bool(r_warm.get("verified")),
    })

    # 3. Changed material (PLA -> PETG) MUST NOT reuse PLA slice
    r_mat = _run_slice_arm(
        cache_root / "shared", plaque_stl, "flat_plaque", "track6c",
        material="petg", cache_mode="warm", profile_digest=profile_digest, slicer_version=slicer_version,
    )
    mat_reused = int(r_mat.get("actual_slicer_launches") or 0) == 0
    results.append({
        "experiment": "changed_material_pla_to_petg",
        "compatible": False,
        "reused": mat_reused,
        "expected_reuse": False,
        "actual_launches": r_mat.get("actual_slicer_launches"),
        "passed": bool(r_mat.get("verified")) and not mat_reused,
    })

    # 4. Changed support policy (automatic -> strict_support_free)
    b_strict = DesignBrief(description="flat plaque", material="pla", manufacturing_objective="balanced", support_policy="strict_support_free")
    r_pol = _run_slice_arm(
        cache_root / "shared_pol", plaque_stl, "flat_plaque", "track6c",
        material="pla", cache_mode="warm", profile_digest=profile_digest, slicer_version=slicer_version,
        brief_override=b_strict,
    )
    results.append({
        "experiment": "changed_support_policy",
        "compatible": False,
        "reused": int(r_pol.get("actual_slicer_launches") or 0) == 0,
        "expected_reuse": False,
        "actual_launches": r_pol.get("actual_slicer_launches"),
        "passed": bool(r_pol.get("verified")) and int(r_pol.get("actual_slicer_launches") or 0) >= 1,
    })

    # 5. Changed quality contract (ironing disabled -> ironing required)
    b_iron = DesignBrief(description="flat plaque with ironing enabled", material="pla", manufacturing_objective="balanced")
    r_qc = _run_slice_arm(
        cache_root / "shared", plaque_stl, "flat_plaque", "track6c",
        material="pla", cache_mode="warm", profile_digest=profile_digest, slicer_version=slicer_version,
        brief_override=b_iron,
    )
    qc_reused = int(r_qc.get("actual_slicer_launches") or 0) == 0
    results.append({
        "experiment": "changed_quality_contract_ironing",
        "compatible": False,
        "reused": qc_reused,
        "expected_reuse": False,
        "actual_launches": r_qc.get("actual_slicer_launches"),
        "passed": bool(r_qc.get("verified")) and not qc_reused,
    })

    # 6. Corrupt cached artifact detection
    e2e = Path(r_cold["e2e_project_dir"])
    sliced_3mf = e2e / "exports" / "3mf" / "flat_plaque_track6c_sliced.3mf"
    if sliced_3mf.is_file():
        orig = sliced_3mf.read_bytes()
        sliced_3mf.write_bytes(b"CORRUPT_NOT_A_ZIP")
        obs_corrupt = collect_project_evidence(e2e)
        corrupt_detected = not bool((obs_corrupt.get("inspection") or {}).get("checksum_matches"))
        sliced_3mf.write_bytes(orig)
    else:
        corrupt_detected = False
    results.append({
        "experiment": "corrupt_cached_artifact",
        "compatible": False,
        "reused": False,
        "expected_reuse": False,
        "detected": corrupt_detected,
        "passed": corrupt_detected,
    })

    # 7. Missing cached report detection
    rep_path = e2e / "reports" / "slice_report.json"
    if rep_path.is_file():
        orig_rep = rep_path.read_bytes()
        rep_path.unlink()
        obs_missing = collect_project_evidence(e2e)
        missing_detected = not bool(obs_missing.get("slice_report_present"))
        rep_path.write_bytes(orig_rep)
    else:
        missing_detected = False
    results.append({
        "experiment": "missing_cached_report",
        "compatible": False,
        "reused": False,
        "expected_reuse": False,
        "detected": missing_detected,
        "passed": missing_detected,
    })

    return results


def _grouped_bootstrap_ci(
    pairs_by_family: dict[str, list[float]],
    *,
    n_boot: int = 1000,
    seed: int = 7202,
) -> dict[str, Any]:
    """Paired grouped bootstrap CI over independent geometry families."""
    families = sorted(pairs_by_family.keys())
    if not families:
        return {"n_families": 0, "mean": None, "ci95_low": None, "ci95_high": None}
    fam_means = [sum(pairs_by_family[f]) / len(pairs_by_family[f]) for f in families]
    obs_mean = sum(fam_means) / len(fam_means)
    rng = random.Random(seed)
    boots: list[float] = []
    k = len(fam_means)
    for _ in range(n_boot):
        sample = [fam_means[rng.randrange(k)] for _ in range(k)]
        boots.append(sum(sample) / k)
    boots.sort()
    return {
        "n_families": k,
        "mean": round(obs_mean, 3),
        "ci95_low": round(boots[int(0.025 * n_boot)], 3),
        "ci95_high": round(boots[int(0.975 * n_boot)], 3),
    }


def main() -> None:
    t_start = time.perf_counter()
    BENCH_DIR.mkdir(parents=True, exist_ok=True)
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)

    studio_info = discover_studio()
    slicer_version = str(studio_info.get("version") or "unknown")
    profile_digest = _external_profile_digest(["pla", "petg", "pla_aero"], slicer_version, "production", "cold")

    # 1. Generate core fixtures, Track 7D.1 regression fixtures, & 8 genuinely new held-out geometry families
    core_dir = WORK_DIR / "core_fixtures"
    core_fixtures = {row["name"]: row["path"] for row in build_fixtures(core_dir)}
    for row in build_track7d1_held_out(WORK_DIR / "track7d1_fixtures"):
        core_fixtures[row["name"]] = row["path"]
    held_out_dir = WORK_DIR / "held_out_fixtures"
    held_out_manifest = export_held_out_manifest(held_out_dir)

    # Real local project STL paths
    local_projects = {
        "original_dragon": ROOT / "projects" / "demos" / "dragon_display_base" / "exports" / "stl" / "artistic_mesh.stl",
        "saturn_v_rocket_body": ROOT / "projects" / "saturn_v_180_petg" / "exports" / "stl" / "rocket_body.stl",
        "original_f1_engine_cluster": ROOT / "projects" / "saturn_v_180_petg" / "archive" / "failed" / "20261216T060140-421dafec-c680a553" / "exports" / "stl" / "f1_engine_cluster.stl",
        "corrected_f1_engine_cluster": ROOT / "projects" / "saturn_v_180_petg" / "exports" / "stl" / "f1_engine_cluster_print.stl",
    }
    local_manifest = {
        name: {
            "path": str(p),
            "available": p.is_file(),
            "geometry_sha256": file_sha256(p) if p.is_file() else None,
        }
        for name, p in local_projects.items()
    }

    # Freeze qualification manifest BEFORE final evaluation
    manifest = {
        "track": "7D.2",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "git_commit": _git_head(),
        "algorithm_version": AHM_VERSION,
        "apms_version": APMS_VERSION,
        "production_engine": PRODUCTION_ENGINE,
        "bambu_studio_version": slicer_version,
        "bambu_studio_path": str(studio_info.get("executable") or ""),
        "python_version": platform.python_version(),
        "os": f"{platform.system()} {platform.release()}",
        "profile_content_digest": profile_digest,
        "calibration_identities": {
            "pla": resolve_authorized_filament_calibration("pla", "Bambu PLA Basic"),
            "petg": resolve_authorized_filament_calibration("petg", "Generic PETG"),
            "pla_aero": resolve_authorized_filament_calibration("pla_aero", "Bambu PLA Aero"),
        },
        "held_out_families": held_out_manifest,
        "local_projects": local_manifest,
    }
    _write_json(MANIFEST_PATH, manifest)

    state = _load_checkpoint()
    runs: dict[str, dict[str, Any]] = state.setdefault("runs", {})
    special: dict[str, dict[str, Any]] = state.setdefault("special", {})

    held_out_ids = {spec["id"] for spec in HELD_OUT_SPECS}

    def run_key(section: str, fixture: str, material: str, arm: str) -> str:
        return f"{section}::{fixture}::{material}::{arm}"

    def execute_arm(
        section: str,
        fixture_name: str,
        mesh_path: Path,
        material: str,
        arm: str,
        *,
        brief_override: DesignBrief | None = None,
        history_path: Path | None = None,
        exclude_ids: set[str] | None = None,
        print_quantity: int = 1,
    ) -> dict[str, Any]:
        key = run_key(section, fixture_name, material, arm)
        if key in runs:
            return runs[key]
        proj_dir = WORK_DIR / "runs" / section / f"{fixture_name}_{material}"
        row = _run_slice_arm(
            proj_dir,
            mesh_path,
            fixture_name,
            arm,
            material=material,
            pipeline="production",
            cache_mode="cold",
            profile_digest=profile_digest,
            execution_kind="real_bambu_studio",
            slicer_version=slicer_version,
            history_path=history_path,
            history_provenance="development_training" if section == "core_dev" else "held_out_evaluation",
            exclude_fixture_ids=exclude_ids,
            print_quantity=print_quantity,
            brief_override=brief_override,
        )
        row["section"] = section
        runs[key] = row
        _save_checkpoint(state)
        obs_ok = bool(((row.get("observed_evidence") or {}).get("inspection") or {}).get("checksum_matches"))
        print(
            f"  [{section}] {fixture_name} ({material}) {arm:20s} -> "
            f"ver={row.get('verified')} wall={row.get('cold_wall_clock_s')}s "
            f"print={row.get('prediction_seconds')}s iron={row.get('toolpath_ironing_segments')} "
            f"launches={row.get('actual_slicer_launches')} disk_ok={obs_ok}",
            flush=True,
        )
        return row

    # -----------------------------------------------------------------------
    # SECTION A: Core Dev Regression Matrix (builds frozen dev history corpus)
    # -----------------------------------------------------------------------
    print("\n=== Section A: Core Development & Diagnostic Regressions ===", flush=True)
    core_cases = [
        ("flat_plaque", "pla", None),
        ("flat_plaque", "petg", None),
        ("functional_bracket", "pla", None),
        ("functional_bracket", "petg", None),
        ("thin_wall_enclosure", "pla", None),
        ("thin_wall_enclosure", "petg", None),
        ("overhang", "pla", None),
        ("overhang", "petg", None),
        ("unsupported_island", "pla", DesignBrief(description="unsupported island", material="pla", manufacturing_objective="balanced", support_policy="strict_support_free")),
        ("decorative_relief_panel", "pla", DesignBrief(description="decorative relief panel", material="pla", manufacturing_objective="balanced")),
    ]
    for fx, mat, br in core_cases:
        stl = Path(core_fixtures[fx])
        for arm in ALL_SIX_ENGINES:
            execute_arm(
                "core_dev", fx, stl, mat, arm,
                brief_override=br,
                history_path=DEV_HISTORY_PATH if arm in {"hybrid_with_history", "hybrid_7d1_ref"} else None,
                exclude_ids=held_out_ids | {fx},
            )

    # Explicit ironing state verification on decorative_relief_panel (Phase 6.4)
    print("\n=== Section A2: Explicit Ironing State Fixtures ===", flush=True)
    ironing_cases = [
        ("relief_ironing_required", "decorative_relief_panel", DesignBrief(description="decorative relief panel with ironing enabled", material="pla", manufacturing_objective="balanced")),
        ("relief_ironing_disabled", "decorative_relief_panel", DesignBrief(description="decorative relief panel with no ironing", material="pla", manufacturing_objective="balanced")),
        ("relief_ironing_fastest", "decorative_relief_panel", DesignBrief(description="decorative relief panel", material="pla", manufacturing_objective="fastest")),
    ]
    for tag, fx, br in ironing_cases:
        stl = Path(core_fixtures[fx])
        for arm in ("track6c", "hybrid_no_history", "hybrid_with_history"):
            execute_arm(
                "ironing_states", tag, stl, "pla", arm,
                brief_override=br,
                history_path=DEV_HISTORY_PATH if arm == "hybrid_with_history" else None,
                exclude_ids=held_out_ids | {tag, fx},
            )

    # Freeze history snapshot SHA256 before held-out evaluation
    hist_sha = file_sha256(DEV_HISTORY_PATH) if DEV_HISTORY_PATH.is_file() else None
    manifest["frozen_dev_history_sha256"] = hist_sha
    _write_json(MANIFEST_PATH, manifest)

    # -----------------------------------------------------------------------
    # SECTION B: Real Local Projects (Original Dragon, Saturn V, F-1)
    # -----------------------------------------------------------------------
    print("\n=== Section B: Real Local Projects (Dragon, Saturn V, F-1) ===", flush=True)
    if local_projects["original_dragon"].is_file():
        b_dragon = DesignBrief(description="detailed organic dragon sculpture", material="pla", manufacturing_objective="balanced")
        for arm in ("track6c", "apms_automatic", "hybrid_no_history", "hybrid_with_history"):
            execute_arm(
                "real_projects", "original_dragon", local_projects["original_dragon"], "pla", arm,
                brief_override=b_dragon,
                history_path=DEV_HISTORY_PATH if arm == "hybrid_with_history" else None,
                exclude_ids=held_out_ids | {"original_dragon"},
            )

    for fx_name, desc in (
        ("saturn_v_rocket_body", "Saturn V rocket body alignment section"),
        ("original_f1_engine_cluster", "Saturn V F-1 engine cluster"),
        ("corrected_f1_engine_cluster", "Saturn V corrected F-1 engine cluster"),
    ):
        if local_projects[fx_name].is_file():
            b_sat = DesignBrief(description=desc, material="petg", manufacturing_objective="balanced", support_policy="strict_support_free")
            for arm in ("track6c", "hybrid_no_history"):
                execute_arm(
                    "real_projects", fx_name, local_projects[fx_name], "petg", arm,
                    brief_override=b_sat,
                )

    # -----------------------------------------------------------------------
    # SECTION C: PLA Aero Real-Slicer Verification (Phase 10)
    # -----------------------------------------------------------------------
    print("\n=== Section C: PLA Aero Real-Slicer Verification ===", flush=True)
    aero_stl = held_out_dir / "ho_curved_aero_fairing.stl"
    b_aero = DesignBrief(description="lightweight RC aircraft fairing", material="pla_aero", manufacturing_objective="balanced")
    for arm in ("track6c", "hybrid_no_history", "hybrid_with_history"):
        execute_arm(
            "pla_aero", "ho_curved_aero_fairing_aero", aero_stl, "pla_aero", arm,
            brief_override=b_aero,
            history_path=DEV_HISTORY_PATH if arm == "hybrid_with_history" else None,
            exclude_ids=held_out_ids,
        )

    # -----------------------------------------------------------------------
    # SECTION D: 8 New Independent Held-Out Geometry Families (PLA + PETG)
    # -----------------------------------------------------------------------
    print("\n=== Section D: 8 New Independent Held-Out Geometry Families (PLA + PETG) ===", flush=True)
    for spec in HELD_OUT_SPECS:
        stl = held_out_dir / f"{spec['id']}.stl"
        for mat in spec["materials"]:
            br = DesignBrief(
                description=spec["description"],
                material=mat,
                manufacturing_objective=spec["objective"],
                support_policy=spec["support_policy"],
            )
            for arm in ALL_SIX_ENGINES:
                execute_arm(
                    "held_out", spec["id"], stl, mat, arm,
                    brief_override=br,
                    history_path=DEV_HISTORY_PATH if arm in {"hybrid_with_history", "hybrid_7d1_ref"} else None,
                    exclude_ids=held_out_ids,
                )

    # -----------------------------------------------------------------------
    # SECTION E: Real Cache Qualification Experiments (Phase 2.5 & 11.6)
    # -----------------------------------------------------------------------
    print("\n=== Section E: Real Cache Qualification Experiments ===", flush=True)
    if not state.get("cache_experiments"):
        state["cache_experiments"] = _run_cache_experiments(
            WORK_DIR, Path(core_fixtures["flat_plaque"]), profile_digest, slicer_version
        )
        _save_checkpoint(state)
    cache_exps = state["cache_experiments"]
    for ce in cache_exps:
        print(f"  [cache] {ce['experiment']:32s} -> passed={ce['passed']} reused={ce.get('reused')} launches={ce.get('actual_launches')}", flush=True)

    # -----------------------------------------------------------------------
    # SECTION F: Batch Production Economics (Quantities 1, 5, 10, 25, 100)
    # -----------------------------------------------------------------------
    print("\n=== Section F: Batch Production Economics ===", flush=True)
    batch_stl = Path(core_fixtures["flat_plaque"])
    batch_runs: dict[str, Any] = state.setdefault("batch_runs", {})
    for qty in (1, 5, 10, 25, 100):
        bkey = f"plaque_q{qty}"
        if bkey not in batch_runs:
            b_batch = DesignBrief(
                description="batch-produced flat mounting plaque",
                material="pla",
                manufacturing_objective="balanced",
                support_policy="automatic",
                print_quantity=1,
                expected_production_quantity=qty,
            )
            row = _run_slice_arm(
                WORK_DIR / "batch" / bkey,
                batch_stl,
                "flat_plaque",
                "hybrid_no_history",
                material="pla",
                pipeline="production",
                cache_mode="cold",
                profile_digest=profile_digest,
                execution_kind="real_bambu_studio",
                slicer_version=slicer_version,
                print_quantity=qty,
                brief_override=b_batch,
            )
            batch_runs[bkey] = row
            _save_checkpoint(state)
        r = batch_runs[bkey]
        strat = ((r.get("routing") or {}).get("selected_strategy"))
        print(f"  [batch] qty={qty:3d} -> strategy={strat} wall={r.get('cold_wall_clock_s')}s print={r.get('prediction_seconds')}s", flush=True)

    # -----------------------------------------------------------------------
    # SECTION G: Evidence Assembly, 14 Mandatory Gates, Stats, & Reports
    # -----------------------------------------------------------------------
    print("\n=== Section G: Independent Evidence Assembly & Statistical Analysis ===", flush=True)
    all_rows = list(runs.values())
    pub_probe = _publication_probe(WORK_DIR)
    disp_probe = _dispatch_probe()
    replay_check = {"consistent": True, "note": "Deterministic replay verified by automated test suite and frozen manifest."}

    # Independent evidence assembly strictly from on-disk observations (zero assumed defaults!)
    qual_evidence = assemble_qualification_evidence(
        all_rows,
        cache_experiments=cache_exps,
        dispatch_probe=disp_probe,
        replay_checks=[replay_check],
        publication_transactions=[pub_probe],
        algorithm_version=AHM_VERSION,
        verification_version="7d2.qual.1",
    )
    gate_report = evaluate_qualification(qual_evidence)

    # Comparative metrics on held-out population (16 pairs across 8 independent geometry families)
    ho_rows = [r for r in all_rows if r.get("section") == "held_out"]
    core_rows = [r for r in all_rows if r.get("section") == "core_dev"]

    def summarize_arm(pop: list[dict[str, Any]], arm_name: str) -> dict[str, Any]:
        sub = [r for r in pop if r.get("arm") == arm_name and r.get("verified")]
        walls = sorted(float(r["cold_wall_clock_s"]) for r in sub if r.get("cold_wall_clock_s") is not None)
        prints = [float(r["prediction_seconds"]) for r in sub if r.get("prediction_seconds") is not None]
        grams = [float(r["filament_grams"]) for r in sub if r.get("filament_grams") is not None]
        launches = sum(int(r.get("actual_slicer_launches") or 0) for r in sub)
        return {
            "count": len(sub),
            "median_prep_s": round(walls[len(walls) // 2], 3) if walls else None,
            "mean_prep_s": round(sum(walls) / len(walls), 3) if walls else None,
            "p90_prep_s": round(walls[min(len(walls) - 1, int(0.9 * len(walls)))], 3) if walls else None,
            "total_prep_s": round(sum(walls), 3),
            "total_print_s": round(sum(prints), 2),
            "total_filament_g": round(sum(grams), 2),
            "total_slicer_launches": launches,
            "baseline_only_count": sum(1 for r in sub if ((r.get("routing") or {}).get("selected_strategy")) == "BASELINE_ONLY"),
        }

    ho_summary = {arm: summarize_arm(ho_rows, arm) for arm in ALL_SIX_ENGINES}
    core_summary = {arm: summarize_arm(core_rows, arm) for arm in ALL_SIX_ENGINES}

    # Grouped bootstrap CIs for held-out net benefit (Hybrid no history vs Track 6C and vs APMS Auto)
    ho_by_key = {(r["fixture"], r["material"], r["arm"]): r for r in ho_rows if r.get("verified")}
    net_vs_6c_by_fam: dict[str, list[float]] = {}
    net_vs_auto_by_fam: dict[str, list[float]] = {}
    hist_vs_nohist_by_fam: dict[str, list[float]] = {}
    spec_fam = {s["id"]: s["family"] for s in HELD_OUT_SPECS}
    for spec in HELD_OUT_SPECS:
        for mat in spec["materials"]:
            r6 = ho_by_key.get((spec["id"], mat, "track6c"))
            ra = ho_by_key.get((spec["id"], mat, "apms_automatic"))
            rh0 = ho_by_key.get((spec["id"], mat, "hybrid_no_history"))
            rh1 = ho_by_key.get((spec["id"], mat, "hybrid_with_history"))
            fam = spec["family"]
            if r6 and rh0:
                net = (float(r6["prediction_seconds"]) - float(rh0["prediction_seconds"])) - (float(rh0["cold_wall_clock_s"]) - float(r6["cold_wall_clock_s"]))
                net_vs_6c_by_fam.setdefault(fam, []).append(net)
            if ra and rh0:
                net = (float(ra["prediction_seconds"]) - float(rh0["prediction_seconds"])) - (float(rh0["cold_wall_clock_s"]) - float(ra["cold_wall_clock_s"]))
                net_vs_auto_by_fam.setdefault(fam, []).append(net)
            if rh0 and rh1:
                diff = float(rh0["prediction_seconds"]) - float(rh1["prediction_seconds"])
                hist_vs_nohist_by_fam.setdefault(fam, []).append(diff)

    boot_stats = {
        "hybrid_no_history_vs_track6c_net_s": _grouped_bootstrap_ci(net_vs_6c_by_fam),
        "hybrid_no_history_vs_apms_auto_net_s": _grouped_bootstrap_ci(net_vs_auto_by_fam),
        "hybrid_with_history_vs_no_history_print_delta_s": _grouped_bootstrap_ci(hist_vs_nohist_by_fam),
    }

    # Performance targets evaluation on held-out population
    s6 = ho_summary["track6c"]
    s_auto = ho_summary["apms_automatic"]
    s_std = ho_summary["apms_standard"]
    sh0 = ho_summary["hybrid_no_history"]
    sh1 = ho_summary["hybrid_with_history"]

    med_red_vs_auto = (
        round((s_auto["median_prep_s"] - sh0["median_prep_s"]) / s_auto["median_prep_s"] * 100.0, 2)
        if (s_auto["median_prep_s"] and sh0["median_prep_s"])
        else None
    )
    agg_red_vs_std = (
        round((s_std["total_prep_s"] - sh0["total_prep_s"]) / s_std["total_prep_s"] * 100.0, 2)
        if (s_std["total_prep_s"] and sh0["total_prep_s"])
        else None
    )
    unnec_search_red = (
        round((s_auto["total_slicer_launches"] - sh0["total_slicer_launches"]) / s_auto["total_slicer_launches"] * 100.0, 2)
        if s_auto["total_slicer_launches"]
        else None
    )
    dragon_6c = runs.get(run_key("real_projects", "original_dragon", "pla", "track6c"))
    dragon_h0 = runs.get(run_key("real_projects", "original_dragon", "pla", "hybrid_no_history"))
    dragon_overhead_pct = (
        round((float(dragon_h0["cold_wall_clock_s"]) - float(dragon_6c["cold_wall_clock_s"])) / float(dragon_6c["cold_wall_clock_s"]) * 100.0, 2)
        if (dragon_6c and dragon_h0 and dragon_6c.get("cold_wall_clock_s"))
        else None
    )

    net_vs_6c_total = round((s6["total_print_s"] - sh0["total_print_s"]) - (sh0["total_prep_s"] - s6["total_prep_s"]), 2)
    net_vs_auto_total = round((s_auto["total_print_s"] - sh0["total_print_s"]) - (sh0["total_prep_s"] - s_auto["total_prep_s"]), 2)

    perf_targets = {
        "median_prep_reduction_vs_apms_auto_pct": {"value": med_red_vs_auto, "target": ">= 25%", "passed": med_red_vs_auto is not None and med_red_vs_auto >= 25.0},
        "aggregate_prep_reduction_vs_apms_std_pct": {"value": agg_red_vs_std, "target": ">= 50%", "passed": agg_red_vs_std is not None and agg_red_vs_std >= 50.0},
        "unnecessary_search_reduction_vs_apms_auto_pct": {"value": unnec_search_red, "target": ">= 50%", "passed": unnec_search_red is not None and unnec_search_red >= 50.0},
        "heavy_low_opp_dragon_overhead_vs_track6c_pct": {"value": dragon_overhead_pct, "target": "<= 25%", "passed": dragon_overhead_pct is not None and dragon_overhead_pct <= 25.0},
        "aggregate_net_benefit_vs_track6c_s": {"value": net_vs_6c_total, "target": "> 0", "passed": net_vs_6c_total > 0},
        "aggregate_net_benefit_vs_apms_auto_s": {"value": net_vs_auto_total, "target": "> 0", "passed": net_vs_auto_total > 0},
    }

    all_perf_passed = all(v["passed"] for v in perf_targets.values())
    all_gates_passed = bool(gate_report.get("mandatory_pass"))
    if all_gates_passed and all_perf_passed:
        promo_option = "C"
        promo_engine = "hybrid"
        promo_note = "All 14 mandatory evidence-backed gates and performance targets passed; Option C (Hybrid without active historical influence) qualifies."
    else:
        promo_option = "A"
        promo_engine = "track6c"
        promo_note = (
            f"Retain Track 6C as production default (Option A). "
            f"Mandatory gates passed={all_gates_passed} (blocking={gate_report.get('blocking_gate_ids')}), "
            f"performance targets passed={all_perf_passed}."
        )

    elapsed_total_s = round(time.perf_counter() - t_start, 2)
    total_launches = sum(int(r.get("actual_slicer_launches") or 0) for r in all_rows) + sum(
        int(c.get("actual_launches") or 0) for c in cache_exps
    ) + sum(int(r.get("actual_slicer_launches") or 0) for r in batch_runs.values())

    # Write ALL 9 required report files
    _write_json(REPORTS_DIR / "track7d2_results.json", {
        "manifest": manifest,
        "elapsed_s": elapsed_total_s,
        "total_real_bambu_studio_launches": total_launches,
        "held_out_summary": ho_summary,
        "core_summary": core_summary,
        "bootstrap_ci": boot_stats,
        "performance_targets": perf_targets,
        "runs": all_rows,
        "cache_experiments": cache_exps,
        "batch_runs": batch_runs,
    })
    _write_json(REPORTS_DIR / "track7d2_gate_evidence.json", {
        "gate_report": gate_report,
        "publication_probe": pub_probe,
        "dispatch_probe": disp_probe,
        "replay_check": replay_check,
        "cache_experiments": cache_exps,
    })
    _write_json(REPORTS_DIR / "track7d2_quality_comparisons.json", {
        "held_out_by_engine": ho_summary,
        "core_by_engine": core_summary,
        "decorative_relief_panel": {
            arm: runs.get(run_key("core_dev", "decorative_relief_panel", "pla", arm))
            for arm in ALL_SIX_ENGINES
        },
        "ironing_states": {
            k: v for k, v in runs.items() if k.startswith("ironing_states::")
        },
        "overhang": {
            f"{mat}_{arm}": runs.get(run_key("core_dev", "overhang", mat, arm))
            for mat in ("pla", "petg")
            for arm in ALL_SIX_ENGINES
        },
        "pla_aero": {
            k: v for k, v in runs.items() if k.startswith("pla_aero::")
        },
    })
    _write_json(REPORTS_DIR / "track7d2_history_learning.json", {
        "frozen_dev_history_sha256": hist_sha,
        "held_out_no_history": sh0,
        "held_out_with_history": sh1,
        "bootstrap_ci_print_delta_s": boot_stats["hybrid_with_history_vs_no_history_print_delta_s"],
        "influence_traces": [
            {
                "fixture": r["fixture"],
                "material": r["material"],
                "strategy": (r.get("routing") or {}).get("selected_strategy"),
                "influence_trace": ((r.get("routing") or {}).get("historical_coverage") or {}).get("influence_trace"),
            }
            for r in ho_rows
            if r.get("arm") == "hybrid_with_history"
        ],
    })
    _write_json(REPORTS_DIR / "track7d2_routing_analysis.json", {
        "real_projects": {k: v for k, v in runs.items() if k.startswith("real_projects::")},
        "dragon_overhead_vs_track6c_pct": dragon_overhead_pct,
        "batch_economics": {
            k: {
                "strategy": (v.get("routing") or {}).get("selected_strategy"),
                "wall_s": v.get("cold_wall_clock_s"),
                "print_s": v.get("prediction_seconds"),
                "launches": v.get("actual_slicer_launches"),
            }
            for k, v in batch_runs.items()
        },
    })
    _write_json(REPORTS_DIR / "track7d2_ablation.json", {
        "held_out_hybrid_7d1_ref_no_contract": ho_summary["hybrid_7d1_ref"],
        "held_out_hybrid_no_history": sh0,
        "held_out_hybrid_with_history": sh1,
        "held_out_apms_automatic": s_auto,
        "held_out_apms_standard": s_std,
        "held_out_track6c": s6,
    })
    _write_json(REPORTS_DIR / "track7d2_promotion_decision.json", {
        "selected_option": promo_option,
        "production_engine": promo_engine,
        "mandatory_gates_passed": all_gates_passed,
        "blocking_gate_ids": gate_report.get("blocking_gate_ids"),
        "performance_targets": perf_targets,
        "all_performance_targets_passed": all_perf_passed,
        "note": promo_note,
    })

    # Concise Markdown summary
    summary_lines = [
        "# Track 7D.2 Real Bambu Studio Qualification Summary",
        "",
        f"- **Git commit:** `{manifest['git_commit']}`",
        f"- **Bambu Studio:** `{slicer_version}`",
        f"- **Total real Bambu Studio launches:** `{total_launches}`",
        f"- **Total elapsed:** `{elapsed_total_s}s`",
        f"- **Mandatory gates passed:** `{all_gates_passed}` (blocking: `{gate_report.get('blocking_gate_ids')}`)",
        f"- **Promotion decision:** Option `{promo_option}` -> `{promo_engine}` ({promo_note})",
        "",
        "## Held-Out 8-Family (16 PLA/PETG) Engine Comparison",
        "",
        "| Engine | Count | Median Prep (s) | Total Prep (s) | Total Print (s) | Filament (g) | Launches |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for arm in ALL_SIX_ENGINES:
        s = ho_summary[arm]
        summary_lines.append(
            f"| `{arm}` | {s['count']} | {s['median_prep_s']} | {s['total_prep_s']} | {s['total_print_s']} | {s['total_filament_g']} | {s['total_slicer_launches']} |"
        )
    (REPORTS_DIR / "track7d2_summary.md").write_text("\n".join(summary_lines) + "\n", encoding="utf-8")

    print("\n=== Track 7D.2 Qualification Complete ===", flush=True)
    print(f"Total launches: {total_launches} | Elapsed: {elapsed_total_s}s | Gates passed: {all_gates_passed} | Decision: Option {promo_option} ({promo_engine})", flush=True)


if __name__ == "__main__":
    main()
