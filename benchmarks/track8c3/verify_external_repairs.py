"""Verify that the six external reviewer mutations are rejected after repair."""

from __future__ import annotations

import copy
import json
import tempfile
from pathlib import Path
from typing import Any

import sys

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from benchmarks.track8c3.baseline_audit import tree_fingerprint, utc_now, write_json
from benchmarks.track8c3.reproduce_external_mutations import (
    EXTERNAL_MUTATIONS,
    build_positive_registry,
    gate_evaluation,
    run_production_cli,
    write_registry,
)

ORIGINAL_REPORT = Path("reports/track8c3_external_mutation_reproduction.json")


def _original_rows() -> dict[str, dict[str, Any]]:
    payload = json.loads(ORIGINAL_REPORT.read_text(encoding="utf-8"))
    return {row["mutation_id"]: row for row in payload.get("mutations", [])}


def _apply_with_fixture_migration(spec: dict[str, Any], observations: dict[str, Any]) -> dict[str, Any] | None:
    """Apply the original semantic mutation to the strengthened fixture.

    The strengthened Gate N positive control now carries redundant ``max_budget_s``
    metadata required by milestone 8C.3B.  The original B6 fixture had no such
    field, so synchronizing it to the mutated applicable budget preserves the exact
    semantic attack (budget 1.0 with ledger costs 2.0 + 3.0) rather than accidentally
    erasing it through a newer redundant fixture field.
    """
    spec["apply"](observations)
    if spec["mutation_id"] == "B6":
        observations["max_budget_s"] = 1.0
        return {
            "field": "observations.max_budget_s",
            "value": 1.0,
            "reason": "synchronize redundant applicable-budget metadata introduced by the strengthened positive fixture",
        }
    return None


def verify_external_repairs() -> dict[str, Any]:
    started = utc_now()
    verifier_fp = tree_fingerprint("studio/evidence")["sha256"]
    original_rows = _original_rows()
    with tempfile.TemporaryDirectory(prefix="track8c3-external-repair-") as tmp:
        base_dir = Path(tmp)
        positive_receipts, _ = build_positive_registry(base_dir)
        positive_registry = base_dir / "positive_control.jsonl"
        write_registry(positive_registry, positive_receipts)
        positive = run_production_cli(positive_registry)
        positive_counts = positive.get("payload", {}).get("status_counts", {})
        positive_clean = (
            positive["process_exit_code"] == 0
            and positive["payload_exit_code"] == 0
            and positive_counts.get("PASS") == 39
            and len(positive.get("payload", {}).get("evaluations", [])) == 39
        )

        rows: list[dict[str, Any]] = []
        for spec in EXTERNAL_MUTATIONS:
            mutated = copy.deepcopy(positive_receipts)
            target = next(row for row in mutated if row.get("capability") == spec["capability"])
            fixture_migration = _apply_with_fixture_migration(spec, target["observations"])
            registry_path = base_dir / f"{spec['mutation_id'].lower()}_corrected.jsonl"
            write_registry(registry_path, mutated)
            corrected = run_production_cli(registry_path)
            evaluation = gate_evaluation(corrected, spec["gate_id"])
            findings = evaluation.get("findings", [])
            finding_codes = [finding.get("code") for finding in findings]
            internal_errors = [finding for finding in findings if finding.get("code") == "INTERNAL_ERROR"]
            corrected_status = evaluation.get("status")
            semantic_cross_rejection = any(str(code).startswith("CROSS_FIELD_RULE_FAILED:") for code in finding_codes)
            intended_detected = bool(
                positive_clean
                and corrected_status in {"INVALID_EVIDENCE", "FAIL"}
                and semantic_cross_rejection
                and not internal_errors
                and corrected["parse_error"] is None
            )
            original = original_rows.get(spec["mutation_id"], {})
            rows.append({
                "mutation_id": spec["mutation_id"],
                "gate_id": spec["gate_id"],
                "capability": spec["capability"],
                "affected_contract": spec["capability"],
                "applied_mutation": spec["applied_mutation"],
                "fixture_migration": fixture_migration,
                "semantic_reason": spec["semantic_reason"],
                "positive_control_status": gate_evaluation(positive, spec["gate_id"]).get("status"),
                "positive_control_exit_code": positive["process_exit_code"],
                "positive_control_still_passes": positive_clean,
                "original_verifier_exit_code": original.get("original_verifier_exit_code"),
                "original_verifier_gate_status": original.get("original_verifier_gate_status"),
                "original_verifier_passed_count": original.get("original_verifier_passed_count"),
                "corrected_verifier_exit_code": corrected["process_exit_code"],
                "corrected_verifier_payload_exit_code": corrected["payload_exit_code"],
                "corrected_verifier_gate_status": corrected_status,
                "corrected_verifier_status_counts": corrected.get("payload", {}).get("status_counts", {}),
                "expected_status": spec["expected_status"],
                "rejection_reason": "; ".join(str(finding.get("message")) for finding in findings),
                "finding_codes": finding_codes,
                "intended_semantic_failure_detected": intended_detected,
                "verifier_source_fingerprint": verifier_fp,
                "cli_command": corrected["command_text"],
                "cli_stderr_tail": corrected["stderr_tail"],
            })

    detected = sum(1 for row in rows if row["intended_semantic_failure_detected"])
    result = {
        "schema": "ai3d.track8c3.external_mutation_repair.v1",
        "generated_at_utc": started,
        "campaign_id": "track8c3",
        "positive_control": {
            "exit_code": positive["process_exit_code"],
            "payload_exit_code": positive["payload_exit_code"],
            "status_counts": positive_counts,
            "evaluation_count": len(positive.get("payload", {}).get("evaluations", [])),
            "receipt_count": positive.get("payload", {}).get("receipt_count"),
            "all_39_pass": positive_clean,
            "command": positive["command_text"],
        },
        "mutation_count": len(rows),
        "detected_count": detected,
        "all_detected": detected == len(rows),
        "positive_control_still_passes": positive_clean,
        "mutations": rows,
        "verifier_source_fingerprint": verifier_fp,
    }
    write_json("track8c3_external_mutation_repair.json", result)
    return result


def main() -> int:
    result = verify_external_repairs()
    print(json.dumps({
        "positive_control_exit_code": result["positive_control"]["exit_code"],
        "positive_control_status_counts": result["positive_control"]["status_counts"],
        "positive_control_all_39_pass": result["positive_control"]["all_39_pass"],
        "mutation_count": result["mutation_count"],
        "detected_count": result["detected_count"],
        "all_detected": result["all_detected"],
        "positive_control_still_passes": result["positive_control_still_passes"],
        "mutations": [
            {
                "mutation_id": row["mutation_id"],
                "gate_id": row["gate_id"],
                "corrected_verifier_exit_code": row["corrected_verifier_exit_code"],
                "corrected_verifier_gate_status": row["corrected_verifier_gate_status"],
                "intended_semantic_failure_detected": row["intended_semantic_failure_detected"],
                "finding_codes": row["finding_codes"],
            }
            for row in result["mutations"]
        ],
    }, indent=2, sort_keys=True))
    return 0 if result["all_detected"] and result["positive_control_still_passes"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
