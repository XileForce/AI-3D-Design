"""Collect the immutable starting baseline for Track 8C.3.

This script is descriptive only: it does not modify the verifier, optimizer,
production registry, printer state, or any historical Track 8C.1 artifact.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from dataclasses import asdict
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

REPORTS = REPO_ROOT / "reports"
PINNED_BASELINE_REVISION = "3d99c197aeca1eeeffca7101e4ff4964bfbe4d85"
CAMPAIGN_ID = "track8c3"

PLANNED_MILESTONES = [
    {"milestone": "8C.3A", "objective": "Capture the baseline environment and reproduce all six external reviewer acceptance failures against the unmodified verifier."},
    {"milestone": "8C.3B", "objective": "Repair cross-field semantic validation without weakening positive controls or hardcoding mutation IDs."},
    {"milestone": "8C.3C", "objective": "Harden registered algorithm identity, source fingerprinting, and independently verifiable execution traces."},
    {"milestone": "8C.3D", "objective": "Instrument candidate generation, eligibility, evaluation ordering, and final selection evidence."},
    {"milestone": "8C.3E", "objective": "Close controlled optimizer trial-budget and expense-budget evidence gaps."},
    {"milestone": "8C.3F", "objective": "Complete required confirmation populations with honest diversity and statistical reconstruction."},
    {"milestone": "8C.3G", "objective": "Resolve regression operability, including reproducible test failures and the Track 7E.1 harness scalability bottleneck."},
    {"milestone": "8C.3H", "objective": "Execute deterministic, property-based, source-mutation, and fresh adversarial regression campaigns."},
    {"milestone": "8C.3I", "objective": "Collect missing live/local manufacturing evidence within explicit trust boundaries."},
    {"milestone": "8C.3J", "objective": "Obtain independent review of corrected semantics and replay the external mutation set."},
    {"milestone": "8C.3K", "objective": "Publish final evidence-derived Track 8C.3 acceptance and remaining-work reports."},
]

PHASES = [
    ("A", "Baseline environment and external failure reproduction", "benchmarks/track8c3/baseline_audit.py; benchmarks/track8c3/reproduce_external_mutations.py", "reports/track8c3_baseline_audit.json; reports/track8c3_external_mutation_reproduction.json", "EXECUTED_IN_8C3A"),
    ("B", "Cross-field verifier semantic repair", "studio/evidence/ (planned; frozen in 8C.3A)", None, "PLANNED_NOT_STARTED"),
    ("C", "Algorithm registration and execution trace hardening", "studio/evidence/algorithms.py; studio/optimizer/ (planned)", None, "PLANNED_NOT_STARTED"),
    ("D", "Candidate generation and eligibility evidence", "studio/optimizer/generator.py; studio/optimizer/space.py (planned)", None, "PLANNED_NOT_STARTED"),
    ("E", "Controlled trial-budget evidence completion", "benchmarks/track7e2/ (planned)", None, "PLANNED_NOT_STARTED"),
    ("F", "Matched expense and chronological ledger evidence", "benchmarks/track7e2/; studio/optimizer/ (planned)", None, "PLANNED_NOT_STARTED"),
    ("G", "Quantity and amortization semantics", "benchmarks/track7e2/; studio/optimizer/ (planned)", None, "PLANNED_NOT_STARTED"),
    ("H", "Confirmation population diversity and protocol freeze", "benchmarks/track7e2/; studio/evidence/ (planned)", None, "PLANNED_NOT_STARTED"),
    ("I", "Statistical reconstruction and bootstrap accounting", "studio/evidence/reconstruction.py (planned)", None, "PLANNED_NOT_STARTED"),
    ("J", "Historical Track 7D.3 outstanding job closure", "benchmarks/track7e/; reports/track8c2_metric_reconstruction.json", "reports/track8c2_metric_reconstruction.json", "KNOWN_INCOMPLETE_43_JOBS"),
    ("K", "Real slicing population completion", "studio/slicer.py; benchmarks/track8c1/ (planned)", "reports/track8c2_metric_reconstruction.json", "KNOWN_INCOMPLETE_41_CASE_GAP"),
    ("L", "Observer, camera, queue, and browser evidence completion", "studio/observation/; studio/inspection/ (planned)", None, "PLANNED_NOT_STARTED"),
    ("M", "Temporal and calibrated vision evidence", "studio/vision.py; studio/inspection/ (planned)", None, "PLANNED_NOT_STARTED"),
    ("N", "Physical print lifecycle evidence", "studio/experience/; studio/observation/ (planned)", None, "PENDING_REAL_PHYSICAL_PRINT"),
    ("O", "Regression failure repair", "tests/test_track5c.py; tests/test_track7e1_harness.py; production implementation as applicable", "reports/track8c2_regression_results.json", "KNOWN_FAILING_BASELINE"),
    ("P", "Track 7E.1 full-harness scalability and interruption economics", "benchmarks/track7e/harness.py; tests/test_track7e1_harness.py", "reports/track8c2_regression_results.json", "KNOWN_TIMEOUT_BASELINE"),
    ("Q", "Streaming and large-population regression revalidation", "studio/evidence/streaming.py; benchmarks/track8c2/performance_benchmark.py", "reports/track8c2_performance.json", "BASELINE_MEASURED_NOT_YET_REVALIDATED"),
    ("R", "Adversarial mutation and property-test campaign", "benchmarks/track8c3/ (planned)", None, "PLANNED_NOT_STARTED"),
    ("S", "External independent review", "external reviewer workflow (planned)", None, "PLANNED_NOT_STARTED"),
    ("T", "Final evidence-derived publication", "benchmarks/track8c3/; docs/TRACK8C3.md (planned)", None, "PLANNED_NOT_STARTED"),
]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def git_output(*args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=REPO_ROOT, text=True, capture_output=True, check=False)
    return proc.stdout.strip()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def tree_fingerprint(relative_root: str) -> dict[str, Any]:
    root = REPO_ROOT / relative_root
    digest = hashlib.sha256()
    files: list[dict[str, str]] = []
    if root.is_file():
        candidates = [root]
    elif root.is_dir():
        candidates = sorted(path for path in root.rglob("*") if path.is_file() and "__pycache__" not in path.parts)
    else:
        candidates = []
    for path in candidates:
        rel = str(path.relative_to(root if root.is_dir() else root.parent)).replace("\\", "/")
        file_hash = sha256_file(path)
        digest.update(rel.encode())
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
        files.append({"path": rel, "sha256": file_hash})
    return {
        "root": relative_root.replace("\\", "/"),
        "exists": root.exists(),
        "file_count": len(files),
        "sha256": digest.hexdigest(),
        "files": files,
    }


def load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return value if isinstance(value, dict) else None


def dependency_versions() -> dict[str, dict[str, str | None]]:
    names: list[str] = []
    requirements = REPO_ROOT / "requirements.txt"
    if requirements.is_file():
        for line in requirements.read_text(encoding="utf-8").splitlines():
            match = re.match(r"^([A-Za-z0-9_.-]+)==", line.strip())
            if match:
                names.append(match.group(1))
    for extra in ("hypothesis",):
        if extra not in names:
            names.append(extra)
    rows: dict[str, dict[str, str | None]] = {}
    for name in sorted(set(names), key=str.lower):
        version = None
        for candidate in (name, name.replace("_", "-"), name.replace("-", "_")):
            try:
                version = metadata.version(candidate)
                break
            except metadata.PackageNotFoundError:
                continue
        rows[name] = {"installed_version": version}
    return rows


def memory_info() -> dict[str, Any]:
    try:
        import psutil

        mem = psutil.virtual_memory()
        swap = psutil.swap_memory()
        return {
            "method": "psutil",
            "total_bytes": int(mem.total),
            "available_bytes": int(mem.available),
            "used_bytes": int(mem.used),
            "percent": float(mem.percent),
            "swap_total_bytes": int(swap.total),
            "swap_available_bytes": int(swap.free),
        }
    except Exception as psutil_error:
        if sys.platform.startswith("win"):
            try:
                import ctypes

                class MEMORYSTATUSEX(ctypes.Structure):
                    _fields_ = [
                        ("dwLength", ctypes.c_ulong),
                        ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong),
                        ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong),
                        ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong),
                        ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                    ]

                state = MEMORYSTATUSEX()
                state.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
                if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(state)):  # type: ignore[attr-defined]
                    return {
                        "method": "ctypes.GlobalMemoryStatusEx",
                        "total_bytes": int(state.ullTotalPhys),
                        "available_bytes": int(state.ullAvailPhys),
                        "used_bytes": int(state.ullTotalPhys - state.ullAvailPhys),
                        "percent": float(state.dwMemoryLoad),
                        "swap_total_bytes": int(state.ullTotalPageFile),
                        "swap_available_bytes": int(state.ullAvailPageFile),
                        "psutil_error": repr(psutil_error),
                    }
            except Exception as ctypes_error:
                return {"method": "unavailable", "psutil_error": repr(psutil_error), "ctypes_error": repr(ctypes_error)}
        proc_meminfo = Path("/proc/meminfo")
        if proc_meminfo.is_file():
            try:
                values: dict[str, int] = {}
                for line in proc_meminfo.read_text(encoding="utf-8").splitlines():
                    parts = line.split()
                    if len(parts) >= 2 and parts[1].isdigit():
                        values[parts[0].rstrip(":")] = int(parts[1]) * 1024
                total = values.get("MemTotal")
                available = values.get("MemAvailable", values.get("MemFree"))
                if total is not None and available is not None:
                    return {
                        "method": "/proc/meminfo",
                        "total_bytes": total,
                        "available_bytes": available,
                        "used_bytes": total - available,
                        "percent": round(100.0 * (total - available) / total, 3) if total else 0.0,
                        "swap_total_bytes": values.get("SwapTotal"),
                        "swap_available_bytes": values.get("SwapFree"),
                        "psutil_error": repr(psutil_error),
                    }
            except Exception as proc_error:
                return {"method": "unavailable", "psutil_error": repr(psutil_error), "proc_meminfo_error": repr(proc_error)}
        return {"method": "unavailable", "psutil_error": repr(psutil_error)}


def cpu_info() -> dict[str, Any]:
    logical = os.cpu_count()
    row: dict[str, Any] = {
        "os_cpu_count": logical,
        "quota_effective_cpus": logical,
        "quota_source": "os.cpu_count; no process affinity or cgroup quota detected on this platform",
        "processor": platform.processor(),
    }
    try:
        if hasattr(os, "sched_getaffinity"):
            affinity = len(os.sched_getaffinity(0))  # type: ignore[attr-defined]
            row["quota_effective_cpus"] = affinity
            row["quota_source"] = "os.sched_getaffinity(0)"
    except Exception as exc:
        row["quota_error"] = repr(exc)
    return row


def disk_info() -> dict[str, Any]:
    usage = shutil.disk_usage(REPO_ROOT)
    return {
        "path": str(REPO_ROOT),
        "total_bytes": int(usage.total),
        "used_bytes": int(usage.used),
        "free_bytes": int(usage.free),
    }


def python_environment() -> dict[str, Any]:
    return {
        "python_version": sys.version,
        "python_version_info": list(sys.version_info[:3]),
        "python_executable": sys.executable,
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "system": platform.system(),
        "release": platform.release(),
    }


def benchmark_inventory() -> dict[str, Any]:
    rows: dict[str, Any] = {}
    for root_name in ("benchmarks/track7e", "benchmarks/track7e1", "benchmarks/track7e2", "benchmarks/track8c1", "benchmarks/track8c2"):
        root = REPO_ROOT / root_name
        files = []
        if root.is_dir():
            for path in sorted(root.glob("*.py")) + sorted(root.glob("*.json")):
                files.append({"path": str(path.relative_to(REPO_ROOT)).replace("\\", "/"), "sha256": sha256_file(path), "size_bytes": path.stat().st_size})
        rows[root_name] = {"exists": root.is_dir(), "file_count": len(files), "files": files}
    return rows


def algorithm_identities() -> dict[str, Any]:
    try:
        from studio.evidence.algorithms import build_default_algorithm_registry

        registry = build_default_algorithm_registry(REPO_ROOT)
        registrations = [asdict(row) for row in registry.registrations()]
        sources_ok, findings = registry.verify_registration_sources()
        return {
            "registry_available": True,
            "algorithm_count": len(registrations),
            "registrations": registrations,
            "verify_registration_sources_ok": sources_ok,
            "verification_finding_codes": [finding.code for finding in findings],
        }
    except Exception as exc:
        return {"registry_available": False, "error": repr(exc), "algorithm_count": 0, "registrations": []}


def optimizer_identities() -> dict[str, Any]:
    try:
        from studio.optimizer import flags

        return {
            "production_engine": flags.PRODUCTION_ENGINE,
            "promotion_status": flags.PROMOTION_STATUS,
            "available_engines": list(flags.ENGINES),
            "historical_influence_default": flags.HISTORICAL_INFLUENCE_DEFAULT,
            "accepted_algorithm_versions": sorted(flags.accepted_algorithms()),
            "track6c_version": flags.TRACK6C_VERSION,
            "apms_version": flags.APMS_VERSION,
            "adaptive_hybrid_version": flags.AHM_VERSION,
        }
    except Exception as exc:
        return {"error": repr(exc)}


def candidate_generator_identities(algorithm_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = [row for row in algorithm_rows if "candidate_generation" in row.get("supported_modes", ())]
    return sorted(rows, key=lambda row: row["algorithm_id"])


def known_incomplete_qualification_work() -> list[dict[str, Any]]:
    metric = load_json(REPORTS / "track8c2_metric_reconstruction.json") or {}
    regression = load_json(REPORTS / "track8c2_regression_results.json") or {}
    harness = load_json(REPORTS / "track7e2_harness_integration.json") or {}
    slicing = metric.get("slicing", {})
    historical = metric.get("historical_qualification", {})
    handle = metric.get("handle_regression", {})
    reaudit = load_json(REPORTS / "track8c2_track8c1_reaudit.json") or {}
    rows = [
        {
            "item": "historical_track7d3_qualification_population",
            "status": "INCOMPLETE",
            "outstanding_jobs_unexecuted": historical.get("outstanding_historical_jobs_unexecuted"),
            "jobs_accounted": historical.get("jobs_accounted"),
            "evidence_artifact_path": "reports/track8c2_metric_reconstruction.json",
        },
        {
            "item": "real_bambu_studio_slicing_population",
            "status": "INCOMPLETE",
            "smoke_cases": slicing.get("smoke_cases"),
            "expected_case_population": slicing.get("expected_case_population"),
            "expected_case_gap": slicing.get("expected_case_gap"),
            "missing_duration_count": slicing.get("missing_duration_count"),
            "missing_material_count": slicing.get("missing_material_count"),
            "evidence_artifact_path": "reports/track8c2_metric_reconstruction.json",
        },
        {
            "item": "contoured_handle_alternative_qualification",
            "status": "INCOMPLETE",
            "alternatives_verified": handle.get("alternatives_verified"),
            "evidence_artifact_path": "reports/track8c2_metric_reconstruction.json",
        },
        {
            "item": "real_physical_print_lifecycle",
            "status": "PENDING_REAL_PHYSICAL_PRINT",
            "corrected_status_count": (reaudit.get("corrected_status_counts") or {}).get("PENDING_REAL_PHYSICAL_PRINT"),
            "evidence_artifact_path": "reports/track8c2_track8c1_reaudit.json",
        },
        {
            "item": "track7e1_simulated_full_harness",
            "status": harness.get("status", "UNKNOWN"),
            "planned_jobs": harness.get("planned_jobs", 222),
            "independently_completed_jobs": harness.get("independently_completed_jobs"),
            "unavailable_jobs": harness.get("unavailable_jobs"),
            "production_qualified": harness.get("production_qualified"),
            "evidence_artifact_path": "reports/track7e2_harness_integration.json",
        },
    ]
    full_run = next((row for row in regression.get("runs", []) if row.get("name") == "full_tests_directory"), {})
    if full_run:
        rows.append({
            "item": "repository_full_pytest_suite",
            "status": full_run.get("outcome", "UNKNOWN"),
            "timed_out": full_run.get("timed_out"),
            "wall_clock_duration_s": full_run.get("wall_clock_duration_s"),
            "partial_counts": full_run.get("counts"),
            "evidence_artifact_path": "reports/track8c2_regression_results.json",
        })
    return rows


def known_regression_failures() -> dict[str, Any]:
    regression = load_json(REPORTS / "track8c2_regression_results.json") or {}
    diagnostics = regression.get("supplemental_diagnostics", {})
    full_run = next((row for row in regression.get("runs", []) if row.get("name") == "full_tests_directory"), {})
    return {
        "evidence_artifact_path": "reports/track8c2_regression_results.json",
        "full_suite": {
            "collected_tests": diagnostics.get("collected_tests"),
            "outcome": full_run.get("outcome"),
            "timed_out": full_run.get("timed_out"),
            "timeout_seconds": full_run.get("timeout_seconds"),
            "wall_clock_duration_s": full_run.get("wall_clock_duration_s"),
            "partial_counts": full_run.get("counts"),
            "partial_progress_only": full_run.get("partial_progress_only"),
        },
        "reproducible_failed_nodeids": diagnostics.get("inferred_failed_nodeids_from_ordered_collection", []),
        "isolated_failure_rerun": diagnostics.get("isolated_failure_rerun", {}),
        "interrupted_long_running_nodeid": diagnostics.get("interrupted_nodeid_from_py_spy_and_ordered_collection"),
    }


def requirement_matrix(started: str, algorithms: dict[str, Any]) -> dict[str, Any]:
    try:
        from studio.evidence.capabilities import GATE_A_TO_Z_CONTRACTS

        gate_rows = [
            {
                "gate_id": contract.gate_id,
                "capability": contract.capability,
                "title": contract.title,
                "implementation": "studio/evidence/capabilities/ (inherited Track 8C.2 contract)",
                "execution": "not yet executed under a Track 8C.3 production evidence campaign",
                "evidence_artifact_path": None,
                "current_status": "INHERITED_CONTRACT_EXISTS_NOT_TRACK8C3_QUALIFIED",
            }
            for contract in GATE_A_TO_Z_CONTRACTS
        ]
    except Exception as exc:
        gate_rows = [{"error": repr(exc), "current_status": "MATRIX_GENERATION_ERROR"}]
    phase_rows = [
        {
            "phase": phase,
            "requirement": requirement,
            "implementation": implementation,
            "execution": "planned" if evidence is None and status == "PLANNED_NOT_STARTED" else "executed or baseline-inspected",
            "evidence_artifact_path": evidence,
            "current_status": status,
        }
        for phase, requirement, implementation, evidence, status in PHASES
    ]
    return {
        "schema": "ai3d.track8c3.requirement_matrix.v1",
        "generated_at_utc": started,
        "campaign_id": CAMPAIGN_ID,
        "baseline_revision": PINNED_BASELINE_REVISION,
        "phase_count": len(phase_rows),
        "gate_count": len(gate_rows),
        "phases": phase_rows,
        "acceptance_gates_a_to_z": gate_rows,
        "registered_algorithm_count": algorithms.get("algorithm_count"),
    }


def write_json(name: str, value: dict[str, Any]) -> None:
    REPORTS.mkdir(parents=True, exist_ok=True)
    (REPORTS / name).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def run_baseline_audit() -> dict[str, Any]:
    started = utc_now()
    algorithms = algorithm_identities()
    registrations = algorithms.get("registrations", [])
    fingerprints = {
        "studio/evidence": tree_fingerprint("studio/evidence"),
        "studio/optimizer": tree_fingerprint("studio/optimizer"),
        "benchmarks/track7e2": tree_fingerprint("benchmarks/track7e2"),
    }
    actual_revision = git_output("rev-parse", "HEAD")
    baseline = {
        "schema": "ai3d.track8c3.baseline_audit.v1",
        "generated_at_utc": started,
        "campaign_id": CAMPAIGN_ID,
        "pinned_baseline_revision": PINNED_BASELINE_REVISION,
        "starting_git_revision": actual_revision,
        "baseline_revision_matches": actual_revision == PINNED_BASELINE_REVISION,
        "git_status_porcelain": git_output("status", "--porcelain"),
        "environment": python_environment(),
        "cpu": cpu_info(),
        "memory": memory_info(),
        "disk": disk_info(),
        "dependency_versions": dependency_versions(),
        "existing_benchmark_implementations": benchmark_inventory(),
        "registered_production_algorithm_identities": algorithms,
        "optimizer_identity_baseline": optimizer_identities(),
        "registered_candidate_generator_identities": candidate_generator_identities(registrations),
        "known_incomplete_qualification_work": known_incomplete_qualification_work(),
        "known_regression_failures": known_regression_failures(),
        "source_fingerprints": fingerprints,
        "notes": [
            "Track 8C.3A freezes studio/evidence/ until the six external reviewer mutations are reproduced.",
            "The full pytest baseline counts are partial progress events because the suite hit the documented timeout; they are not a passing suite summary.",
        ],
    }
    write_json("track8c3_baseline_audit.json", baseline)

    manifest = {
        "schema": "ai3d.track8c3.execution_manifest.v1",
        "campaign_id": CAMPAIGN_ID,
        "started_at_utc": started,
        "pinned_baseline_revision": PINNED_BASELINE_REVISION,
        "starting_git_revision": actual_revision,
        "baseline_revision_matches": actual_revision == PINNED_BASELINE_REVISION,
        "environment": python_environment(),
        "cpu": cpu_info(),
        "memory_method": baseline["memory"].get("method"),
        "disk_free_bytes": baseline["disk"]["free_bytes"],
        "planned_milestones": PLANNED_MILESTONES,
        "milestone_count": len(PLANNED_MILESTONES),
        "safety_constraints": {
            "studio_evidence_frozen_for_8c3a": True,
            "physical_printer_interaction": False,
            "historical_track8c1_registry_modification": False,
            "production_engine_promotion": False,
        },
        "source_fingerprints": {key: {"sha256": row["sha256"], "file_count": row["file_count"]} for key, row in fingerprints.items()},
    }
    write_json("track8c3_execution_manifest.json", manifest)

    matrix = requirement_matrix(started, algorithms)
    write_json("track8c3_requirement_matrix.json", matrix)
    return {
        "baseline_revision_matches": baseline["baseline_revision_matches"],
        "registered_algorithm_count": algorithms.get("algorithm_count"),
        "candidate_generator_ids": [row["algorithm_id"] for row in baseline["registered_candidate_generator_identities"]],
        "known_incomplete_count": len(baseline["known_incomplete_qualification_work"]),
        "regression_failed_nodeid_count": len(baseline["known_regression_failures"].get("reproducible_failed_nodeids", [])),
        "requirement_phase_count": matrix["phase_count"],
        "requirement_gate_count": matrix["gate_count"],
        "source_fingerprints": manifest["source_fingerprints"],
    }


def main() -> int:
    result = run_baseline_audit()
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["baseline_revision_matches"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
