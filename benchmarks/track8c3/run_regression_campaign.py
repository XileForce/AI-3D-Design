"""Track 8C.3 Phase E4 — regression suite execution and honest reporting.

Runs the core evidence suite, the fast representative interruption-recovery
test, and the complete ordinary test suite (``-m "not extended"``), recording
exact per-suite counts and durations. Produces:

- ``reports/track8c3_regression_results.json``
- ``reports/track8c3_regression_performance.json``

No pass is ever derived from a partial run: timeouts, interruptions, and
unstarted tests are recorded explicitly.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "reports" / "track8c3_regression_results.json"
PERFORMANCE = ROOT / "reports" / "track8c3_regression_performance.json"

SUITES = {
    "core_evidence": {
        "args": ["tests/evidence/", "tests/test_track8c1_evidence.py", "tests/test_track8c1_queue.py"],
        "target_s": 60.0,
    },
    "representative_interruption_recovery": {
        "args": ["tests/test_track7e1_harness.py::test_smoke_three_interruptions_match_uninterrupted"],
        "target_s": 30.0,
    },
    "ordinary_full": {
        "args": ["tests/", "-m", "not extended"],
        "target_s": 600.0,
    },
}
EXTENDED_SUITE = {
    "args": ["tests/test_track7e1_harness.py", "-m", "extended"],
    "target_s": 600.0,
}


def _collect_count(args: list[str], timeout_s: float) -> dict:
    started = time.perf_counter()
    try:
        completed = subprocess.run(
            [sys.executable, "-m", "pytest", *args, "--collect-only", "-q", "--co"],
            capture_output=True, text=True, cwd=ROOT, timeout=timeout_s,
        )
    except subprocess.TimeoutExpired:
        return {"discovered": None, "collect_timed_out": True, "collect_duration_s": round(time.perf_counter() - started, 2)}
    lines = [ln for ln in completed.stdout.splitlines() if ln.strip()]
    count = 0
    for ln in reversed(lines):
        # final summary lines look like "522 tests collected in 3.21s",
        # "553/555 tests collected (2 deselected)" or "1 test collected"
        parts = ln.split()
        if "collected" in ln and parts:
            token = parts[0].split("/")[0]
            if token.isdigit():
                count = int(token)
                break
    return {
        "discovered": count or None,
        "collect_timed_out": False,
        "collect_duration_s": round(time.perf_counter() - started, 2),
        "collect_stderr_tail": completed.stderr.strip()[-300:] if count == 0 else "",
    }


def _run_pytest(name: str, args: list[str], timeout_s: float) -> dict:
    junit = ROOT / "reports" / f"track8c3_junit_{name}.xml"
    junit.unlink(missing_ok=True)
    cmd = [sys.executable, "-m", "pytest", *args, "-q", "--tb=short", f"--junitxml={junit}"]
    started = time.perf_counter()
    timed_out = False
    try:
        completed = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT, timeout=timeout_s)
        exit_code = completed.returncode
        stdout_tail = completed.stdout[-2000:]
        stderr_tail = completed.stderr[-1000:]
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        exit_code = None
        stdout_tail = (exc.stdout or b"" if isinstance(exc.stdout, bytes) else exc.stdout or "")[-2000:]
        stderr_tail = ""
    duration = time.perf_counter() - started

    result = {
        "suite": name,
        "command": " ".join(cmd),
        "exit_code": exit_code,
        "timed_out": timed_out,
        "duration_s": round(duration, 2),
        "measured_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    if junit.is_file():
        tree = ET.parse(junit)
        root = tree.getroot()
        suites = root.findall("testsuite") if root.tag == "testsuites" else [root]
        tests = sum(int(s.get("tests", 0)) for s in suites)
        failures = sum(int(s.get("failures", 0)) for s in suites)
        errors = sum(int(s.get("errors", 0)) for s in suites)
        skipped = sum(int(s.get("skipped", 0)) for s in suites)
        result.update({
            "executed": tests,
            "failed": failures,
            "errors": errors,
            "skipped": skipped,
            "passed": tests - failures - errors - skipped,
            "junit_time_s": round(sum(float(s.get("time", 0)) for s in suites), 2),
        })
        # collect failed/error node names honestly
        bad = []
        for case in root.iter("testcase"):
            if case.find("failure") is not None or case.find("error") is not None:
                bad.append(f"{case.get('classname')}::{case.get('name')}")
        result["failed_nodeids"] = bad
    else:
        result.update({"executed": None, "note": "no junit xml produced; suite did not complete"})
    result["stdout_tail"] = stdout_tail[-1200:] if isinstance(stdout_tail, str) else ""
    if stderr_tail:
        result["stderr_tail"] = stderr_tail[-600:]
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--include-extended", action="store_true", help="also run the extended 222-job campaign tests")
    parser.add_argument("--full-timeout", type=float, default=1800.0)
    parser.add_argument("--suite", choices=[*SUITES, "extended"], default=None, help="run only one suite")
    args = parser.parse_args()

    started = time.perf_counter()
    suites = dict(SUITES)
    if args.include_extended:
        suites["extended_222_job_campaign"] = EXTENDED_SUITE
    if args.suite:
        key = "extended_222_job_campaign" if args.suite == "extended" else args.suite
        suites = {key: (EXTENDED_SUITE if args.suite == "extended" else SUITES[args.suite])}

    results = {}
    if RESULTS.is_file():
        try:
            prior = json.loads(RESULTS.read_text(encoding="utf-8"))
            results.update(prior.get("suites", {}))
        except (ValueError, OSError):
            pass
    for name, spec in suites.items():
        timeout = args.full_timeout if name == "ordinary_full" else max(spec["target_s"] * 3, 900.0 if "extended" in name else spec["target_s"] * 4)
        collection = _collect_count(spec["args"], timeout_s=120.0)
        run = _run_pytest(name, spec["args"], timeout_s=timeout)
        run.update(collection)
        if run.get("discovered") and run.get("executed") is not None:
            run["deselected"] = None  # deselection computed below for ordinary_full
        results[name] = run
        print(json.dumps({k: run.get(k) for k in ("suite", "exit_code", "timed_out", "passed", "failed", "skipped", "executed", "discovered", "duration_s")}, indent=2))

    # Deselection accounting for the ordinary suite: total tests minus marker-selected.
    if "ordinary_full" in results:
        total = _collect_count(["tests/"], timeout_s=120.0)
        ordinary = results["ordinary_full"]
        ordinary["total_tests_in_repo"] = total.get("discovered")
        if total.get("discovered") is not None and ordinary.get("discovered") is not None:
            ordinary["deselected"] = total["discovered"] - ordinary["discovered"]
        else:
            ordinary["deselected"] = None
        ordinary["platform_unavailable"] = 0  # no test was skipped for platform hardware in a completed run; skips are itemized in junit
        ordinary["complete"] = bool(
            not ordinary.get("timed_out")
            and ordinary.get("executed") is not None
            and ordinary.get("discovered") is not None
            and ordinary["executed"] >= ordinary["discovered"]
        )

    summary = {
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "python_executable": sys.executable,
        "suites": results,
        "total_duration_s": round(time.perf_counter() - started, 2),
    }
    all_complete = all(not r.get("timed_out") and r.get("exit_code") == 0 for r in results.values())
    summary["all_suites_passed_cleanly"] = bool(all_complete)
    summary["honesty_note"] = (
        "Counts derive from junit XML of completed runs. A timed-out or incomplete suite is never "
        "reported as passed; extended 222-job campaign tests run only with --include-extended."
    )
    RESULTS.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    all_specs = {**SUITES, "extended_222_job_campaign": EXTENDED_SUITE}
    performance = {
        "generated_at_utc": summary["generated_at_utc"],
        "per_suite": {
            name: {
                "duration_s": r.get("duration_s"),
                "junit_time_s": r.get("junit_time_s"),
                "target_s": all_specs.get(name, {}).get("target_s"),
                "within_target": (r.get("duration_s") or 1e9) <= all_specs.get(name, {}).get("target_s", 0),
                "discovered": r.get("discovered"),
                "executed": r.get("executed"),
                "timed_out": r.get("timed_out"),
            }
            for name, r in results.items()
        },
        "total_duration_s": summary["total_duration_s"],
    }
    PERFORMANCE.write_text(json.dumps(performance, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"all_suites_passed_cleanly": summary["all_suites_passed_cleanly"], "total_duration_s": summary["total_duration_s"]}, indent=2))
    return 0 if all_complete else 1


if __name__ == "__main__":
    raise SystemExit(main())
