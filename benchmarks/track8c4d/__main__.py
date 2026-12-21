"""Track 8C.4D CLI: audit-existing, plan, pilot, audit."""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any

from benchmarks.track8c4d.discovery import reconstruct_four_setting
from benchmarks.track8c4d.verify import verify_pilot_audit, verify_smoke, write_audit

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "reports"
WORK = ROOT / "benchmarks" / "track8c4" / "work" / "8c4d"


def _run_dir(run_id: str) -> Path:
    path = WORK / run_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def audit_existing(run_id: str) -> dict[str, Any]:
    smoke = json.loads((REPORTS / "track8c4b_smoke.json").read_text(encoding="utf-8"))
    smoke_audit = verify_smoke(smoke)
    discovery = reconstruct_four_setting()
    historical = json.loads((REPORTS / "track8c4b_historical.json").read_text(encoding="utf-8"))
    fallback = [row for row in historical.get("jobs") or [] if (row.get("generation") or {}).get("eval_count") == 0]
    payload = {
        "run_id": run_id,
        "read_only": True,
        "smoke_audit": smoke_audit,
        "discovery": {k: discovery[k] for k in discovery if k != "rows"},
        "historical_zero_evaluation_diagnostics": fallback,
        "prior_reports_preserved": True,
        "physical_evidence": False,
        "production_engine": "track6c",
    }
    write_audit(_run_dir(run_id) / "audit_existing.json", payload)
    write_audit(REPORTS / f"track8c4d_{run_id}_audit_existing.json", payload)
    return payload


def plan(run_id: str) -> dict[str, Any]:
    payload = {
        "run_id": run_id,
        "frozen": True,
        "families": [
            "pilot_box_short",
            "pilot_box_long",
            "pilot_bracket",
            "pilot_overhang_control",
            "pilot_plaque",
            "pilot_cylinder",
        ],
        "materials": ["pla", "petg"],
        "arms": ["TRACK6C_BASELINE", "THREE_CANDIDATE", "PAIRWISE@8", "HIERARCHICAL_PAIRWISE@8"],
        "fourth_option_default": False,
        "fourth_option_authorized_families": [],
        "production_engine": "track6c",
        "print_job_started": False,
    }
    write_audit(_run_dir(run_id) / "plan.json", payload)
    write_audit(REPORTS / f"track8c4d_{run_id}_plan.json", payload)
    return payload


def run_pilot(run_id: str, backend: str) -> dict[str, Any]:
    plan_path = _run_dir(run_id) / "plan.json"
    if not plan_path.is_file():
        payload = {"run_id": run_id, "status": "MISSING_FROZEN_PLAN", "pilot_started": False}
        write_audit(_run_dir(run_id) / "pilot.json", payload)
        return payload
    frozen = json.loads(plan_path.read_text(encoding="utf-8"))
    if not frozen.get("frozen") or frozen.get("run_id") != run_id:
        payload = {"run_id": run_id, "status": "PLAN_MISMATCH", "pilot_started": False}
        write_audit(_run_dir(run_id) / "pilot.json", payload)
        return payload
    smoke = json.loads((REPORTS / "track8c4b_smoke.json").read_text(encoding="utf-8"))
    smoke_audit = verify_smoke(smoke)
    if not smoke_audit["passed"]:
        payload = {"run_id": run_id, "status": "SMOKE_AUDIT_FAILED", "smoke_audit": smoke_audit, "pilot_started": False}
        write_audit(_run_dir(run_id) / "pilot.json", payload)
        return payload
    if backend != "REAL_BAMBU_STUDIO":
        payload = {"run_id": run_id, "status": "BACKEND_REFUSED", "pilot_started": False}
        write_audit(_run_dir(run_id) / "pilot.json", payload)
        return payload
    from benchmarks.track8c4d.pilot import execute_pilot
    payload = execute_pilot(run_id, work=_run_dir(run_id))
    write_audit(_run_dir(run_id) / "pilot.json", payload)
    write_audit(REPORTS / f"track8c4d_{run_id}_pilot.json", payload)
    return payload


def audit_run(run_id: str) -> dict[str, Any]:
    pilot_path = _run_dir(run_id) / "pilot.json"
    plan_path = _run_dir(run_id) / "plan.json"
    if not pilot_path.is_file():
        payload = {"run_id": run_id, "status": "MISSING_PILOT", "passed": False, "findings": ["missing_pilot"], "read_only": True}
    else:
        pilot = json.loads(pilot_path.read_text(encoding="utf-8"))
        plan = json.loads(plan_path.read_text(encoding="utf-8")) if plan_path.is_file() else {}
        verdict = verify_pilot_audit(pilot, plan)
        payload = {
            "run_id": run_id,
            "status": pilot.get("status"),
            "passed": verdict["passed"],
            "findings": verdict["findings"],
            "cases": verdict["cases"],
            "recomputed_gross_seconds_saved": verdict["recomputed_gross_seconds_saved"],
            "live_credit": False,
            "physical_evidence": False,
            "read_only": True,
        }
    write_audit(_run_dir(run_id) / "audit.json", payload)
    write_audit(REPORTS / f"track8c4d_{run_id}_audit.json", payload)
    return payload


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("audit-existing", "plan", "pilot", "audit"))
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--backend", default="REAL_BAMBU_STUDIO")
    args = parser.parse_args()
    started = time.perf_counter()
    if args.mode == "audit-existing":
        payload = audit_existing(args.run_id)
        ok = bool((payload.get("smoke_audit") or {}).get("passed"))
    elif args.mode == "plan":
        payload = plan(args.run_id)
        ok = True
    elif args.mode == "pilot":
        payload = run_pilot(args.run_id, args.backend)
        ok = payload.get("status") == "COMPLETED"
    else:
        payload = audit_run(args.run_id)
        ok = bool(payload.get("passed"))
    payload["elapsed_s"] = time.perf_counter() - started
    print(json.dumps({k: payload[k] for k in payload if k not in {"discovery", "cases"}}, indent=2, default=str))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
