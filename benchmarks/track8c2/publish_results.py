"""Publish independently reproducible Track 8C.2 verification results.

The publisher treats the committed benchmark reports as immutable measured inputs,
executes the declared pytest commands, derives acceptance-gate outcomes from those
measurements, and writes machine-readable and human-readable publication artifacts.
It never supplies a manual acceptance verdict.
"""

from __future__ import annotations

import hashlib
import json
import platform
import re
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

REPORTS = REPO_ROOT / "reports"
DOCS = REPO_ROOT / "docs"
REGISTRY = REPORTS / "track8c1_evidence_registry.jsonl"

CORE_PYTEST_ARGS = [
    "tests/evidence/",
    "tests/test_track8c1_evidence.py",
    "tests/test_track8c1_queue.py",
    "tests/test_track8c.py",
    "tests/test_track8b_core.py",
    "tests/test_track8a.py",
    "tests/test_track7e1_defaults.py",
    "tests/test_track7e_acceptance.py",
    "-q",
]
FULL_PYTEST_ARGS = ["tests/", "-q"]

REQUIRED_REPORTS = [
    "track8c2_architecture_audit.json",
    "track8c2_baseline_reproduction.json",
    "track8c2_positive_controls.json",
    "track8c2_deterministic_mutations.json",
    "track8c2_property_tests.json",
    "track8c2_verifier_mutation_score.json",
    "track8c2_final_challenge.json",
    "track8c2_track8c1_reaudit.json",
    "track8c2_track8c1_gate_comparison.json",
    "track8c2_metric_reconstruction.json",
    "track8c2_performance.json",
    "track8c2_contract_registry.json",
    "track8c2_execution_manifest.json",
    "track8c2_regression_results.json",
    "track8c2_independent_audit.json",
    "track8c2_acceptance.json",
    "track8c2_summary.md",
    "track8c2_remaining_work.md",
]

REQUIRED_DOCS = [
    "TRACK8C2.md",
    "TRACK8C2_ARCHITECTURE.md",
    "TRACK8C2_EVIDENCE_CONTRACTS.md",
    "TRACK8C2_MUTATION_TESTING.md",
    "TRACK8C2_OPERATOR_GUIDE.md",
    "TRACK8C2_REMAINING_WORK.md",
    "TRACK8C2_CORRECTED_ACCEPTANCE.md",
    "TRACK8C2_RESEARCH.md",
    "TRACK8C2_ROOT_CAUSE.md",
]

COMPANION_REPORTS = [
    "track8c2_deterministic_mutations.jsonl",
    "track8c2_verifier_mutation_score.jsonl",
    "track8c2_final_challenge.jsonl",
]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def evidence_tree_fingerprint() -> str:
    root = REPO_ROOT / "studio" / "evidence"
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
        digest.update(str(path.relative_to(root)).replace("\\", "/").encode())
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def git_output(*args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=REPO_ROOT, text=True, capture_output=True, check=False)
    return proc.stdout.strip()


def read_json(name: str) -> dict[str, Any]:
    return json.loads((REPORTS / name).read_text(encoding="utf-8"))


def write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def parse_pytest_output(output: str) -> dict[str, Any]:
    tail_lines = output.strip().splitlines()[-30:]
    tail = "\n".join(tail_lines)
    counts = {"passed": 0, "failed": 0, "skipped": 0, "errors": 0, "xfailed": 0, "xpassed": 0, "deselected": 0}
    labels = {
        "passed": "passed",
        "failed": "failed",
        "skipped": "skipped",
        "error": "errors",
        "errors": "errors",
        "xfailed": "xfailed",
        "xpassed": "xpassed",
        "deselected": "deselected",
    }
    summary_line = ""
    for line in reversed(tail_lines):
        if re.search(r"\b(passed|failed|skipped|error|errors)\b", line) and re.search(r"\bin\s+[0-9.]+s\b", line):
            summary_line = line.strip()
            break
    search_text = summary_line or tail
    for count, label in re.findall(r"(\d+)\s+(passed|failed|skipped|errors?|xfailed|xpassed|deselected)\b", search_text):
        counts[labels[label]] += int(count)
    runtime_match = re.search(r"\bin\s+([0-9.]+)s\b", search_text)
    failures = re.findall(r"^(?:FAILED|ERROR)\s+([^\s]+)", output, flags=re.MULTILINE)
    progress_chars: list[str] = []
    for line in output.splitlines():
        clean = re.sub(r"\s*\[\s*\d+%\]\s*$", "", line).strip()
        if clean and all(char in ".FESsxX" for char in clean):
            progress_chars.extend(clean)
    partial_progress = not summary_line and bool(progress_chars)
    if partial_progress:
        counts["passed"] += progress_chars.count(".")
        counts["failed"] += progress_chars.count("F")
        counts["errors"] += progress_chars.count("E")
        counts["skipped"] += progress_chars.count("s")
        counts["xfailed"] += progress_chars.count("x")
        counts["xpassed"] += progress_chars.count("X")
    return {
        "counts": counts,
        "runtime_s": float(runtime_match.group(1)) if runtime_match else None,
        "summary_line": summary_line,
        "failure_or_error_nodeids": failures,
        "partial_progress_only": partial_progress,
        "completed_progress_events": len(progress_chars) if partial_progress else None,
        "output_tail": tail[-6000:],
    }


def run_pytest(name: str, args: list[str]) -> dict[str, Any]:
    command = [sys.executable, "-m", "pytest", *args]
    started = time.perf_counter()
    try:
        proc = subprocess.run(command, cwd=REPO_ROOT, text=True, capture_output=True, timeout=1800)
        output = proc.stdout + ("\n" if proc.stdout and proc.stderr else "") + proc.stderr
        parsed = parse_pytest_output(output)
        return {
            "name": name,
            "command": command,
            "command_text": " ".join(command),
            "exit_code": proc.returncode,
            "wall_clock_duration_s": time.perf_counter() - started,
            "timed_out": False,
            "outcome": "completed",
            **parsed,
        }
    except subprocess.TimeoutExpired as exc:
        output = (exc.stdout or "") + (exc.stderr or "")
        parsed = parse_pytest_output(output)
        return {
            "name": name,
            "command": command,
            "command_text": " ".join(command),
            "exit_code": None,
            "wall_clock_duration_s": time.perf_counter() - started,
            "timed_out": True,
            "outcome": "terminated_after_timeout",
            "timeout_seconds": 1800,
            **parsed,
        }


def gate(gate_id: str, title: str, checks: dict[str, bool], measured: dict[str, Any], evidence: list[str], *, limitation: str | None = None) -> dict[str, Any]:
    missing = [name for name, ok in checks.items() if not ok]
    if missing:
        status = "FAIL"
    elif limitation:
        status = "PASS_WITH_LIMITATIONS"
    else:
        status = "PASS"
    return {
        "gate_id": gate_id,
        "title": title,
        "status": status,
        "checks": checks,
        "failed_checks": missing,
        "measured": measured,
        "evidence": evidence,
        "limitation": limitation if status == "PASS_WITH_LIMITATIONS" else None,
    }


def run_json_probe(name: str, code: str) -> dict[str, Any]:
    command = [sys.executable, "-c", code]
    proc = subprocess.run(command, cwd=REPO_ROOT, text=True, capture_output=True, timeout=30)
    measured = None
    parse_error = None
    try:
        measured = json.loads(proc.stdout)
    except Exception as exc:
        parse_error = repr(exc)
    return {
        "name": name,
        "command": command,
        "command_text": " ".join(command),
        "exit_code": proc.returncode,
        "measured": measured,
        "parse_error": parse_error,
        "stderr": proc.stderr[-2000:],
    }


def run_runtime_checks() -> list[dict[str, Any]]:
    return [
        run_json_probe(
            "production_safety_flags",
            "import json; from studio.optimizer.flags import PRODUCTION_ENGINE,HISTORICAL_INFLUENCE_DEFAULT; print(json.dumps({'PRODUCTION_ENGINE':PRODUCTION_ENGINE,'HISTORICAL_INFLUENCE_DEFAULT':HISTORICAL_INFLUENCE_DEFAULT}))",
        ),
        run_json_probe(
            "verification_vocabulary",
            "import json; from studio.evidence.predicates import PredicateKind; from studio.evidence.findings import GATE_STATUSES_V2,EXIT_CODES; print(json.dumps({'predicate_names':[x.name for x in PredicateKind],'statuses':list(GATE_STATUSES_V2),'exit_codes':EXIT_CODES},sort_keys=True))",
        ),
    ]


def evaluate_acceptance_gates(context: dict[str, Any]) -> list[dict[str, Any]]:
    baseline = context["baseline"]
    positive = context["positive"]
    deterministic = context["deterministic"]
    properties = context["properties"]
    mutation = context["mutation"]
    final = context["final"]
    reaudit = context["reaudit"]
    metric = context["metric"]
    performance = context["performance"]
    regression = context["regression"]
    contract_registry = context["contract_registry"]
    architecture = context["architecture"]
    registry_diff = context["registry_diff"]

    contracts = contract_registry["contracts"]
    gate_ids = {row["gate_id"] for row in contracts}
    capabilities = {row["capability"] for row in contracts}
    expected_az = {chr(ord("A") + i) for i in range(26)}
    expected_subgates = {*(f"E{i}" for i in range(1, 6)), *(f"H{i}" for i in range(1, 8)), "R_SMOKE"}
    controls_by_id = {row["control_id"]: row for row in positive["controls"]}
    mutation_cases = deterministic["cases"]
    reviewer_cases = [row for row in mutation_cases if row.get("reviewer_baseline_failure")]
    corrected_reviewer_rejected = [row for row in reviewer_cases if row.get("detected") and row.get("actual_status") not in {"PASS", "PASS_WITH_LIMITATIONS"}]
    non_equivalent_mutants = [row for row in mutation["mutants"] if row["outcome"] not in {"equivalent", "invalid_mutant"}]
    killed_non_equivalent = [row for row in non_equivalent_mutants if row["outcome"] == "killed"]
    categories = deterministic.get("categories", {})
    final_notice = final.get("internal_testing_notice", "")
    core_result = regression["runs"][0]
    full_result = regression["runs"][1]
    runtime_checks = {row["name"]: row for row in regression.get("runtime_checks", [])}
    production_check = runtime_checks.get("production_safety_flags", {})
    vocabulary_check = runtime_checks.get("verification_vocabulary", {})
    production_flags = production_check.get("measured") or {}
    predicate_names = (vocabulary_check.get("measured") or {}).get("predicate_names", [])
    gate_statuses = (vocabulary_check.get("measured") or {}).get("statuses", [])
    exit_codes = (vocabulary_check.get("measured") or {}).get("exit_codes", {})
    slicing = metric["slicing"]
    handle = metric["handle_regression"]
    vision = metric["vision"]
    historical = metric["historical_qualification"]
    benchmark_100k = next((row for row in performance["scales"] if row["receipt_count"] == 100000), {})
    full_environmental_limitation = None
    full_environmental_only = False
    if full_result["exit_code"] != 0:
        output_lower = str(full_result.get("output_tail", "")).lower()
        hardware_markers = (
            "bambu studio not found",
            "bambu studio executable",
            "comfyui unavailable",
            "comfyui is not running",
            "hardware unavailable",
            "printer unavailable",
            "live h2d unavailable",
        )
        full_environmental_only = bool(full_result["failure_or_error_nodeids"]) and any(marker in output_lower for marker in hardware_markers)
        if full_environmental_only:
            full_environmental_limitation = (
                "The complete repository suite recorded failures attributable to unavailable workstation hardware/services; "
                "the exact nonzero outcome and node IDs remain recorded in track8c2_regression_results.json."
            )

    return [
        gate("A", "Immutable historical registry and baseline provenance", {
            "registry_sha256_matches_baseline": reaudit["immutable_registry"]["matches_baseline"] is True,
            "registry_sha256_matches_actual_file": reaudit["immutable_registry"]["actual_sha256"] == sha256_file(REGISTRY),
            "git_diff_empty_for_registry": registry_diff == "",
            "baseline_revision_matches": baseline["revision_matches_baseline"] is True,
        }, {
            "registry_sha256": reaudit["immutable_registry"]["actual_sha256"],
            "baseline_revision": baseline["actual_starting_revision"],
        }, ["track8c2_baseline_reproduction.json", "track8c2_track8c1_reaudit.json"]),
        gate("B", "Original verifier weakness reproduction", {
            "six_mutations_reproduced": baseline["reproduced_count"] == 6 and baseline["total_mutations"] == 6,
            "all_six_reproduced": baseline["all_six_reproduced"] is True,
            "each_failure_reproduced": all(row["failure_reproduced"] is True for row in baseline["reproductions"]),
        }, {
            "reproduced_count": baseline["reproduced_count"],
            "total_mutations": baseline["total_mutations"],
        }, ["track8c2_baseline_reproduction.json"]),
        gate("C", "Corrected verifier rejects baseline regressions", {
            "six_reviewer_cases_present": len(reviewer_cases) == 6,
            "six_reviewer_cases_detected": len(corrected_reviewer_rejected) == 6,
            "summary_counts_agree": deterministic["reviewer_baseline_detected"] == 6 and deterministic["reviewer_baseline_total"] == 6,
        }, {
            "reviewer_cases": [(row["case_id"], row["actual_status"]) for row in reviewer_cases],
            "detected": deterministic["reviewer_baseline_detected"],
        }, ["track8c2_deterministic_mutations.json"]),
        gate("D", "Typed semantic predicate vocabulary", {
            "exactly_22_predicate_kinds": len(predicate_names) == 22,
            "vocabulary_probe_exit_zero": vocabulary_check.get("exit_code") == 0 and vocabulary_check.get("parse_error") is None,
            "architecture_report_records_predicates": any("22 typed predicate kinds" in item for item in architecture["implemented_8c2b_controls"].get("studio/evidence/predicates.py", [])),
        }, {
            "predicate_count": len(predicate_names),
            "predicate_names": predicate_names,
        }, ["track8c2_architecture_audit.json", "track8c2_regression_results.json"]),
        gate("E", "Complete capability contract registry", {
            "exactly_39_contracts": len(contracts) == 39,
            "all_A_to_Z_gates_present": expected_az <= gate_ids,
            "all_subgates_present": expected_subgates <= gate_ids,
            "real_slicing_smoke_separate": "real_slicing_smoke" in capabilities,
        }, {
            "contract_count": len(contracts),
            "gate_ids": sorted(gate_ids),
        }, ["track8c2_contract_registry.json"]),
        gate("F", "Status and process-exit semantics", {
            "exactly_10_gate_statuses": len(gate_statuses) == 10,
            "exit_codes_exactly_0_to_5": sorted(exit_codes.values()) == [0, 1, 2, 3, 4, 5] and len(exit_codes) == 6,
        }, {
            "statuses": gate_statuses,
            "exit_codes": exit_codes,
        }, ["track8c2_regression_results.json"]),
        gate("G", "Positive execution controls", {
            "44_controls": positive["control_count"] == 44,
            "44_passed": positive["passed_count"] == 44,
            "all_passed": positive["all_passed"] is True,
        }, {
            "control_count": positive["control_count"],
            "passed_count": positive["passed_count"],
        }, ["track8c2_positive_controls.json"]),
        gate("H", "Deterministic negative acceptance breadth", {
            "170_cases": deterministic["total_cases"] == 170,
            "170_detected": deterministic["detected_cases"] == 170,
            "detection_rate_one": deterministic["detection_rate"] == 1.0,
            "zero_unexpected_exceptions": deterministic["unexpected_exceptions"] == 0,
            "eleven_categories": len(categories) == 11,
        }, {
            "total_cases": deterministic["total_cases"],
            "detected_cases": deterministic["detected_cases"],
            "categories": {key: value for key, value in sorted(categories.items())},
        }, ["track8c2_deterministic_mutations.json"]),
        gate("I", "Property-based invariant campaign", {
            "ten_properties": properties["property_count"] == 10,
            "5500_examples": properties["total_examples"] == 5500,
            "zero_violations": properties["violations"] == 0,
            "all_passed": properties["all_passed"] is True,
        }, {
            "property_count": properties["property_count"],
            "total_examples": properties["total_examples"],
            "violations": properties["violations"],
        }, ["track8c2_property_tests.json"]),
        gate("J", "Verifier source mutation score", {
            "54_mutants": mutation["total_mutants"] == 54,
            "52_killed": mutation["killed_mutants"] == 52,
            "2_equivalent": mutation["equivalent_mutants"] == 2,
            "0_surviving": mutation["surviving_mutants"] == 0,
            "non_equivalent_score_100_percent": len(killed_non_equivalent) == len(non_equivalent_mutants) == 52 and mutation["mutation_score"] == 1.0,
        }, {
            "total_mutants": mutation["total_mutants"],
            "killed_mutants": mutation["killed_mutants"],
            "equivalent_mutants": mutation["equivalent_mutants"],
            "surviving_mutants": mutation["surviving_mutants"],
            "mutation_score": mutation["mutation_score"],
        }, ["track8c2_verifier_mutation_score.json"]),
        gate("K", "Critical safety source mutations", {
            "critical_total_10": mutation["critical_safety_total"] == 10,
            "critical_killed_10": mutation["critical_safety_killed"] == 10,
            "critical_all_killed": mutation["critical_safety_all_killed"] is True,
        }, {
            "critical_safety_killed": mutation["critical_safety_killed"],
            "critical_safety_total": mutation["critical_safety_total"],
        }, ["track8c2_verifier_mutation_score.json"]),
        gate("L", "Reviewer-regression source mutations", {
            "reviewer_total_6": mutation["reviewer_regression_total"] == 6,
            "reviewer_killed_6": mutation["reviewer_regression_killed"] == 6,
            "reviewer_all_killed": mutation["reviewer_regression_all_killed"] is True,
        }, {
            "reviewer_regression_killed": mutation["reviewer_regression_killed"],
            "reviewer_regression_total": mutation["reviewer_regression_total"],
        }, ["track8c2_verifier_mutation_score.json"]),
        gate("M", "Independent final adversarial challenge", {
            "34_cases": final["total_cases"] == 34,
            "34_detected": final["detected_cases"] == 34,
            "mandatory_10_detected": final["mandatory_total"] == 10 and final["mandatory_detected"] == 10,
            "zero_unexpected_exceptions": final["unexpected_exceptions"] == 0,
            "external_review_notice_present": "external independent review" in final_notice,
        }, {
            "total_cases": final["total_cases"],
            "detected_cases": final["detected_cases"],
            "mandatory_detected": final["mandatory_detected"],
        }, ["track8c2_final_challenge.json"]),
        gate("N", "Historical Track 8C.1 reaudit correction", {
            "26_gates_evaluated": reaudit["gate_count"] == 26,
            "25_gates_changed": reaudit["changed_gate_count"] == 25,
            "24_invalid": reaudit["corrected_status_counts"].get("INVALID_EVIDENCE") == 24,
            "1_incompatible": reaudit["corrected_status_counts"].get("INCOMPATIBLE_EVIDENCE") == 1,
            "1_physical_pending": reaudit["corrected_status_counts"].get("PENDING_REAL_PHYSICAL_PRINT") == 1,
        }, {
            "changed_gate_count": reaudit["changed_gate_count"],
            "corrected_status_counts": reaudit["corrected_status_counts"],
        }, ["track8c2_track8c1_reaudit.json", "track8c2_track8c1_gate_comparison.json"]),
        gate("O", "Independent metric reconstruction", {
            "five_smoke_slices_preserved": slicing["smoke_cases"] == 5 and slicing["verified_output_count"] == 5,
            "five_missing_durations": slicing["missing_duration_count"] == 5,
            "five_missing_materials": slicing["missing_material_count"] == 5,
            "41_case_gap": slicing["expected_case_gap"] == 41,
            "zero_handle_alternatives": handle["alternatives_verified"] == 0 and handle["root_cause_contradiction"] is True,
            "43_historical_jobs_outstanding": historical["outstanding_historical_jobs_unexecuted"] == 43,
            "vision_measurements_preserved": len(vision["models"]) == 3,
        }, {
            "slicing": {
                "smoke_cases": slicing["smoke_cases"],
                "expected_case_gap": slicing["expected_case_gap"],
                "missing_duration_count": slicing["missing_duration_count"],
            },
            "handle_alternatives_verified": handle["alternatives_verified"],
            "outstanding_historical_jobs": historical["outstanding_historical_jobs_unexecuted"],
        }, ["track8c2_metric_reconstruction.json"]),
        gate("P", "Smoke evidence separated from full qualification", {
            "separate_smoke_contract": "R_SMOKE" in gate_ids,
            "smoke_positive_control_passed": controls_by_id["valid_r_smoke"]["actual_status"] == "PASS",
            "full_pairwise_remains_incomplete": slicing["expected_case_population"] == 46 and slicing["logical_jobs"] == 5,
            "smoke_mislabeling_challenge_detected": any(row["case_id"] == "sec17_09_smoke_mislabeled_full_qualification" and row["detected"] for row in final["cases"]),
        }, {
            "smoke_cases": slicing["smoke_cases"],
            "expected_case_population": slicing["expected_case_population"],
        }, ["track8c2_metric_reconstruction.json", "track8c2_final_challenge.json"]),
        gate("Q", "Execution-class and physical evidence isolation", {
            "synthetic_for_live_detected": any(row["case_id"] == "incompatible_synthetic_for_live_camera" and row["detected"] for row in mutation_cases),
            "pending_physical_control_honest": controls_by_id["pending_z_missing_physical"]["actual_status"] == "PENDING_REAL_PHYSICAL_PRINT",
            "physical_gate_still_pending_in_reaudit": reaudit["corrected_status_counts"].get("PENDING_REAL_PHYSICAL_PRINT") == 1,
            "performance_synthetic_only": performance["synthetic_only"] is True and performance["production_storage_touched"] is False,
        }, {
            "physical_control_status": controls_by_id["pending_z_missing_physical"]["actual_status"],
            "performance_synthetic_only": performance["synthetic_only"],
        }, ["track8c2_positive_controls.json", "track8c2_performance.json"]),
        gate("R", "Private local artifact handling", {
            "private_frame_control_is_limited": controls_by_id["limited_e_private_frame"]["actual_status"] == "PASS_WITH_LIMITATIONS",
            "single_frame_control_is_limited": controls_by_id["limited_h_single_frame"]["actual_status"] == "PASS_WITH_LIMITATIONS",
            "limitations_not_unqualified_passes": controls_by_id["limited_e_private_frame"]["actual_status"] != "PASS" and controls_by_id["limited_h_single_frame"]["actual_status"] != "PASS",
        }, {
            "private_frame_status": controls_by_id["limited_e_private_frame"]["actual_status"],
            "single_frame_status": controls_by_id["limited_h_single_frame"]["actual_status"],
        }, ["track8c2_positive_controls.json"]),
        gate("S", "Verification CLI and deterministic exit semantics", {
            "core_evidence_cli_tests_pass": core_result["exit_code"] == 0,
            "cli_regression_file_present": (REPO_ROOT / "tests/evidence/test_verify_cli.py").is_file(),
            "exit_code_definitions_complete": sorted(exit_codes.values()) == [0, 1, 2, 3, 4, 5],
        }, {
            "core_pytest_exit_code": core_result["exit_code"],
            "core_passed": core_result["counts"]["passed"],
        }, ["track8c2_regression_results.json", "tests/evidence/test_verify_cli.py"]),
        gate("T", "Streaming scalability and memory behavior", {
            "all_scales_clean": performance["all_scales_stream_clean"] is True,
            "four_scales_present": [row["receipt_count"] for row in performance["scales"]] == [100, 1000, 10000, 100000],
            "100k_under_60s": 0 < benchmark_100k.get("validation_duration_s", 60) < 60,
            "100k_memory_recorded": benchmark_100k.get("peak_memory_mb", 0) > 0,
        }, benchmark_100k, ["track8c2_performance.json"]),
        gate("U", "Permanent regression protection", {
            "applicable_suite_exit_zero": core_result["exit_code"] == 0,
            "applicable_suite_tests_passed": core_result["counts"]["passed"] > 0 and core_result["counts"]["failed"] == 0 and core_result["counts"]["errors"] == 0,
            "ci_workflow_present": (REPO_ROOT / ".github/workflows/verify-evidence.yml").is_file(),
            "agents_contract_present": "Track 8C.2 independent verification contract" in (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8"),
            "full_suite_executed_and_recorded": full_result["command_text"].endswith("tests/ -q"),
            "full_suite_passed_or_environmentally_limited": full_result["exit_code"] == 0 or full_environmental_only,
        }, {
            "applicable_suite": {"exit_code": core_result["exit_code"], "counts": core_result["counts"], "runtime_s": core_result["runtime_s"]},
            "full_suite": {"exit_code": full_result["exit_code"], "counts": full_result["counts"], "runtime_s": full_result["runtime_s"]},
        }, ["track8c2_regression_results.json", ".github/workflows/verify-evidence.yml", "AGENTS.md"], limitation=full_environmental_limitation),
        gate("V", "Production safety defaults preserved", {
            "production_engine_track6c": production_flags["PRODUCTION_ENGINE"] == "track6c",
            "historical_influence_default_off": production_flags["HISTORICAL_INFLUENCE_DEFAULT"] is False,
        }, production_flags, ["track8c2_regression_results.json"]),
        gate("W", "No physical printer interaction or physical overclaim", {
            "performance_synthetic_only": performance["synthetic_only"] is True,
            "production_storage_untouched": performance["production_storage_touched"] is False,
            "physical_lifecycle_not_claimed": reaudit["corrected_status_counts"].get("PENDING_REAL_PHYSICAL_PRINT") == 1,
            "physical_experience_contract_present": "physical_experience_isolation" in capabilities,
        }, {
            "production_storage_touched": performance["production_storage_touched"],
            "physical_status_count": reaudit["corrected_status_counts"].get("PENDING_REAL_PHYSICAL_PRINT"),
        }, ["track8c2_performance.json", "track8c2_track8c1_reaudit.json"]),
        gate("X", "Publication artifact reproducibility", {
            "contract_registry_exported": len(contracts) == 39,
            "regression_commands_recorded": len(regression["runs"]) == 2,
            "final_fingerprint_matches_current_tree": final["verifier_source_frozen_sha256"] == evidence_tree_fingerprint(),
            "required_companion_reports_parse": all((REPORTS / name).is_file() for name in COMPANION_REPORTS),
        }, {
            "verifier_source_fingerprint": evidence_tree_fingerprint(),
            "regression_command_count": len(regression["runs"]),
        }, ["track8c2_execution_manifest.json", "track8c2_regression_results.json"]),
    ]


def build_summary_markdown(acceptance: dict[str, Any], audit: dict[str, Any], regression: dict[str, Any], performance: dict[str, Any]) -> str:
    lines = [
        "# Track 8C.2 verification summary",
        "",
        "This document is generated from `track8c2_acceptance.json`, `track8c2_independent_audit.json`, `track8c2_regression_results.json`, and `track8c2_performance.json`.",
        "",
        "## Acceptance result",
        "",
        f"- Overall status: `{acceptance['overall_status']}`",
        f"- Gates evaluated: `{acceptance['gate_count']}`",
        f"- Status counts: `{json.dumps(acceptance['status_counts'], sort_keys=True)}`",
        "",
        "| Gate | Result | Title |",
        "|---|---|---|",
    ]
    for row in audit["gates"]:
        lines.append(f"| {row['gate_id']} | `{row['status']}` | {row['title']} |")
    lines.extend(["", "## Regression execution", "", "| Suite | Exit | Outcome | Counts | Runtime |", "|---|---:|---|---|---:|"])
    for run in regression["runs"]:
        runtime = run["runtime_s"] if run["runtime_s"] is not None else run["wall_clock_duration_s"]
        lines.append(f"| {run['name']} | `{run['exit_code']}` | `{run.get('outcome', 'completed')}` | `{json.dumps(run['counts'], sort_keys=True)}` | `{runtime}` s |")
    lines.append("")
    lines.append("When a run is marked `terminated_after_timeout`, counts are partial pytest progress events rather than a final pytest summary and must not be interpreted as a suite pass.")
    scale = performance["scales"][-1]
    lines.extend([
        "",
        "## Streaming scale ceiling",
        "",
        f"- Receipts: `{scale['receipt_count']}`",
        f"- Validation duration: `{scale['validation_duration_s']}` s",
        f"- Peak Python allocation during validation pass: `{scale['peak_memory_mb']}` MB",
        f"- Throughput: `{scale['throughput_receipts_per_s']}` receipts/s",
        "",
        "A `PASS` in this summary means the measured artifact satisfies the publication gate; it is not a claim that physical printing, autonomous vision, or full manufacturing qualification has occurred.",
    ])
    return "\n".join(lines) + "\n"


def build_remaining_work_markdown(audit: dict[str, Any], metric: dict[str, Any], regression: dict[str, Any]) -> str:
    slicing = metric["slicing"]
    handle = metric["handle_regression"]
    historical = metric["historical_qualification"]
    vision = metric["vision"]
    full_run = regression["runs"][1]
    limited = [row for row in audit["gates"] if row["status"] == "PASS_WITH_LIMITATIONS"]
    failed = [row for row in audit["gates"] if row["status"] == "FAIL"]
    lines = [
        "# Track 8C.2 remaining work",
        "",
        "Generated from the measured publication audit and metric-reconstruction artifacts.",
        "",
        "## Evidence still unavailable or incomplete",
        "",
        f"- Real physical print lifecycle evidence remains pending; no complete print start-to-terminal lifecycle is independently verified.",
        f"- The historical real-slicing population contains `{slicing['smoke_cases']}` smoke slices over `{slicing['unique_stl_count']}` unique STL probes, with `{slicing['missing_duration_count']}` missing duration measurements, `{slicing['missing_material_count']}` missing material measurements, and an expected-case gap of `{slicing['expected_case_gap']}` cases.",
        f"- Track 7D.3 qualification still has `{historical['outstanding_historical_jobs_unexecuted']}` outstanding historical jobs unexecuted.",
        f"- Contoured-handle alternatives verified: `{handle['alternatives_verified']}/3`; the historical `NEVER_GENERATED` classification is contradicted by reconstructed evidence.",
        "- Private/local camera frames and other privacy-scoped artifacts are not publishable inputs to sanitized independent review; their absence must remain a limitation rather than being silently treated as a pass.",
        "- No labeled physical defect dataset sufficient for calibrated autonomous defect rejection is committed.",
        f"- Vision artifacts preserve only single-frame inference measurements for `{len(vision['models'])}` local models; they do not establish autonomous observer inspection or calibrated defect detection.",
        "",
        "## Full repository test-suite caveats",
        "",
        f"- Full-suite exit code: `{full_run['exit_code']}`; outcome: `{full_run.get('outcome', 'completed')}`; timed out: `{full_run.get('timed_out', False)}`; counts: `{json.dumps(full_run['counts'], sort_keys=True)}`; wall-clock duration: `{full_run['wall_clock_duration_s']}` s; recorded summary: `{full_run['summary_line']}`.",
    ]
    if full_run.get("timed_out"):
        lines.append("- Because the full suite was terminated at the documented timeout, these counts are partial progress events, not a final pytest summary; tests after the interruption point never executed.")
    diagnostics = regression.get("supplemental_diagnostics", {})
    if full_run["failure_or_error_nodeids"]:
        lines.append("- Recorded failing/error node IDs:")
        lines.extend(f"  - `{node}`" for node in full_run["failure_or_error_nodeids"])
    else:
        lines.append("- Pytest did not print failing node IDs before termination.")
    inferred = diagnostics.get("inferred_failed_nodeids_from_ordered_collection", [])
    if inferred:
        lines.append("- Node IDs inferred from the two `F` progress positions and the deterministic collected ordering (not printed by pytest before termination):")
        lines.extend(f"  - `{node}`" for node in inferred)
    interrupted = diagnostics.get("interrupted_nodeid_from_py_spy_and_ordered_collection")
    if interrupted:
        lines.append(f"- Interrupted long-running node ID identified by repeated py-spy stacks and collection ordering: `{interrupted}`.")
    isolated = diagnostics.get("isolated_failure_rerun", {})
    if isolated:
        lines.append(f"- Isolated rerun of the two inferred failures: exit `{isolated.get('exit_code')}`, counts `{json.dumps(isolated.get('counts', {}), sort_keys=True)}`, runtime `{isolated.get('runtime_s')}` s.")
        for summary in isolated.get("failure_summaries", []):
            lines.append(f"  - {summary}")
    lines.extend([
        "",
        "## Publication gates requiring attention",
        "",
    ])
    if not limited and not failed:
        lines.append("- No publication gate currently has a limitation or failure status.")
    for row in limited:
        lines.append(f"- `{row['gate_id']}` is `PASS_WITH_LIMITATIONS`: {row.get('limitation')}")
    for row in failed:
        lines.append(f"- `{row['gate_id']}` is `FAIL`: {', '.join(row['failed_checks'])}")
    lines.extend([
        "",
        "## Track 8C.3 engineering prerequisites",
        "",
        "1. Capture complete schema-v2 receipts for every required live camera, observer, queue, browser, feedback, optimizer, manufacturing, and physical-print capability.",
        "2. Execute the full 46-case real Bambu Studio slicing population with complete duration, material, artifact, engine, and logical-job denominators.",
        "3. Replay or otherwise execute the outstanding 43 historical Track 7D.3 jobs under the exact qualified policy and preserve immutable receipts.",
        "4. Collect a labeled physical-print defect dataset with occurrence-aligned camera frames, independent labels, calibration data, and privacy-aware publication boundaries.",
        "5. Execute and independently verify at least one complete physical print lifecycle before any Gate Z promotion.",
        "6. Obtain external independent review of the self-generated final challenges and publication methodology.",
        "7. Treat software instrumentation as evidence provenance, not hardware-backed proof of execution; stronger execution attestation remains future work.",
        "8. Bound repository-scale regression runtime, fix the reproducible Track 5C/Track 7E.1 preflight failures, and make the 222-job Track 7E.1 full-harness interruption test economically executable before requiring the complete `tests/` suite as a routine release gate.",
    ])
    return "\n".join(lines) + "\n"


def validate_deliverables() -> dict[str, Any]:
    docs = []
    reports = []
    for name in REQUIRED_DOCS:
        path = DOCS / name
        docs.append({"path": str(path.relative_to(REPO_ROOT)), "exists": path.is_file(), "nonempty": path.is_file() and path.stat().st_size > 0})
    for name in REQUIRED_REPORTS:
        path = REPORTS / name
        row = {"path": str(path.relative_to(REPO_ROOT)), "exists": path.is_file(), "nonempty": path.is_file() and path.stat().st_size > 0}
        if path.is_file() and path.suffix == ".json":
            try:
                json.loads(path.read_text(encoding="utf-8"))
                row["parses_cleanly"] = True
            except Exception as exc:
                row["parses_cleanly"] = False
                row["parse_error"] = repr(exc)
        elif path.is_file():
            row["parses_cleanly"] = True
        else:
            row["parses_cleanly"] = False
        reports.append(row)
    companions = []
    for name in COMPANION_REPORTS:
        path = REPORTS / name
        valid_lines = 0
        parse_error = None
        if path.is_file():
            try:
                for line in path.read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        json.loads(line)
                        valid_lines += 1
            except Exception as exc:
                parse_error = repr(exc)
        companions.append({"path": str(path.relative_to(REPO_ROOT)), "exists": path.is_file(), "valid_jsonl_rows": valid_lines, "parse_error": parse_error})
    return {
        "required_doc_count": len(REQUIRED_DOCS),
        "required_report_count": len(REQUIRED_REPORTS),
        "docs": docs,
        "reports": reports,
        "companion_jsonl_reports": companions,
        "all_docs_exist_nonempty": all(row["exists"] and row["nonempty"] for row in docs),
        "all_reports_exist_and_parse": all(row["exists"] and row["nonempty"] and row["parses_cleanly"] for row in reports),
        "all_companions_exist_and_parse": all(row["exists"] and row["valid_jsonl_rows"] > 0 and row["parse_error"] is None for row in companions),
    }


def publish(run_tests: bool = True) -> dict[str, Any]:
    started = datetime.now(timezone.utc)
    inputs = {
        "architecture": read_json("track8c2_architecture_audit.json"),
        "baseline": read_json("track8c2_baseline_reproduction.json"),
        "positive": read_json("track8c2_positive_controls.json"),
        "deterministic": read_json("track8c2_deterministic_mutations.json"),
        "properties": read_json("track8c2_property_tests.json"),
        "mutation": read_json("track8c2_verifier_mutation_score.json"),
        "final": read_json("track8c2_final_challenge.json"),
        "reaudit": read_json("track8c2_track8c1_reaudit.json"),
        "gate_comparison": read_json("track8c2_track8c1_gate_comparison.json"),
        "metric": read_json("track8c2_metric_reconstruction.json"),
        "performance": read_json("track8c2_performance.json"),
    }

    from studio.evidence.capabilities import build_default_contract_registry

    contract_registry = build_default_contract_registry().to_dict()
    contract_path = REPORTS / "track8c2_contract_registry.json"
    write_json(contract_path, contract_registry)

    supplemental_diagnostics = None
    if run_tests:
        runs = [
            run_pytest("track8c_applicable_evidence_integration_suite", CORE_PYTEST_ARGS),
            run_pytest("full_tests_directory", FULL_PYTEST_ARGS),
        ]
    else:
        prior = read_json("track8c2_regression_results.json")
        runs = prior["runs"]
        supplemental_diagnostics = prior.get("supplemental_diagnostics")
    regression = {
        "schema": "ai3d.track8c2.regression_results.v1",
        "generated_at_utc": started.isoformat(),
        "runner": "benchmarks/track8c2/publish_results.py",
        "tests_executed_by_publisher": run_tests,
        "regression_input_provenance": "executed_by_publisher" if run_tests else "operator_supplied_existing_regression_artifact",
        "runs": runs,
        "runtime_checks": run_runtime_checks(),
    }
    if supplemental_diagnostics is not None:
        regression["supplemental_diagnostics"] = supplemental_diagnostics
    regression_path = REPORTS / "track8c2_regression_results.json"
    write_json(regression_path, regression)

    context = {
        **inputs,
        "contract_registry": contract_registry,
        "regression": regression,
        "registry_diff": git_output("diff", "--", "reports/track8c1_evidence_registry.jsonl"),
    }
    gates = evaluate_acceptance_gates(context)
    counts = Counter(row["status"] for row in gates)
    audit = {
        "schema": "ai3d.track8c2.independent_audit.v1",
        "generated_at_utc": started.isoformat(),
        "method": "Each gate is evaluated from measured JSON artifacts, direct artifact checksums, or the regression commands executed by this publisher; no gate outcome is manually supplied.",
        "gate_count": len(gates),
        "status_counts": dict(sorted(counts.items())),
        "gates": gates,
    }
    write_json(REPORTS / "track8c2_independent_audit.json", audit)

    if any(row["status"] == "FAIL" for row in gates):
        overall = "FAIL"
    elif any(row["status"] == "PASS_WITH_LIMITATIONS" for row in gates):
        overall = "PASS_WITH_LIMITATIONS"
    elif all(row["status"] == "PASS" for row in gates):
        overall = "PASS"
    else:
        overall = "INVALID_EVIDENCE"
    acceptance = {
        "schema": "ai3d.track8c2.acceptance.v1",
        "generated_at_utc": started.isoformat(),
        "derived_from": "reports/track8c2_independent_audit.json",
        "overall_status": overall,
        "gate_count": len(gates),
        "passed_count": counts.get("PASS", 0),
        "pass_with_limitations_count": counts.get("PASS_WITH_LIMITATIONS", 0),
        "failed_count": counts.get("FAIL", 0),
        "status_counts": dict(sorted(counts.items())),
        "gates": [{"gate_id": row["gate_id"], "title": row["title"], "status": row["status"], "failed_checks": row["failed_checks"], "limitation": row.get("limitation")} for row in gates],
    }
    write_json(REPORTS / "track8c2_acceptance.json", acceptance)

    (REPORTS / "track8c2_summary.md").write_text(build_summary_markdown(acceptance, audit, regression, inputs["performance"]), encoding="utf-8")
    (REPORTS / "track8c2_remaining_work.md").write_text(build_remaining_work_markdown(audit, inputs["metric"], regression), encoding="utf-8")

    artifact_checksums = {}
    for path in sorted(REPORTS.glob("track8c2*")):
        if path.is_file() and path.name != "track8c2_execution_manifest.json":
            artifact_checksums[str(path.relative_to(REPO_ROOT)).replace("\\", "/")] = sha256_file(path)
    try:
        import hypothesis
        hypothesis_version = hypothesis.__version__
    except Exception:
        hypothesis_version = None
    import pytest

    manifest = {
        "schema": "ai3d.track8c2.execution_manifest.v1",
        "generated_at_utc": started.isoformat(),
        "git_revision": git_output("rev-parse", "HEAD"),
        "git_status_porcelain": git_output("status", "--porcelain"),
        "verifier_source_fingerprint_sha256": evidence_tree_fingerprint(),
        "immutable_track8c1_registry": {
            "path": str(REGISTRY.relative_to(REPO_ROOT)).replace("\\", "/"),
            "sha256": sha256_file(REGISTRY),
            "git_diff_empty": context["registry_diff"] == "",
        },
        "runtime": {
            "python_version": sys.version,
            "python_executable": sys.executable,
            "pytest_version": pytest.__version__,
            "hypothesis_version": hypothesis_version,
            "platform": platform.platform(),
            "machine": platform.machine(),
        },
        "artifact_sha256": artifact_checksums,
        "self_checksum_note": "track8c2_execution_manifest.json cannot contain the checksum of its own final serialized bytes; every other track8c2 report artifact present at publication time is checksummed above.",
    }
    write_json(REPORTS / "track8c2_execution_manifest.json", manifest)

    deliverables = validate_deliverables()
    production_engine = next((row["measured"].get("PRODUCTION_ENGINE") for row in gates if row["gate_id"] == "V"), None)
    result = {
        "schema": "ai3d.track8c2.publication_result.v1",
        "generated_at_utc": started.isoformat(),
        "overall_status": acceptance["overall_status"],
        "gate_count": acceptance["gate_count"],
        "status_counts": acceptance["status_counts"],
        "deliverables": deliverables,
        "production_engine": production_engine,
        "registry_git_diff_empty": context["registry_diff"] == "",
    }
    return result


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Publish Track 8C.2 verification results")
    parser.add_argument(
        "--use-existing-regression",
        action="store_true",
        help="Reuse an existing track8c2_regression_results.json instead of re-executing the expensive pytest commands. The artifact records tests_executed_by_publisher=false.",
    )
    args = parser.parse_args()
    result = publish(run_tests=not args.use_existing_regression)
    print(json.dumps({
        "overall_status": result["overall_status"],
        "gate_count": result["gate_count"],
        "status_counts": result["status_counts"],
        "required_doc_count": result["deliverables"]["required_doc_count"],
        "required_report_count": result["deliverables"]["required_report_count"],
        "all_docs_exist_nonempty": result["deliverables"]["all_docs_exist_nonempty"],
        "all_reports_exist_and_parse": result["deliverables"]["all_reports_exist_and_parse"],
        "all_companions_exist_and_parse": result["deliverables"]["all_companions_exist_and_parse"],
        "production_engine": result["production_engine"],
        "registry_git_diff_empty": result["registry_git_diff_empty"],
    }, indent=2, sort_keys=True))
    publication_clean = (
        result["deliverables"]["all_docs_exist_nonempty"]
        and result["deliverables"]["all_reports_exist_and_parse"]
        and result["deliverables"]["all_companions_exist_and_parse"]
        and result["production_engine"] == "track6c"
        and result["registry_git_diff_empty"]
    )
    return 0 if publication_clean else 1


if __name__ == "__main__":
    raise SystemExit(main())
