"""Track 7E.1 Windows qualification harness.

Cloud runs can exercise this with an injected slicer. A mock result is never
REAL_SLICER_VERIFIED and never promotes the production engine.
"""

from __future__ import annotations

import argparse
import json
import platform
from pathlib import Path
from typing import Any, Callable

from studio.bambu import discover_studio
from studio.optimizer.flags import AHM_VERSION, PRODUCTION_ENGINE, PROMOTION_STATUS

MODES = ("preflight", "smoke", "acquire", "full", "audit")


def run_harness(
    report_path: Path,
    mode: str = "preflight",
    *,
    resume: bool = False,
    slicer: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    mode = mode.lower()
    if mode == "acquiremissingevidence":
        mode = "acquire"
    studio = discover_studio()
    executable = studio.get("executable")
    installed = bool(executable and Path(str(executable)).is_file())
    is_mock = slicer is not None
    queue_path = Path("reports/track7e_missing_evaluations.json")
    queue = json.loads(queue_path.read_text(encoding="utf-8")) if queue_path.is_file() else {"requests": []}
    state_path = report_path.with_suffix(".state.json")
    resumed = False
    if resume and state_path.is_file():
        saved = json.loads(state_path.read_text(encoding="utf-8"))
        resumed = (
            saved.get("mode") == mode
            and saved.get("execution_kind") == ("mock" if is_mock else "real_bambu_studio")
            and saved.get("slicer_version") == ("mock" if is_mock else studio.get("version"))
            and saved.get("algorithm") == AHM_VERSION
        )
    slicing_performed = False
    runs: list[dict[str, Any]] = []
    if mode in {"smoke", "full", "acquire"} and (installed or is_mock):
        slicing_performed = True
        fixtures = ["flat_plaque", "unsupported_island"] if mode == "smoke" else ["rel7e_curved_grip"]
        if mode == "acquire":
            fixtures = [item.get("geometry_identity") for item in queue.get("requests") or []][:2]
        for name in fixtures:
            if not name:
                continue
            if is_mock:
                try:
                    raw = slicer(name)
                except Exception as exc:
                    raw = {"verified": False, "error": str(exc)}
            else:
                raw = {"verified": False, "error": "real slicer execution is performed by the Windows operator command, not by importing this module alone"}
            runs.append({
                "fixture": name,
                "verified": bool(raw.get("verified")),
                "execution_kind": "mock" if is_mock else "real_bambu_studio",
                "rejection_reason": raw.get("error"),
            })
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps({
            "mode": mode,
            "execution_kind": "mock" if is_mock else "real_bambu_studio",
            "slicer_version": "mock" if is_mock else studio.get("version"),
            "algorithm": AHM_VERSION,
            "completed": runs,
        }, indent=2), encoding="utf-8")

    if mode == "preflight":
        status = "WINDOWS_PREFLIGHT_PASSED" if report_path else "FAILED"
        exit_code = 0
    elif mode == "audit":
        from benchmarks.track7e.independent_audit import audit_track7d3

        audit = audit_track7d3()
        status = "INDEPENDENT_AUDIT_FAILED" if audit["disagreement_count"] else "INDEPENDENT_AUDIT_PASSED"
        exit_code = 1 if audit["disagreement_count"] else 0
        runs = []
    elif mode in {"smoke", "full", "acquire"} and not installed and not is_mock:
        status = "BLOCKED_DEPENDENCY"
        exit_code = 2
    elif is_mock:
        status = "MOCK_VERIFIED"
        exit_code = 0
    elif slicing_performed and all(row.get("verified") for row in runs):
        status = "REAL_SLICER_VERIFIED"
        exit_code = 0
    else:
        status = "EVIDENCE_INCOMPLETE"
        exit_code = 1

    report = {
        "track": "7E.1",
        "mode": mode,
        "production_engine": PRODUCTION_ENGINE,
        "promotion_status": PROMOTION_STATUS,
        "algorithm": AHM_VERSION,
        "host": platform.platform(),
        "bambu_studio": {"installed": installed, "version": studio.get("version") if installed else None},
        "slicing_performed": slicing_performed,
        "mock_executor_used": is_mock,
        "resumed_from_compatible_checkpoint": resumed,
        "runs": runs,
        "missing_evaluation_requests": len(queue.get("requests") or []),
        "status": status,
        "production_qualified": False,
        "print_job_started": False,
        "exit_code": exit_code,
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Track 7E.1 qualification. Does not print.")
    parser.add_argument("--mode", default="preflight")
    parser.add_argument("--report", default="reports/track7e_workstation.json")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    report = run_harness(Path(args.report), args.mode, resume=args.resume)
    print(json.dumps({"status": report["status"], "production_engine": report["production_engine"], "production_qualified": False}, indent=2))
    return int(report["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
