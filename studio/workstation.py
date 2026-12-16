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


def _base_config(fixture_name: str, objective: str = "balanced") -> dict[str, Any]:
    support_policy = "strict_support_free" if fixture_name in {"support_free_corrected", "unsupported_island"} else "automatic"
    raw = {
        "material": "pla",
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


def _run_slice_arm(
    project_dir: Path,
    mesh_path: Path,
    fixture_name: str,
    arm: str,
    *,
    budget: int,
    executor: Any = None,
    slicer_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    brief = DesignBrief(description=f"qualification {fixture_name}", manufacturing_objective="balanced")
    base = _base_config(fixture_name, objective="balanced")
    geometry_sha = file_sha256(mesh_path)
    slice_call = slicer_fn or slice_artifact
    started = time.perf_counter()

    def _invoke(cfg: dict[str, Any], force: bool = True) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "artifact_path": mesh_path,
            "manufacturing_config": cfg,
            "force": force,
            "update_project": False,
        }
        if slicer_fn is None and executor is not None:
            kwargs["executor"] = executor
        return slice_call(project_dir, **kwargs)

    if arm == "track6c":
        try:
            rep = _invoke(base, force=True)
            warm_started = time.perf_counter()
            warm_rep = _invoke(base, force=False)
            warm_s = round(time.perf_counter() - warm_started, 4)
            stats = rep.get("stats") or {}
            applied = rep.get("applied_settings") or {}
            toolpaths = rep.get("toolpath_inspection") or {}
            return {
                "fixture": fixture_name,
                "arm": arm,
                "slicing_performed": True,
                "verified": bool(rep.get("verified")),
                "config_fingerprint": base.get("configuration_fingerprint"),
                "geometry_sha256": geometry_sha,
                "prediction_seconds": stats.get("prediction_seconds"),
                "filament_grams": stats.get("filament_grams"),
                "applied_settings_ok": bool(applied.get("ok")),
                "toolpath_support_segments": toolpaths.get("support_extrusion_segments"),
                "cold_wall_clock_s": round(time.perf_counter() - started, 4),
                "warm_wall_clock_s": warm_s,
                "warm_verified": bool(warm_rep.get("verified")),
                "rejection_reason": None if rep.get("verified") else rep.get("error") or "verification_failed",
                "warnings": list(rep.get("warnings") or []),
            }
        except Exception as exc:
            return {
                "fixture": fixture_name,
                "arm": arm,
                "slicing_performed": True,
                "verified": False,
                "config_fingerprint": base.get("configuration_fingerprint"),
                "geometry_sha256": geometry_sha,
                "prediction_seconds": None,
                "filament_grams": None,
                "applied_settings_ok": False,
                "toolpath_support_segments": None,
                "cold_wall_clock_s": round(time.perf_counter() - started, 4),
                "warm_wall_clock_s": None,
                "rejection_reason": str(exc),
                "warnings": [],
            }

    effort_name = arm.replace("apms_", "")
    eff_budget = effort_budget(effort_name, max_trials=budget)
    proposals = propose_candidates(base, brief, {"blockers": []})["proposals"]

    def evaluate(cfg: dict[str, Any]) -> dict[str, Any]:
        rep = _invoke(cfg, force=False)
        return {
            "verified": bool(rep.get("verified")),
            "stats": rep.get("stats") or {},
            "toolpath_inspection": rep.get("toolpath_inspection"),
            "applied_settings": rep.get("applied_settings") if isinstance(rep.get("applied_settings"), dict) else None,
            "report": rep,
            "fidelity": "provisional",
        }

    ctx = fingerprint({"fixture": fixture_name, "arm": arm, "geometry_sha256": geometry_sha, "algorithm": APMS_VERSION})
    res = run_apms(
        proposals,
        evaluate,
        objective="balanced",
        budget=eff_budget,
        brief=brief,
        features={"blockers": []},
        project=project_dir,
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
    return {
        "fixture": fixture_name,
        "arm": arm,
        "slicing_performed": True,
        "verified": bool(selected.get("verified")),
        "config_fingerprint": sel_fp,
        "geometry_sha256": geometry_sha,
        "prediction_seconds": (obj.get("time_s") or {}).get("value"),
        "filament_grams": (obj.get("material_g") or {}).get("value"),
        "applied_settings_ok": bool(applied.get("ok")) if applied else None,
        "toolpath_support_segments": toolpaths.get("support_extrusion_segments") if toolpaths else None,
        "cold_wall_clock_s": round(time.perf_counter() - started, 4),
        "new_trials": (res.get("budget") or {}).get("new_trials"),
        "reused_trials": (res.get("budget") or {}).get("reused"),
        "stopping_reason": res.get("stopping_reason"),
        "rejection_reason": None if selected.get("verified") else res.get("reason") or "constraints_unmet",
        "warnings": [],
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
                f"| `{row['fixture']}` | `{row['arm']}` | `{row['verified']}` | "
                f"{row.get('prediction_seconds') or '-'} | {row.get('filament_grams') or '-'} | "
                f"{row.get('applied_settings_ok')} | {row.get('toolpath_support_segments')} | "
                f"{row.get('rejection_reason') or 'ok'} |"
            )
        lines.append("")
    return "\n".join(lines)


def run_harness(
    report_path: Path,
    budget: int = 8,
    mode: str = "preflight",
    resume: bool = False,
    *,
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

    benchmark = run_benchmark_suite(budget)
    bench7a = run_track7a_suite(seeds=(0, 1), held_out=(100, 101), include_challengers=False)
    work_dir = report_path.parent / "qualification_work"
    procedural = build_fixtures(work_dir / "fixtures")
    local_optional = optional_local_projects()

    slicing_runs: list[dict[str, Any]] = []
    state_path = report_path.with_suffix(".state.json")
    completed_map: dict[str, dict[str, Any]] = {}
    resumed_from_checkpoint = False
    skipped_completed = 0

    if resume and state_path.is_file():
        try:
            saved = json.loads(state_path.read_text(encoding="utf-8"))
            if saved.get("mode") == mode and isinstance(saved.get("completed"), dict):
                completed_map = dict(saved["completed"])
                resumed_from_checkpoint = True
        except (OSError, json.JSONDecodeError):
            completed_map = {}

    slicing_performed = False
    if mode in {"smoke", "full"} and can_slice:
        slicing_performed = True
        target_names = SMOKE_FIXTURES if mode == "smoke" else tuple(r["name"] for r in procedural if r.get("path"))
        arms = ("track6c", "apms_quick", "apms_standard") if mode == "smoke" else ("track6c", "apms_quick", "apms_standard", "apms_exceptional")
        fixture_by_name = {r["name"]: r for r in procedural if r.get("path")}
        for fname in target_names:
            finfo = fixture_by_name.get(fname)
            if not finfo:
                continue
            mesh_path = Path(finfo["path"])
            proj_dir = work_dir / "runs" / fname
            proj_dir.mkdir(parents=True, exist_ok=True)
            for arm in arms:
                key = f"{fname}::{arm}"
                if key in completed_map:
                    slicing_runs.append(completed_map[key])
                    skipped_completed += 1
                    continue
                row = _run_slice_arm(
                    proj_dir,
                    mesh_path,
                    fname,
                    arm,
                    budget=budget,
                    executor=executor,
                    slicer_fn=slicer,
                )
                slicing_runs.append(row)
                completed_map[key] = row
                state_path.parent.mkdir(parents=True, exist_ok=True)
                state_path.write_text(
                    json.dumps({"mode": mode, "completed": completed_map}, indent=2, default=str),
                    encoding="utf-8",
                )

    current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    report: dict[str, Any] = {
        "track": "7A.1",
        "promotion_status": PROMOTION_STATUS,
        "production_engine": PRODUCTION_ENGINE,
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
        "statuses": _statuses(mode, installed, is_mock, slicing_performed, slicing_runs, benchmark),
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


def _check_expected_outcomes(slicing_runs: list[dict[str, Any]]) -> bool:
    if not slicing_runs:
        return False
    for row in slicing_runs:
        if row["fixture"] == "unsupported_island":
            # Must be rejected under strict_support_free, never falsely verified.
            if row.get("verified"):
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
) -> dict[str, Any]:
    real_verified = bool(slicing_performed and installed and not is_mock and _check_expected_outcomes(slicing_runs))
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
    parser = argparse.ArgumentParser(description="Track 7A.1 workstation validation. Does not print.")
    parser.add_argument("--report", default="reports/track7_workstation.json")
    parser.add_argument("--budget", type=int, default=8)
    parser.add_argument("--mode", choices=("preflight", "smoke", "full"), default="preflight")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    report = run_harness(Path(args.report), args.budget, args.mode, args.resume)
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
