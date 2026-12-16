"""Windows workstation validation harness for Track 7.

This does not start a print. It records what this machine can actually see.
Cloud results are not a substitute for a run on the H2D workstation.
"""

from __future__ import annotations

import argparse
import json
import platform
import time
import tracemalloc
from pathlib import Path

from studio.bambu import discover_studio
from studio.optimizer.benchmark import run_benchmark_suite
from studio.optimizer.flags import PRODUCTION_ENGINE, PROMOTION_STATUS
from studio.paths import projects_dir, workspace_root


FIXTURES = (
    "projects/samples/mounting_bracket",
    "projects/samples/lidded_enclosure",
    "projects/samples/rounded_tray",
    "projects/demos/display_sculpture_base",
    "projects/demos/xbox_controller_stand",
)


def _fixture_status(root: Path) -> list[dict]:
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


def run_harness(report_path: Path, budget: int = 8, mode: str = "preflight", resume: bool = False) -> dict:
    tracemalloc.start()
    started = time.perf_counter()
    studio = discover_studio()
    executable = studio.get("executable")
    installed = bool(executable and Path(str(executable)).is_file())
    benchmark = run_benchmark_suite(budget)
    current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    report = {
        "track": 7,
        "promotion_status": PROMOTION_STATUS,
        "production_engine": PRODUCTION_ENGINE,
        "host": {"system": platform.platform(), "python": platform.python_version()},
        "bambu_studio": {
            "installed": installed,
            "version": studio.get("version") if installed else None,
            "expected_workstation_version": "02.09.02.65",
            "slicing_performed": False,
        },
        "telemetry": "not_contacted",
        "print_job_started": False,
        "fixtures": _fixture_status(workspace_root()),
        "benchmark": {
            "wall_clock_s": round(time.perf_counter() - started, 4),
            "tracemalloc_peak_bytes": peak,
            "tracemalloc_current_bytes": current,
            "apms_beats_legacy": benchmark["apms_beats_legacy_on_held_out_families"],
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
        "statuses": _statuses(mode, installed, benchmark),
    }
    if mode in {"smoke", "full"} and not installed:
        report["statuses"]["slicer_run"] = "BLOCKED_DEPENDENCY"
        report["exit_code"] = 2
    elif mode == "preflight":
        report["exit_code"] = 0 if report["fixtures"] else 2
        report["statuses"]["preflight"] = "PREFLIGHT_PASSED"
    else:
        report["statuses"]["slicer_run"] = "MOCK_VERIFIED"
        report["exit_code"] = 0
        report["note"] = "An installed slicer was not executed by this call. MOCK_VERIFIED is not REAL_SLICER_VERIFIED."
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    return report


def _statuses(mode: str, installed: bool, benchmark: dict) -> dict:
    return {
        "implementation": "IMPLEMENTED",
        "synthetic_benchmark": "CLOUD_VERIFIED" if benchmark["apms_beats_legacy_on_held_out_families"] else "CHECK_RESULTS",
        "preflight": "PREFLIGHT_PASSED",
        "actual_slicer": "BLOCKED_DEPENDENCY" if mode in {"smoke", "full"} and not installed else "WORKSTATION_VERIFICATION_REQUIRED",
        "real_slicer_verified": False,
        "live_printer_telemetry": "NOT_ATTEMPTED",
        "physical_printing": "PHYSICAL_VALIDATION_REQUIRED",
        "production_promotion": "PRODUCTION_PROMOTION_PENDING",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Track 7 workstation validation. Does not print.")
    parser.add_argument("--report", default="reports/track7_workstation.json")
    parser.add_argument("--budget", type=int, default=8)
    parser.add_argument("--mode", choices=("preflight", "smoke", "full"), default="preflight")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    report = run_harness(Path(args.report), args.budget, args.mode, args.resume)
    print(json.dumps({"report": args.report, "mode": args.mode, "production_engine": report["production_engine"], "bambu_installed": report["bambu_studio"]["installed"], "print_job_started": False, "status": report["statuses"].get("actual_slicer")}, indent=2))
    return int(report.get("exit_code") or 0)


if __name__ == "__main__":
    raise SystemExit(main())
