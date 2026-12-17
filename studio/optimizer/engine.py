"""The one manufacturing optimizer.

Track 6C and Adaptive Pareto Manufacturing Search are strategies behind this
entry point. They are not two production selectors running side by side.
The production default remains Track 6C until workstation validation.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from studio.optimizer.baseline import track6c_planner_screen, track6c_prepare
from studio.optimizer.contract import effort_budget, fingerprint
from studio.optimizer.flags import AHM_VERSION, APMS_VERSION, resolve_engine
from studio.optimizer.router import run_adaptive_hybrid
from studio.optimizer.search import run_apms
from studio.optimizer.space import propose_candidates

_PROJECT_LOCKS: dict[str, threading.Lock] = {}


def project_lock(project: Path) -> threading.Lock:
    key = str(Path(project).resolve())
    lock = _PROJECT_LOCKS.get(key)
    if lock is None:
        lock = threading.Lock()
        _PROJECT_LOCKS[key] = lock
    return lock


def optimize_planner_screen(
    project: Path,
    brief: Any,
    printer_config: dict[str, Any] | None = None,
    *,
    slice_runner: Any = None,
    plan: dict[str, Any] | None = None,
    objective: str | None = None,
    engine: str | None = None,
    manufacturing_effort: str | None = None,
) -> dict[str, Any]:
    chosen = resolve_engine(engine, getattr(brief, "manufacturing_engine", None))
    if chosen == "track6c" or slice_runner is None:
        return track6c_planner_screen(project, brief, printer_config, slice_runner=slice_runner, plan=plan, objective=objective)
    return _apms_planner_screen(
        project, brief, printer_config, slice_runner=slice_runner, plan=plan, objective=objective, effort=manufacturing_effort,
    )


def prepare_with_engine(
    project: Path,
    brief: Any,
    plan: dict[str, Any],
    candidates: list[dict[str, Any]],
    *,
    engine: str | None = None,
    effort: str | None = None,
    artifact_path: Any = None,
    force: bool = False,
    on_stage: Any = None,
    max_trials: int | None = None,
    max_seconds: float | None = None,
    mesh: Any = None,
    features: dict[str, Any] | None = None,
    enable_history: bool = True,
    persist_history: bool = True,
    history_records: list[dict[str, Any]] | None = None,
    history_path: Any = None,
    history_provenance: str = "user_production",
    exclude_fixture_ids: set[str] | None = None,
    exclude_geometry_shas: set[str] | None = None,
    fixture_id: str | None = None,
    ablate: dict[str, bool] | None = None,
) -> tuple[Any, list[dict[str, Any]], dict[str, Any]]:
    chosen = resolve_engine(engine, getattr(brief, "manufacturing_engine", None))
    if chosen == "track6c":
        selected, comparisons = track6c_prepare(
            project, brief, candidates, artifact_path=artifact_path, force=force, on_stage=on_stage,
        )
        return selected, comparisons, {"engine": "track6c", "promotion_status": "safe_default"}
    with project_lock(project):
        return _apms_prepare(
            project, brief, plan, candidates,
            engine=chosen,
            effort=effort, artifact_path=artifact_path, force=force, on_stage=on_stage,
            max_trials=max_trials, max_seconds=max_seconds, mesh=mesh, features=features,
            enable_history=enable_history, persist_history=persist_history,
            history_records=history_records, history_path=history_path,
            history_provenance=history_provenance,
            exclude_fixture_ids=exclude_fixture_ids, exclude_geometry_shas=exclude_geometry_shas,
            fixture_id=fixture_id, ablate=ablate,
        )


def _apms_planner_screen(project, brief, printer_config, *, slice_runner, plan, objective, effort) -> dict[str, Any]:
    from studio.planner import plan_purpose_driven_manufacturing
    from studio.printer_intelligence import default_printer_config

    cfg = printer_config or default_printer_config()
    base = plan or plan_purpose_driven_manufacturing(brief, cfg, objective=objective)
    config = dict(base["manufacturing_configuration"])
    config["objective"] = base["resolved_objective"]
    proposed = propose_candidates(config, brief, {})
    budget = effort_budget(effort or getattr(brief, "manufacturing_effort", None) or "standard")

    def evaluate(candidate: dict[str, Any]) -> dict[str, Any]:
        if slice_runner is None:
            return {"verified": False, "fidelity": "unavailable", "stats": {}, "settings_checked": False}
        metrics = dict(slice_runner(project, candidate) or {})
        stats = {
            "prediction_seconds": metrics.get("prediction_seconds"),
            "filament_grams": metrics.get("filament_grams"),
            "estimated_time_minutes": metrics.get("estimated_time_minutes"),
            "estimated_filament_grams": metrics.get("estimated_filament_grams"),
        }
        if stats["prediction_seconds"] is None and stats["estimated_time_minutes"] is not None:
            stats["prediction_seconds"] = float(stats["estimated_time_minutes"]) * 60.0
        if stats["filament_grams"] is None:
            stats["filament_grams"] = stats["estimated_filament_grams"]
        return {
            "verified": bool(metrics.get("verified")),
            "stats": stats,
            "toolpath_inspection": metrics.get("toolpath_inspection"),
            "applied_settings": metrics.get("applied_settings"),
            "fidelity": "provisional",
        }

    result = run_apms(
        proposed["proposals"], evaluate, objective=base["resolved_objective"], budget=budget, brief=brief,
        features={}, project=project, context_fingerprint=fingerprint({"plan": config.get("layer_height_mm"), "objective": base["resolved_objective"]}),
        load_direction=getattr(brief, "load_direction", None),
    )
    selected = result["selected"]
    return {
        "status": "selected" if selected else result["status"],
        "engine": "apms",
        "algorithm": APMS_VERSION,
        "resolved_objective": base["resolved_objective"],
        "selected": None if not selected else {
            "config": (result.get("registry") or {}).get(selected["fingerprint"]) or selected.get("full_config") or selected.get("config"),
            "metrics": {
                "verified": True,
                "estimated_time_minutes": None if (selected.get("objectives") or {}).get("time_s", {}).get("value") is None else (selected.get("objectives") or {}).get("time_s", {}).get("value") / 60.0,
                "estimated_filament_grams": (selected.get("objectives") or {}).get("material_g", {}).get("value"),
            },
            "feasible": True,
            "slicer_verified": bool(selected.get("verified")),
            "evidence": "verified" if selected.get("verified") else "provisional",
        },
        "alternatives": result["alternatives"],
        "presentation": result["presentation"],
        "preserved_calibration_profile": base.get("preserved_calibration_profile"),
        "reason": result["reason"],
        "stopping_reason": result["stopping_reason"],
        "optimality": "not_claimed",
        "budget": result["budget"],
    }


def _apms_prepare(
    project, brief, plan, candidates, *,
    engine="apms", effort, artifact_path, force, on_stage, max_trials, max_seconds, mesh, features,
    enable_history=True, persist_history=True, history_records=None, history_path=None,
    history_provenance="user_production", exclude_fixture_ids=None, exclude_geometry_shas=None,
    fixture_id=None, ablate=None,
):
    from studio.slicer import slice_artifact

    config = dict(candidates[0])
    config["objective"] = plan.get("resolved_objective") or config.get("objective")
    features = dict(features or {})
    analysis = plan.get("geometry_analysis") or {}
    features.setdefault("orientation_alternatives", analysis.get("orientation_alternatives"))
    features.setdefault("layout_alternatives", analysis.get("layout_alternatives"))
    if analysis.get("blockers") is not None:
        features["blockers"] = analysis.get("blockers")
    proposed = propose_candidates(config, brief, features)
    # Keep the caller's explicit candidates, then add conditional proposals.
    merged = []
    seen = set()
    for row in list(candidates) + proposed["proposals"]:
        from studio.optimizer.compiler import compile_configuration

        compiled = row if row.get("configuration_fingerprint") else compile_configuration(row, {"name": row.get("name") or "seed", "family": row.get("family") or "baseline"})
        compiled.setdefault("baseline_shell_thickness_mm", compiled.get("shell_thickness_mm"))
        fp = compiled["configuration_fingerprint"]
        if fp in seen:
            continue
        seen.add(fp)
        merged.append(compiled)
    eff_name = effort or getattr(brief, "manufacturing_effort", None) or ("automatic" if engine == "hybrid" else "standard")
    budget = effort_budget(eff_name, max_trials=max_trials, max_seconds=max_seconds)
    context = fingerprint({
        "geometry": config.get("geometry_sha256"),
        "brief": config.get("brief"),
        "objective": config.get("objective"),
        "effort": budget["effort"],
        "algorithm": AHM_VERSION if engine == "hybrid" else APMS_VERSION,
    })

    def evaluate(candidate: dict[str, Any]) -> dict[str, Any]:
        mode = ("rotated" if candidate.get("quarter_turn") else "shelf") if "fixed_layout" in candidate else "native"
        if on_stage:
            on_stage("Adaptive trial", f"{candidate.get('name')} {mode}")
        report = slice_artifact(
            project, artifact_path=artifact_path, manufacturing_config=candidate, force=force,
            arrange=mode == "native", update_project=False,
        )
        applied = report.get("applied_settings") if isinstance(report.get("applied_settings"), dict) else None
        return {
            "verified": bool(report.get("verified")),
            "stats": report.get("stats") or {},
            "toolpath_inspection": report.get("toolpath_inspection"),
            "applied_settings": applied,
            "report": report,
            "fidelity": "provisional",
        }

    if engine == "hybrid":
        result = run_adaptive_hybrid(
            merged, evaluate, objective=str(config.get("objective") or "balanced"), effort=eff_name,
            brief=brief, features=features, mesh=mesh, project=project, context_fingerprint=context,
            load_direction=getattr(brief, "load_direction", None),
            max_trials=max_trials, max_seconds=max_seconds,
            history_records=history_records, history_path=history_path,
            enable_history=enable_history, persist_history=persist_history,
            history_provenance=history_provenance,
            exclude_fixture_ids=exclude_fixture_ids, exclude_geometry_shas=exclude_geometry_shas,
            fixture_id=fixture_id, ablate=ablate,
        )
    else:
        result = run_apms(
            merged, evaluate, objective=str(config.get("objective") or "balanced"), budget=budget, brief=brief,
            features=features, mesh=mesh, project=project, context_fingerprint=context,
            load_direction=getattr(brief, "load_direction", None),
            ablate=ablate,
        )
    comparisons = []
    selected = None
    chosen_fp = (result.get("selected") or {}).get("fingerprint")
    for row in result["alternatives"]:
        comparisons.append({
            "name": (row.get("config") or {}).get("name"),
            "feasible": bool(row.get("verified")),
            "reason": result.get("reason"),
            "fingerprint": row.get("fingerprint"),
        })
    if chosen_fp:
        config_row = (result.get("registry") or {}).get(chosen_fp)
        stored = next((item for item in result["alternatives"] if item.get("fingerprint") == chosen_fp), None)
        report = stored.get("report") if isinstance(stored, dict) else None
        if report is None and project is not None:
            from studio.optimizer.cache import load_report
            report = load_report(project, chosen_fp)
        if config_row is not None and report is not None:
            selected = (config_row, report)
    info = {
        "engine": result.get("engine", engine),
        "algorithm": result.get("algorithm", APMS_VERSION),
        "stopping_reason": result["stopping_reason"],
        "optimality": "not_claimed",
        "presentation": result["presentation"],
        "reason": result["reason"],
        "budget": result["budget"],
        "routing": result.get("routing"),
        "opportunity_assessment": result.get("opportunity_assessment"),
        "economics": result.get("economics"),
        "quality_contract": result.get("quality_contract"),
        "quality_contract_fingerprint": result.get("quality_contract_fingerprint"),
        "quality_tradeoffs": result.get("quality_tradeoffs") or [],
        "savings_accounting": result.get("savings_accounting") or {},
        "optimization_summary": result.get("optimization_summary"),
        "promotion_status": "WORKSTATION_VERIFICATION_REQUIRED",
    }
    return selected, comparisons, info
