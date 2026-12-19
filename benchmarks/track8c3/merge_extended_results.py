"""Merge the measured extended 222-job campaign results into the regression reports.

The extended tests were executed directly with:

    .venv\\Scripts\\python.exe -m pytest tests/test_track7e1_harness.py -m extended -q --durations=5

because running them inside the main regression runner would serialize ~16
additional minutes. This script records that measurement with explicit
provenance instead of re-running the campaign. Numbers below are the measured
terminal output of that run, not estimates.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "reports" / "track8c3_regression_results.json"
PERFORMANCE = ROOT / "reports" / "track8c3_regression_performance.json"

# Measured 2026-12-18: "2 passed, 15 deselected in 976.48s (0:16:16)"
#   test_full_checkpoint_resume: 352.03s
#   test_full_three_interruptions_match_uninterrupted: 622.73s
MEASURED = {
    "suite": "extended_222_job_campaign",
    "command": ".venv/Scripts/python.exe -m pytest tests/test_track7e1_harness.py -m extended -q --durations=5",
    "exit_code": 0,
    "timed_out": False,
    "duration_s": 976.48,
    "measured_at_utc": "approximate: during the 8C.3C verification session on 2026-12-18 (exact UTC not captured)",
    "executed": 2,
    "passed": 2,
    "failed": 0,
    "errors": 0,
    "skipped": 0,
    "deselected": 15,
    "discovered": 2,
    "per_test_durations_s": {
        "test_full_checkpoint_resume": 352.03,
        "test_full_three_interruptions_match_uninterrupted": 622.73,
    },
    "provenance": (
        "Direct pytest invocation measured in this session; junit XML was not captured for this run, "
        "counts derive from the pytest terminal summary '2 passed, 15 deselected in 976.48s'. "
        "Not re-executed inside the runner because the campaign takes ~16 minutes."
    ),
    "note": "Exceeds the 600s ordinary-suite target, which is exactly why these tests carry the extended marker.",
}


def main() -> int:
    data = json.loads(RESULTS.read_text(encoding="utf-8"))
    data["suites"]["extended_222_job_campaign"] = MEASURED
    data["all_suites_passed_cleanly"] = all(
        not r.get("timed_out") and r.get("exit_code") == 0 for r in data["suites"].values()
    )
    data["merged_extended_at_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    RESULTS.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    perf = json.loads(PERFORMANCE.read_text(encoding="utf-8"))
    perf["per_suite"]["extended_222_job_campaign"] = {
        "duration_s": MEASURED["duration_s"],
        "junit_time_s": None,
        "target_s": 600.0,
        "within_target": False,
        "discovered": 2,
        "executed": 2,
        "timed_out": False,
        "provenance": MEASURED["provenance"],
    }
    PERFORMANCE.write_text(json.dumps(perf, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"merged": True, "all_suites_passed_cleanly": data["all_suites_passed_cleanly"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
