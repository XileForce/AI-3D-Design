"""Windows workstation validation harness for Track 7 / 7A.1.

This does not start a print. It records what this machine can actually see.
Cloud results (including MOCK_VERIFIED runs) are not a substitute for a real
Bambu Studio run on the H2D workstation.
"""

from __future__ import annotations

import argparse
import json
import platform
import time
import tracemalloc
from pathlib import Path
from typing import Any, Callable

from studio.bambu import discover_studio
from studio.intent import DesignBrief
from studio.optimizer.benchmark import run_benchmark_suite
from studio.optimizer.compiler import compile_configuration
from studio.optimizer.contract import effort_budget, fingerprint
from studio.optimizer.flags import APMS_VERSION, PRODUCTION_ENGINE, PROMOTION_STATUS
from studio.optimizer.search import run_apms
from studio.optimizer.space import propose_candidates
from studio.optimizer.track7a_bench import run_track7a_suite
from studio.paths import projects_dir, workspace_root
from studio.qualification.fixtures import build_fixtures, optional_local_projects
from studio.slicer import file_sha256, slice_artifact
_ORIG_SLICE_ARTIFACT = slice_artifact

FIXTURES = (
    "projects/samples/mounting_bracket",
    "projects/samples/lidded_enclosure",
    "projects/samples/rounded_tray",
    "projects/demos/display_sculpture_base",
    "projects/demos/xbox_controller_stand",
)

SMOKE_FIXTURES = (
    "flat_plaque",
    "functional_bracket",
    "bridge",
    "support_free_corrected",
    "unsupported_island",
)


def _fixture_status(root: Path) -> list[dict[str, Any]]:
    rows = []
    for relative in FIXTURES:
        path = root / relative
        rows.append({
            "path": relative,
            "present": path.is_dir(),
            "has_design": (path / "src" / "design.py").is_file(),
            "note": "Build and slice this fixture on the workstation. Do not treat a missing cloud export as a failure of the fixture.",
        })
    saturn = projects_dir() / "saturn_v_180_petg"
    rows.append({
        "path": "projects/saturn_v_180_petg",
        "present": saturn.is_dir(),
        "note": "Original and corrected F-1 clusters live in this local project when it is present. The cloud checkout does not carry those meshes.",
    })
    return rows


def _classify_rejection_code(reason: str | None) -> str | None:
    if not reason:
        return None
    low = str(reason).lower()
    if "floating_region" in low:
        return "floating_region"
    if "strict_support_free geometry" in low:
        return "strict_support_free_geometry_blocker"
    if "strict_support_free" in low:
        return "strict_support_free_violation"
    if "missing" in low or "filenotfounderror" in low or "not found" in low:
        return "missing_profile"
    if "executable" in low or "exited with code" in low:
        return "executable_error"
    return "slicer_exception"


def _base_config(fixture_name: str, objective: str = "balanced", material: str = "pla") -> dict[str, Any]:
    support_policy = (
        "strict_support_free"
        if fixture_name in {"support_free_corrected", "unsupported_island", "original_f1_engine_cluster", "corrected_f1_engine_cluster"}
        else "automatic"
    )
    raw = {
        "material": material,
        "filament_variant": "Generic PETG" if material == "petg" else "Bambu PLA Basic",
        "nozzle_mm": 0.4,
        "layer_height_mm": 0.20,
        "wall_loops": 4,
        "top_shell_layers": 5,
        "bottom_shell_layers": 4,
        "infill_density_pct": 20,
        "infill_pattern": "gyroid",
        "seam_position": "aligned",
        "brim_type": "auto_brim",
        "support_strategy": "none",
        "supports": False,
        "support_policy": support_policy,
        "objective": objective,
        "locked_structural": None,
        "advanced_settings": {
            "overrides": {
                "ironing_type": "no ironing",
                "enable_wrapping_detection": "1",
                "interlocking_beam": "0",
                "wall_generator": "classic",
            }
        },
        "process_settings": [
            {"key": "layer_height", "value": "0.20", "status": "supported"},
            {"key": "wall_loops", "value": "4", "status": "supported"},
            {"key": "top_shell_layers", "value": "5", "status": "supported"},
            {"key": "sparse_infill_density", "value": "20%", "status": "supported"},
        ],
    }
    compiled = compile_configuration(raw, {"family": "baseline", "name": "baseline"})
    compiled["baseline_shell_thickness_mm"] = dict(compiled["shell_thickness_mm"])
    return compiled


def _workstation_printer_config(material: str) -> dict[str, Any]:
    from studio.printer_intelligence import default_printer_config

    cfg = default_printer_config()
    cfg["nozzles"] = {
        "left": {"diameter_mm": 0.4, "material": "tungsten_carbide", "flow_variant": "standard", "provenance": "reported"},
        "right": {"diameter_mm": 0.4, "material": "hardened_steel", "flow_variant": "high_flow", "provenance": "reported"},
    }
    cfg["build_plate"] = {"selected": "Textured PEI Plate", "reported": "Textured PEI Plate", "provenance": "reported", "requires_user_selection": False}
    tray = (
        {"slot": 1, "occupied": True, "material": "PETG", "brand": "Generic PETG", "color": "#FFFFFF"}
        if material == "petg"
        else {"slot": 1, "occupied": True, "material": "PLA", "brand": "Bambu PLA Basic", "color": "#FFFFFF"}
    )
    cfg["ams_units"] = [{"ams_id": "0", "trays": [tray]}]
    return cfg


def _production_plan_and_blockers(
    project_dir: Path,
    mesh_path: Path,
    geometry_sha: str,
    fixture_name: str,
    *,
    material: str = "pla",
    objective: str = "balanced",
) -> tuple[DesignBrief, dict[str, Any], list[str]]:
    from studio.assessment import assess
    from studio.planner import plan_purpose_driven_manufacturing

    support_policy = (
        "strict_support_free"
        if fixture_name in {"support_free_corrected", "unsupported_island", "original_f1_engine_cluster", "corrected_f1_engine_cluster"}
        else "automatic"
    )
    brief = DesignBrief(
        description=f"qualification {fixture_name}",
        material=material,
        manufacturing_objective=objective,
        support_policy=support_policy,
    )
    pcfg = _workstation_printer_config(material)
    initial_plan = plan_purpose_driven_manufacturing(brief, pcfg, objective=objective)
    initial_cfg = compile_configuration(initial_plan["manufacturing_configuration"], {"family": "track6c", "name": "track6c"})
    evidence = assess(project_dir, mesh_path, geometry_sha, initial_cfg)
    final_plan = plan_purpose_driven_manufacturing(brief, pcfg, objective=objective, printability=evidence)
    compiled = compile_configuration(final_plan["manufacturing_configuration"], {"family": "track6c", "name": "track6c"})
    fv = final_plan["manufacturing_configuration"].get("filament_variant")
    if material == "petg" and (not fv or str(fv).lower() == "petg"):
        fv = "Generic PETG"
    compiled["filament_variant"] = fv or ("Generic PETG" if material == "petg" else "Bambu PLA Basic")
    compiled["baseline_shell_thickness_mm"] = dict(compiled["shell_thickness_mm"])
    blockers = list(evidence.get("blockers") or [])
    return brief, compiled, blockers


def _external_profile_digest(materials: tuple[str, ...], slicer_version: str | None, pipeline: str, cache_mode: str) -> str:
    """Hash resolved H2D profiles, assessment version, and optimizer version so stale checkpoints invalidate."""
    from studio.assessment import VERSION as ASSESS_VER
    from studio.slicer import resolve_h2d_profiles

    resolved: dict[str, Any] = {}
    for mat in materials:
        try:
            prof = resolve_h2d_profiles(
                nozzle_mm=0.4,
                layer_height=0.20,
                material=mat,
                manufacturing_config={"nozzle_mm": 0.4, "layer_height_mm": 0.20, "material": mat, "filament_variant": "Generic PETG" if mat == "petg" else "Bambu PLA Basic", "supports": False},
            )
            resolved[mat] = prof.get("settings_fingerprint")
        except Exception:
            resolved[mat] = "unavailable"
    return fingerprint({
        "resolved_profiles": resolved,
        "assessment_version": ASSESS_VER,
        "apms_version": APMS_VERSION,
        "slicer_version": slicer_version,
        "pipeline": pipeline,
        "cache_mode": cache_mode,
        "materials": list(materials),
    })


def _run_slice_arm(
    project_dir: Path,
    mesh_path: Path,
    fixture_name: str,
    arm: str,
    *,
    budget: int | None = None,
    material: str = "pla",
    pipeline: str = "production",
    cache_mode: str = "cold",
    profile_digest: str | None = None,
    execution_kind: str = "real_bambu_studio",
    slicer_version: str | None = None,
    executor: Any = None,
    slicer_fn: Callable[..., dict[str, Any]] | None = None,
    history_path: Path | None = None,
    history_provenance: str = "development_experiment",
    exclude_fixture_ids: set[str] | None = None,
    print_quantity: int = 1,
    brief_override: DesignBrief | None = None,
    ablate: dict[str, bool] | None = None,
) -> dict[str, Any]:
    geometry_sha = file_sha256(mesh_path)
    slice_call = slicer_fn or slice_artifact
    started = time.perf_counter()

    if pipeline == "production":
        t_plan = time.perf_counter()
        brief, base, blockers = _production_plan_and_blockers(
            project_dir, mesh_path, geometry_sha, fixture_name, material=material, objective="balanced"
        )
        if brief_override is not None:
            brief = brief_override
        planning_s = round(time.perf_counter() - t_plan, 4)
    else:
        support_policy = (
            "strict_support_free"
            if fixture_name in {"support_free_corrected", "unsupported_island", "original_f1_engine_cluster", "corrected_f1_engine_cluster"}
            else "automatic"
        )
        brief = DesignBrief(description=f"qualification {fixture_name}", material=material, manufacturing_objective="balanced", support_policy=support_policy)
        base = _base_config(fixture_name, objective="balanced", material=material)
        blockers = []
        planning_s = 0.0

    # Isolated cache directory per arm when cache_mode == "cold" so Track 6C and APMS never share cache
    arm_dir = (project_dir / arm) if cache_mode == "cold" else project_dir
    arm_dir.mkdir(parents=True, exist_ok=True)
    features = {"blockers": blockers}
    expected_policy = base.get("support_policy", "automatic")

    def _provenance(cfg_fp: str | None, max_trials: int = 1, *, launches: int = 0, hits: int = 0) -> dict[str, Any]:
        return {
            "execution_kind": execution_kind,
            "slicer_version": slicer_version,
            "apms_version": APMS_VERSION,
            "pipeline": pipeline,
            "cache_mode": cache_mode,
            "material": material,
            "max_trials": max_trials,
            "actual_slicer_launches": launches,
            "cache_hits": hits,
            "planning_s": planning_s,
            "profile_content_digest": profile_digest,
            "profile_fingerprint": base.get("configuration_fingerprint"),
            "config_fingerprint": cfg_fp,
            "geometry_sha256": geometry_sha,
            "geometry_blockers": blockers,
        }

    # True end-to-end prepare_project() pathway for production real-slicer runs (when slice_artifact is not monkeypatched)
    if pipeline == "production" and slicer_fn is None and executor is None and slice_artifact is _ORIG_SLICE_ARTIFACT and arm in {"track6c", "apms_quick", "apms_standard", "apms_exceptional", "apms_automatic", "hybrid_7d1_ref", "hybrid_no_history", "hybrid_with_history"}:
        import shutil
        import trimesh
        from studio.fingerprint import manufacturing_fingerprint
        from studio.manifest import write_manifest
        from studio.manufacturing import prepare_project
        from studio.optimizer.geometry import analyze_mesh

        e2e_proj = arm_dir / "e2e_project"
        (e2e_proj / "exports" / "stl").mkdir(parents=True, exist_ok=True)
        (e2e_proj / "exports" / "3mf").mkdir(parents=True, exist_ok=True)
        (e2e_proj / "reports").mkdir(parents=True, exist_ok=True)
        dest_stl = e2e_proj / "exports" / "stl" / f"{fixture_name}.stl"
        shutil.copy2(mesh_path, dest_stl)
        val_path = e2e_proj / "reports" / "mesh_validation.json"
        val_path.write_text(json.dumps({"readiness": "GEOMETRY_VALIDATED", "revision": "r1"}), encoding="utf-8")
        write_manifest(
            e2e_proj,
            {
                "name": f"{fixture_name}_{arm}",
                "project_type": "cad",
                "published_revision": "r1",
                "published_readiness": "GEOMETRY_VALIDATED",
                "materials": [material],
                "manufacturing_artifact": f"exports/stl/{fixture_name}.stl",
                "manufacturing_checksum": geometry_sha,
                "validation": "reports/mesh_validation.json",
                "validation_checksum": file_sha256(val_path),
                "published_manufacturing_fingerprint": manufacturing_fingerprint(),
            },
        )
        effort_name = "standard" if arm == "track6c" else (
            "automatic" if arm in {"hybrid_7d1_ref", "hybrid_no_history", "hybrid_with_history"} else arm.replace("apms_", "").replace("hybrid_", "")
        )
        eff_budget = effort_budget(effort_name, max_trials=budget) if budget is not None else effort_budget(effort_name)
        eng_name = "track6c" if arm == "track6c" else ("hybrid" if arm.startswith("hybrid") else "apms")
        enable_hist = arm not in {"hybrid_no_history"}
        run_ablate = dict(ablate or {})
        if arm == "hybrid_7d1_ref":
            run_ablate["disable_quality_contract"] = True
        if print_quantity > 1:
            brief.print_quantity = int(print_quantity)
            brief.expected_production_quantity = int(print_quantity)
            brief.expected_repeat_jobs = int(print_quantity)
        from studio.slicer_telemetry import slicer_telemetry_scope
        from studio.optimizer.evidence_collector import collect_project_evidence
        with slicer_telemetry_scope(purpose=f"qualification:{pipeline}:{arm}") as t_sess:
            try:
                rep = prepare_project(
                    e2e_proj,
                    brief,
                    force=(cache_mode == "cold"),
                    allow_correction=False,
                    manufacturing_engine=eng_name,
                    manufacturing_effort=effort_name,
                    max_trials=None if arm == "track6c" else (budget if budget is not None else None),
                    enable_history=enable_hist,
                    persist_history=enable_hist,
                    history_path=history_path,
                    history_provenance=history_provenance,
                    exclude_fixture_ids=exclude_fixture_ids,
                    fixture_id=fixture_name,
                    ablate=run_ablate or None,
                )
                stats = rep.get("stats") or {}
                applied = rep.get("applied_settings") or {}
                toolpaths = rep.get("toolpath_inspection") or {}
                opt = rep.get("optimization") or {}
                opt_budget = opt.get("budget") or {}
                verified = bool(rep.get("verified"))
                t_sum = t_sess.summary()
                launches = int(t_sum["total_real_launches"])
                hits = int(t_sum["cache_hits"])
                observed = collect_project_evidence(e2e_proj)
                return {
                    "fixture": fixture_name,
                    "arm": arm,
                    "e2e_project_dir": str(e2e_proj),
                    "slicing_performed": launches > 0 or bool(rep.get("cached")) or t_sum["mock_evaluations"] > 0,
                    "verified": verified,
                    "prediction_seconds": stats.get("prediction_seconds"),
                    "filament_grams": stats.get("filament_grams"),
                    "applied_settings_ok": bool(applied.get("ok")),
                    "toolpath_support_segments": toolpaths.get("support_extrusion_segments"),
                    "toolpath_ironing_segments": toolpaths.get("ironing_extrusion_segments"),
                    "cold_wall_clock_s": round(time.perf_counter() - started, 4),
                    "new_trials": opt_budget.get("new_trials"),
                    "reused_trials": opt_budget.get("reused"),
                    "stopping_reason": opt.get("stopping_reason"),
                    "optimization_summary": opt.get("optimization_summary"),
                    "routing": opt.get("routing"),
                    "quality_contract": rep.get("quality_contract") or opt.get("quality_contract"),
                    "quality_tradeoffs": opt.get("quality_tradeoffs") or [],
                    "savings_accounting": opt.get("savings_accounting") or {},
                    "observed_evidence": observed,
                    "telemetry_summary": t_sum,
                    "rejection_code": None if verified else "verification_failed",
                    "rejection_reason": None if verified else "verification_failed",
                    "warnings": list(rep.get("slicer_warnings") or []),
                    **_provenance(rep.get("settings_fingerprint"), max_trials=1 if arm == "track6c" else int(eff_budget["max_trials"]), launches=launches, hits=hits),
                }
            except Exception as exc:
                reason = str(exc)
                strict_blocking = [
                    b for b in blockers
                    if any(tok in str(b) for tok in ("floating_region", "horizontal_lip", "shallow_overhang", "unsupported_horizontal"))
                ]
                if expected_policy == "strict_support_free" and strict_blocking:
                    reason = f"strict_support_free geometry review required: {', '.join(strict_blocking)}"
                t_sum = t_sess.summary()
                return {
                    "fixture": fixture_name,
                    "arm": arm,
                    "slicing_performed": t_sum["total_real_launches"] > 0,
                    "verified": False,
                    "prediction_seconds": None,
                    "filament_grams": None,
                    "applied_settings_ok": False,
                    "toolpath_support_segments": None,
                    "toolpath_ironing_segments": None,
                    "cold_wall_clock_s": round(time.perf_counter() - started, 4),
                    "telemetry_summary": t_sum,
                    "rejection_code": _classify_rejection_code(reason),
                    "rejection_reason": reason,
                    "warnings": [],
                    **_provenance(base.get("configuration_fingerprint"), max_trials=1 if arm == "track6c" else int(eff_budget["max_trials"]), launches=int(t_sum["total_real_launches"]), hits=int(t_sum["cache_hits"])),
                }

    # In production mode, strict_support_free rejects unprintable floating/lip/overhang geometry before slicing
    strict_blocking = [
        b for b in blockers
        if any(tok in str(b) for tok in ("floating_region", "horizontal_lip", "shallow_overhang", "unsupported_horizontal"))
    ]
    if pipeline == "production" and expected_policy == "strict_support_free" and strict_blocking:
        reason = f"strict_support_free geometry review required: {', '.join(strict_blocking)}"
        return {
            "fixture": fixture_name,
            "arm": arm,
            "slicing_performed": False,
            "verified": False,
            "prediction_seconds": None,
            "filament_grams": None,
            "applied_settings_ok": False,
            "toolpath_support_segments": None,
            "toolpath_ironing_segments": None,
            "cold_wall_clock_s": round(time.perf_counter() - started, 4),
            "warm_wall_clock_s": None,
            "rejection_code": _classify_rejection_code(reason),
            "rejection_reason": reason,
            "warnings": [],
            **_provenance(base.get("configuration_fingerprint"), max_trials=1 if arm == "track6c" else int(effort_budget(arm.replace("apms_", ""), max_trials=budget)["max_trials"])),
        }

    def _invoke(cfg: dict[str, Any], force: bool = True) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "artifact_path": mesh_path,
            "manufacturing_config": cfg,
            "support_policy": cfg.get("support_policy"),
            "force": force,
            "update_project": False,
        }
        if slicer_fn is None and executor is not None:
            kwargs["executor"] = executor
        return slice_call(arm_dir, **kwargs)

    if arm == "track6c":
        try:
            rep = _invoke(base, force=(cache_mode == "cold"))
            stats = rep.get("stats") or {}
            applied = rep.get("applied_settings") or {}
            toolpaths = rep.get("toolpath_inspection") or {}
            verified = bool(rep.get("verified"))
            reason = None if verified else rep.get("error") or "verification_failed"
            return {
                "fixture": fixture_name,
                "arm": arm,
                "slicing_performed": True,
                "verified": verified,
                "prediction_seconds": stats.get("prediction_seconds"),
                "filament_grams": stats.get("filament_grams"),
                "applied_settings_ok": bool(applied.get("ok")),
                "toolpath_support_segments": toolpaths.get("support_extrusion_segments"),
                "toolpath_ironing_segments": toolpaths.get("ironing_extrusion_segments"),
                "cold_wall_clock_s": round(time.perf_counter() - started, 4),
                "warm_wall_clock_s": None,
                "rejection_code": _classify_rejection_code(reason),
                "rejection_reason": reason,
                "warnings": list(rep.get("warnings") or []),
                **_provenance(base.get("configuration_fingerprint"), max_trials=1, launches=0 if rep.get("cached") else 1, hits=1 if rep.get("cached") else 0),
            }
        except Exception as exc:
            reason = str(exc)
            strict_blocking = [
                b for b in blockers
                if any(tok in str(b) for tok in ("floating_region", "horizontal_lip", "shallow_overhang", "unsupported_horizontal"))
            ]
            if expected_policy == "strict_support_free" and strict_blocking:
                reason = f"strict_support_free geometry review required: {', '.join(strict_blocking)}"
            return {
                "fixture": fixture_name,
                "arm": arm,
                "slicing_performed": True,
                "verified": False,
                "prediction_seconds": None,
                "filament_grams": None,
                "applied_settings_ok": False,
                "toolpath_support_segments": None,
                "toolpath_ironing_segments": None,
                "cold_wall_clock_s": round(time.perf_counter() - started, 4),
                "warm_wall_clock_s": None,
                "rejection_code": _classify_rejection_code(reason),
                "rejection_reason": reason,
                "warnings": [],
                **_provenance(base.get("configuration_fingerprint"), max_trials=1),
            }

    effort_name = arm.replace("apms_", "")
    eff_budget = effort_budget(effort_name, max_trials=budget) if budget is not None else effort_budget(effort_name)
    proposals = propose_candidates(base, brief, features)["proposals"]

    eval_errors: list[str] = []

    def evaluate(cfg: dict[str, Any]) -> dict[str, Any]:
        try:
            rep = _invoke(cfg, force=False)
        except Exception as exc:
            eval_errors.append(str(exc))
            return {
                "verified": False,
                "error": str(exc),
                "stats": {},
                "toolpath_inspection": None,
                "applied_settings": None,
                "fidelity": "provisional",
            }
        return {
            "verified": bool(rep.get("verified")),
            "stats": rep.get("stats") or {},
            "toolpath_inspection": rep.get("toolpath_inspection"),
            "applied_settings": rep.get("applied_settings") if isinstance(rep.get("applied_settings"), dict) else None,
            "report": rep,
            "fidelity": "provisional",
        }

    ctx = fingerprint({"fixture": fixture_name, "arm": arm, "material": material, "pipeline": pipeline, "cache_mode": cache_mode, "geometry_sha256": geometry_sha, "algorithm": APMS_VERSION})
    res = run_apms(
        proposals,
        evaluate,
        objective="balanced",
        budget=eff_budget,
        brief=brief,
        features=features,
        project=arm_dir,
        context_fingerprint=ctx,
    )
    selected = res.get("selected") or {}
    obj = selected.get("objectives") or {}
    sel_fp = selected.get("fingerprint")
    sel_rep = selected.get("report") or {}
    if not sel_rep:
        for alt in res.get("alternatives") or []:
            if alt.get("fingerprint") == sel_fp and isinstance(alt.get("report"), dict):
                sel_rep = alt["report"]
                break
    applied = sel_rep.get("applied_settings") or {}
    toolpaths = sel_rep.get("toolpath_inspection") or {}
    verified = bool(selected.get("verified"))
    if verified:
        reason = None
    elif eval_errors:
        reason = eval_errors[0]
    else:
        reason = res.get("reason") or "constraints_unmet"
    return {
        "fixture": fixture_name,
        "arm": arm,
        "slicing_performed": True,
        "verified": verified,
        "prediction_seconds": (obj.get("time_s") or {}).get("value"),
        "filament_grams": (obj.get("material_g") or {}).get("value"),
        "applied_settings_ok": bool(applied.get("ok")) if applied else None,
        "toolpath_support_segments": toolpaths.get("support_extrusion_segments") if toolpaths else None,
        "toolpath_ironing_segments": toolpaths.get("ironing_extrusion_segments") if toolpaths else None,
        "cold_wall_clock_s": round(time.perf_counter() - started, 4),
        "new_trials": (res.get("budget") or {}).get("new_trials"),
        "reused_trials": (res.get("budget") or {}).get("reused"),
        "stopping_reason": res.get("stopping_reason"),
        "rejection_code": _classify_rejection_code(reason),
        "rejection_reason": reason,
        "warnings": [],
        **_provenance(sel_fp, max_trials=int(eff_budget["max_trials"])),
    }


def _render_markdown(report: dict[str, Any]) -> str:
    lines = [
        f"# Track 7A.1 Workstation Qualification Report ({report['mode']})",
        "",
        f"- **Promotion status:** `{report['promotion_status']}`",
        f"- **Production engine:** `{report['production_engine']}`",
        f"- **Bambu Studio installed:** `{report['bambu_studio']['installed']}` (version: `{report['bambu_studio']['version']}`)",
        f"- **Slicing performed:** `{report['bambu_studio']['slicing_performed']}`",
        f"- **Slicer status:** `{report['statuses'].get('slicer_run')}`",
        f"- **Real slicer verified:** `{report['statuses'].get('real_slicer_verified')}`",
        f"- **Resumed from checkpoint:** `{report.get('resumed_from_checkpoint', False)}`",
        f"- **Print job started:** `{report['print_job_started']}`",
        "",
    ]
    runs = report.get("slicing_runs") or []
    if runs:
        lines.extend([
            "## Comparative Slicing Results",
            "",
            "| Fixture | Arm | Verified | Time (s) | Mass (g) | Applied OK | Support Segs | Rejection / Note |",
            "|---|---|---|---:|---:|---|---:|---|",
        ])
        for row in runs:
            lines.append(
                f"| `{row['fixture']}` (`{row.get('material', 'pla')}`) | `{row['arm']}` (cap={row.get('max_trials', '?')}) | `{row['verified']}` | "
                f"{row.get('prediction_seconds') or '-'} | {row.get('filament_grams') or '-'} | "
                f"{row.get('applied_settings_ok')} | {row.get('toolpath_support_segments')} | "
                f"{row.get('rejection_code') or row.get('rejection_reason') or 'ok'} |"
            )
        lines.append("")
    return "\n".join(lines)


def run_harness(
    report_path: Path,
    budget: int | None = None,
    mode: str = "preflight",
    resume: bool = False,
    *,
    pipeline: str = "production",
    cache_mode: str = "cold",
    materials: tuple[str, ...] = ("pla",),
    include_local_models: bool = False,
    executor: Any = None,
    slicer: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    tracemalloc.start()
    started = time.perf_counter()
    studio = discover_studio()
    executable = studio.get("executable")
    installed = bool(executable and Path(str(executable)).is_file())
    is_mock = executor is not None or slicer is not None
    can_slice = installed or is_mock
    execution_kind = "mock" if is_mock else "real_bambu_studio"
    slicer_ver = "mock" if is_mock else (studio.get("version") if installed else None)
    prof_digest = _external_profile_digest(materials, slicer_ver, pipeline, cache_mode)

    benchmark = run_benchmark_suite(budget or 8)
    bench7a = run_track7a_suite(seeds=(0, 1), held_out=(100, 101), include_challengers=False)
    work_dir = report_path.parent / "qualification_work"
    procedural = build_fixtures(work_dir / "fixtures")
    local_optional = optional_local_projects()

    slicing_runs: list[dict[str, Any]] = []
    state_path = report_path.with_suffix(".state.json")
    completed_map: dict[str, dict[str, Any]] = {}
    resumed_from_checkpoint = False
    checkpoint_invalidated_reason: str | None = None
    skipped_completed = 0

    if resume and state_path.is_file():
        try:
            saved = json.loads(state_path.read_text(encoding="utf-8"))
            mismatch = None
            if saved.get("mode") != mode:
                mismatch = f"mode mismatch ({saved.get('mode')} != {mode})"
            elif saved.get("execution_kind") != execution_kind:
                mismatch = f"execution_kind mismatch ({saved.get('execution_kind')} != {execution_kind})"
            elif saved.get("slicer_version") != slicer_ver:
                mismatch = f"slicer_version mismatch ({saved.get('slicer_version')} != {slicer_ver})"
            elif saved.get("apms_version") != APMS_VERSION:
                mismatch = f"apms_version mismatch ({saved.get('apms_version')} != {APMS_VERSION})"
            elif saved.get("pipeline") != pipeline:
                mismatch = f"pipeline mismatch ({saved.get('pipeline')} != {pipeline})"
            elif saved.get("cache_mode") != cache_mode:
                mismatch = f"cache_mode mismatch ({saved.get('cache_mode')} != {cache_mode})"
            elif saved.get("profile_content_digest") != prof_digest:
                mismatch = "profile_content_digest mismatch (external H2D profile, assessment, or optimizer changed)"
            elif saved.get("budget_override") != budget:
                mismatch = f"budget_override mismatch ({saved.get('budget_override')} != {budget})"

            if mismatch:
                checkpoint_invalidated_reason = mismatch
                completed_map = {}
            elif isinstance(saved.get("completed"), dict):
                completed_map = dict(saved["completed"])
                resumed_from_checkpoint = True
        except (OSError, json.JSONDecodeError):
            completed_map = {}

    slicing_performed = False
    if mode in {"smoke", "full"} and can_slice:
        slicing_performed = True
        target_names = list(SMOKE_FIXTURES if mode == "smoke" else tuple(r["name"] for r in procedural if r.get("path")))
        arms = ("track6c", "apms_quick", "apms_standard") if mode == "smoke" else ("track6c", "apms_quick", "apms_standard", "apms_exceptional")
        fixture_by_name = {r["name"]: r for r in procedural if r.get("path")}
        local_by_name = {r["name"]: r for r in local_optional if r.get("present") and r.get("path")}

        run_targets: list[tuple[str, Path, str]] = []
        for fname in target_names:
            finfo = fixture_by_name.get(fname)
            if not finfo:
                continue
            for mat in materials:
                run_targets.append((fname, Path(finfo["path"]), mat))
        if include_local_models:
            for lname, linfo in local_by_name.items():
                run_targets.append((lname, Path(linfo["path"]), str(linfo.get("material") or "pla")))

        for fname, mesh_path, mat in run_targets:
            mesh_sha = file_sha256(mesh_path)
            proj_dir = work_dir / "runs" / f"{fname}_{mat}"
            proj_dir.mkdir(parents=True, exist_ok=True)
            for arm in arms:
                key = f"{fname}::{arm}" if (len(materials) == 1 and mat == materials[0] and not include_local_models) else f"{fname}::{mat}::{arm}"
                cached_row = completed_map.get(key)
                if (
                    isinstance(cached_row, dict)
                    and cached_row.get("execution_kind") == execution_kind
                    and cached_row.get("slicer_version") == slicer_ver
                    and cached_row.get("geometry_sha256") == mesh_sha
                    and cached_row.get("pipeline") == pipeline
                    and cached_row.get("cache_mode") == cache_mode
                    and cached_row.get("profile_content_digest") == prof_digest
                    and cached_row.get("material") == mat
                ):
                    slicing_runs.append(cached_row)
                    skipped_completed += 1
                    continue
                row = _run_slice_arm(
                    proj_dir,
                    mesh_path,
                    fname,
                    arm,
                    budget=budget,
                    material=mat,
                    pipeline=pipeline,
                    cache_mode=cache_mode,
                    profile_digest=prof_digest,
                    execution_kind=execution_kind,
                    slicer_version=slicer_ver,
                    executor=executor,
                    slicer_fn=slicer,
                )
                slicing_runs.append(row)
                completed_map[key] = row
                state_path.parent.mkdir(parents=True, exist_ok=True)
                state_path.write_text(
                    json.dumps(
                        {
                            "mode": mode,
                            "execution_kind": execution_kind,
                            "slicer_version": slicer_ver,
                            "apms_version": APMS_VERSION,
                            "pipeline": pipeline,
                            "cache_mode": cache_mode,
                            "profile_content_digest": prof_digest,
                            "budget_override": budget,
                            "completed": completed_map,
                        },
                        indent=2,
                        default=str,
                    ),
                    encoding="utf-8",
                )

    current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    report: dict[str, Any] = {
        "track": "7B",
        "promotion_status": PROMOTION_STATUS,
        "production_engine": PRODUCTION_ENGINE,
        "pipeline": pipeline,
        "materials": list(materials),
        "budget_override": budget,
        "host": {"system": platform.platform(), "python": platform.python_version()},
        "bambu_studio": {
            "installed": installed,
            "version": studio.get("version") if installed else None,
            "expected_workstation_version": "02.09.02.65",
            "slicing_performed": slicing_performed,
            "mock_executor_used": is_mock and slicing_performed,
        },
        "telemetry": "not_contacted",
        "print_job_started": False,
        "fixtures": _fixture_status(workspace_root()),
        "procedural_fixtures": procedural,
        "optional_local_projects": local_optional,
        "slicing_runs": slicing_runs,
        "resumed_from_checkpoint": resumed_from_checkpoint,
        "checkpoint_invalidated_reason": checkpoint_invalidated_reason,
        "skipped_completed_steps": skipped_completed,
        "benchmark": {
            "wall_clock_s": round(time.perf_counter() - started, 4),
            "tracemalloc_peak_bytes": peak,
            "tracemalloc_current_bytes": current,
            "apms_beats_legacy": benchmark["apms_beats_legacy_on_held_out_families"],
            "track7a_improved_scenarios": bench7a["improved_held_out_scenarios"],
            "physical_manufacturing_claim": False,
            "reference_point": benchmark["reference_point"],
            "families": benchmark["families"],
        },
        "gui_checklist": [
            {"item": "Open the prepared 3MF in Bambu Studio and confirm the plate preview.", "done": False},
            {"item": "Confirm layer height, walls, infill, ironing and support match the manufacturing report.", "done": False},
            {"item": "Confirm strict support-free shows no support extrusion.", "done": False},
            {"item": "Do not send a print.", "done": False},
        ],
        "mode": mode,
        "resume": resume,
        "statuses": _statuses(mode, installed, is_mock, slicing_performed, slicing_runs, benchmark, slicer_version=slicer_ver),
    }

    if mode in {"smoke", "full"} and not can_slice:
        report["statuses"]["slicer_run"] = "BLOCKED_DEPENDENCY"
        report["exit_code"] = 2
    elif mode == "preflight":
        report["exit_code"] = 0 if report["fixtures"] else 2
        report["statuses"]["preflight"] = "PREFLIGHT_PASSED"
    elif is_mock:
        all_expected_ok = _check_expected_outcomes(slicing_runs)
        report["statuses"]["slicer_run"] = "MOCK_VERIFIED" if all_expected_ok else "MOCK_FAILED"
        report["exit_code"] = 0 if all_expected_ok else 1
        report["note"] = "Executed with an injected mock slicer. MOCK_VERIFIED is not REAL_SLICER_VERIFIED."
    else:
        all_expected_ok = _check_expected_outcomes(slicing_runs)
        report["statuses"]["slicer_run"] = "REAL_SLICER_VERIFIED" if all_expected_ok else "REAL_SLICER_FAILED"
        report["statuses"]["real_slicer_verified"] = all_expected_ok
        report["statuses"]["actual_slicer"] = "REAL_SLICER_VERIFIED" if all_expected_ok else "REAL_SLICER_FAILED"
        report["exit_code"] = 0 if all_expected_ok else 1

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    report_path.with_suffix(".md").write_text(_render_markdown(report), encoding="utf-8")
    return report


EXPECTED_REJECTION_CODES = {
    "floating_region",
    "strict_support_free_geometry_blocker",
    "strict_support_free_violation",
}


def _check_expected_outcomes(slicing_runs: list[dict[str, Any]]) -> bool:
    if not slicing_runs:
        return False
    for row in slicing_runs:
        if row["fixture"] in {"unsupported_island", "original_f1_engine_cluster"}:
            # Must be rejected for the expected geometry/support-free reason, not an unrelated error.
            if row.get("verified"):
                return False
            if row.get("rejection_code") not in EXPECTED_REJECTION_CODES:
                return False
        else:
            if not row.get("verified"):
                return False
    return True


def _statuses(
    mode: str,
    installed: bool,
    is_mock: bool,
    slicing_performed: bool,
    slicing_runs: list[dict[str, Any]],
    benchmark: dict[str, Any],
    *,
    slicer_version: str | None = None,
) -> dict[str, Any]:
    all_real_rows = bool(slicing_runs) and all(
        r.get("execution_kind") == "real_bambu_studio" and r.get("slicer_version") == slicer_version
        for r in slicing_runs
    )
    real_verified = bool(slicing_performed and installed and not is_mock and all_real_rows and _check_expected_outcomes(slicing_runs))
    return {
        "implementation": "IMPLEMENTED",
        "synthetic_benchmark": "CLOUD_VERIFIED" if benchmark["apms_beats_legacy_on_held_out_families"] else "CHECK_RESULTS",
        "preflight": "PREFLIGHT_PASSED",
        "actual_slicer": (
            "BLOCKED_DEPENDENCY"
            if mode in {"smoke", "full"} and not installed and not is_mock
            else ("REAL_SLICER_VERIFIED" if real_verified else "WORKSTATION_VERIFICATION_REQUIRED")
        ),
        "real_slicer_verified": real_verified,
        "live_printer_telemetry": "NOT_ATTEMPTED",
        "physical_printing": "PHYSICAL_VALIDATION_REQUIRED",
        "production_promotion": "PRODUCTION_PROMOTION_PENDING",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Track 7B workstation validation. Does not print.")
    parser.add_argument("--report", default="reports/track7_workstation.json")
    parser.add_argument("--budget", type=int, default=None)
    parser.add_argument("--mode", choices=("preflight", "smoke", "full"), default="preflight")
    parser.add_argument("--pipeline", choices=("production", "isolated"), default="production")
    parser.add_argument("--materials", nargs="+", default=["pla"])
    parser.add_argument("--include-local-models", action="store_true")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    report = run_harness(
        Path(args.report),
        args.budget,
        args.mode,
        args.resume,
        pipeline=args.pipeline,
        materials=tuple(args.materials),
        include_local_models=args.include_local_models,
    )
    print(json.dumps({
        "report": args.report,
        "mode": args.mode,
        "production_engine": report["production_engine"],
        "bambu_installed": report["bambu_studio"]["installed"],
        "slicing_performed": report["bambu_studio"]["slicing_performed"],
        "print_job_started": False,
        "status": report["statuses"].get("slicer_run") or report["statuses"].get("actual_slicer"),
        "real_slicer_verified": report["statuses"].get("real_slicer_verified"),
    }, indent=2))
    return int(report.get("exit_code") or 0)


if __name__ == "__main__":
    raise SystemExit(main())
