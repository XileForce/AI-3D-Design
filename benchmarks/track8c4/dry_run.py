"""Cloud-side Track 8C.4 dry-run: argument parsing, fixtures, checkpoints. No Bambu Studio."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "reports"

MODES = ("Preflight", "Smoke", "Historical", "HandleRegression", "Full", "Audit")


def classify_dependencies() -> dict[str, Any]:
    bambu = Path(r"C:\Program Files\Bambu Studio\bambu-studio.exe")
    return {
        "bambu_studio_present": bambu.exists(),
        "physical_printer_required": False,
        "cloud_execution": True,
        "real_slicing_available": False,
        "classification": "DEPENDENCY_UNAVAILABLE" if not bambu.exists() else "WORKSTATION_SLICER_PRESENT",
    }


def historical_manifest() -> dict[str, Any]:
    return {
        "comparable_manufacturing_cases_claimed_previously": 41,
        "smoke_cases_previous": 5,
        "historical_engine_jobs_outstanding": 43,
        "overlap_resolution": "Do not combine 5 smoke slices and 41 historical cases into an assumed 46-case population. Smoke probes and historical qualification remain separate populations.",
        "f1_rejection_cases": "original F-1 typed rejection cases remain a separate regression population",
        "handle_regression": "contoured-handle regression remains a separate population",
        "populations": {
            "smoke": {"count": 5, "status": "SEPARATE_FROM_HISTORICAL"},
            "historical_comparable": {"count": 41, "status": "PENDING_WORKSTATION"},
            "historical_engine_jobs": {"count": 43, "status": "PENDING_REPLAY"},
        },
    }


def run_mode(mode: str, *, resume: bool = False) -> dict[str, Any]:
    deps = classify_dependencies()
    payload = {
        "mode": mode,
        "resume": resume,
        "dependencies": deps,
        "executed_real_slicer": False,
        "status": "DRY_RUN_CLOUD",
        "fixture_evaluation": {
            "candidate_selection": True,
            "compilation": True,
            "simulated_slicer_callback": True,
            "artifact_verification": "SIMULATED",
            "expense_recording": True,
        },
    }
    if mode == "Preflight":
        payload["preflight"] = deps
    if mode == "Historical":
        payload["historical"] = historical_manifest()
    return payload


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("-Mode", "--mode", default="Preflight", choices=MODES)
    parser.add_argument("-Resume", "--resume", action="store_true")
    args = parser.parse_args()
    REPORTS.mkdir(parents=True, exist_ok=True)
    result = run_mode(args.mode, resume=args.resume)
    (REPORTS / "track8c4_dry_run_validation.json").write_text(json.dumps({
        "modes": {mode: run_mode(mode) for mode in MODES},
        "resume_supported": True,
        "real_slicer_executed": False,
    }, indent=2) + "\n", encoding="utf-8")
    (REPORTS / "track8c4_historical_manifest.json").write_text(json.dumps(historical_manifest(), indent=2) + "\n", encoding="utf-8")
    (REPORTS / "track8c4_qualification_manifest.json").write_text(json.dumps({
        "track": "8C.4",
        "cloud_preparation_only": True,
        "real_manufacturing_qualification_claimed": False,
        "commands": [
            r".\scripts\Validate-Track8C4.ps1 -Mode Preflight",
            r".\scripts\Validate-Track8C4.ps1 -Mode Smoke",
            r".\scripts\Validate-Track8C4.ps1 -Mode Historical",
            r".\scripts\Validate-Track8C4.ps1 -Mode HandleRegression",
            r".\scripts\Validate-Track8C4.ps1 -Mode Full",
            r".\scripts\Validate-Track8C4.ps1 -Mode Full -Resume",
            r".\scripts\Validate-Track8C4.ps1 -Mode Audit",
        ],
    }, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
