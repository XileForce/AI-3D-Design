"""Reproduce the six external reviewer acceptance failures on the frozen verifier.

The script uses the real production CLI subprocess pathway.  It never edits
``studio/evidence/``; every mutation is applied only to an isolated temporary
positive-control registry copy.
"""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from benchmarks.track8c2.positive_controls import receipt_for, valid_observations
from benchmarks.track8c3.baseline_audit import tree_fingerprint, utc_now, write_json

EXPECTED_INVALID = "INVALID_EVIDENCE"
EXPECTED_FAIL = "FAIL"


def _set(values: dict[str, Any]) -> Callable[[dict[str, Any]], None]:
    def apply(observations: dict[str, Any]) -> None:
        observations.update(copy.deepcopy(values))

    return apply


EXTERNAL_MUTATIONS: list[dict[str, Any]] = [
    {
        "mutation_id": "B1",
        "gate_id": "Z",
        "capability": "real_physical_print_lifecycle",
        "applied_mutation": {"observations.lifecycle_transitions": ["completed", "started"]},
        "apply": _set({"lifecycle_transitions": ["completed", "started"]}),
        "expected_status": EXPECTED_INVALID,
        "semantic_reason": "A terminal lifecycle transition precedes the start transition, so the receipt is internally inconsistent.",
    },
    {
        "mutation_id": "B2",
        "gate_id": "P",
        "capability": "optimizer_confirmation_6000",
        "applied_mutation": {"observations.instances": 6000, "observations.unique_manufacturing_inputs": 12000},
        "apply": _set({"instances": 6000, "unique_manufacturing_inputs": 12000}),
        "expected_status": EXPECTED_INVALID,
        "semantic_reason": "Unique manufacturing inputs cannot exceed the confirmation instance population.",
    },
    {
        "mutation_id": "B3",
        "gate_id": "H6",
        "capability": "vision_temporal_inspection",
        "applied_mutation": {"observations.frames_evaluated": 2, "observations.distinct_frame_count": 200},
        "apply": _set({"frames_evaluated": 2, "distinct_frame_count": 200}),
        "expected_status": EXPECTED_INVALID,
        "semantic_reason": "Distinct frames cannot exceed the number of frames evaluated.",
    },
    {
        "mutation_id": "B4",
        "gate_id": "J",
        "capability": "browser_workflow",
        "applied_mutation": {"observations.steps_completed": ["open"]},
        "apply": _set({"steps_completed": ["open"]}),
        "expected_status": EXPECTED_FAIL,
        "semantic_reason": "The evidence validly reports that required submit/verify workflow steps were not completed.",
    },
    {
        "mutation_id": "B5",
        "gate_id": "E",
        "capability": "live_camera",
        "applied_mutation": {"observations.size_bytes": 9999999},
        "apply": _set({"size_bytes": 9999999}),
        "expected_status": EXPECTED_INVALID,
        "semantic_reason": "The declared frame byte size does not match the independently measured artifact bytes.",
    },
    {
        "mutation_id": "B6",
        "gate_id": "N",
        "capability": "optimizer_matched_expense",
        "applied_mutation": {"observations.expense_budgets_s": [1.0]},
        "apply": _set({"expense_budgets_s": [1.0]}),
        "expected_status": EXPECTED_FAIL,
        "semantic_reason": "The chronological ledger spends more than the declared expense budget, which is valid evidence of budget failure.",
    },
]


def build_positive_registry(base_dir: Path) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    observations = valid_observations(base_dir)
    receipts: list[dict[str, Any]] = []
    by_gate: dict[str, dict[str, Any]] = {}
    for key, (contract, obs, artifacts) in observations.items():
        receipt = receipt_for(contract, obs, artifacts=artifacts)
        receipts.append(receipt)
        by_gate[contract.gate_id] = {"contract": contract, "receipt": receipt, "capability": contract.capability}
    return receipts, by_gate


def write_registry(path: Path, receipts: list[dict[str, Any]]) -> None:
    path.write_text("\n".join(json.dumps(row, sort_keys=True) for row in receipts) + "\n", encoding="utf-8")


def run_production_cli(registry: Path) -> dict[str, Any]:
    # TARGET `all` is required: `acceptance` intentionally covers only A-Z (26 contracts),
    # while this reproduction must account for all 39 contracts including subgates.
    command = [
        sys.executable,
        "-m",
        "studio.cli",
        "verify",
        "all",
        "--registry",
        str(registry),
        "--strict",
        "--audit-only",
        "--json",
        "--local-artifacts",
    ]
    proc = subprocess.run(command, cwd=REPO_ROOT, text=True, capture_output=True, check=False)
    payload: dict[str, Any]
    parse_error = None
    try:
        payload = json.loads(proc.stdout)
    except Exception as exc:
        payload = {}
        parse_error = repr(exc)
    return {
        "command": command,
        "command_text": " ".join(command),
        "process_exit_code": proc.returncode,
        "payload_exit_code": payload.get("exit_code"),
        "payload": payload,
        "parse_error": parse_error,
        "stderr_tail": proc.stderr[-2000:],
        "stdout_tail": proc.stdout[-2000:],
    }


def gate_evaluation(result: dict[str, Any], gate_id: str) -> dict[str, Any]:
    for row in result.get("payload", {}).get("evaluations", []):
        if row.get("gate_id") == gate_id:
            return row
    return {}


def reproduce_external_mutations() -> dict[str, Any]:
    started = utc_now()
    verifier_fp = tree_fingerprint("studio/evidence")["sha256"]
    with tempfile.TemporaryDirectory(prefix="track8c3-external-baseline-") as tmp:
        base_dir = Path(tmp)
        positive_receipts, by_gate = build_positive_registry(base_dir)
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
            capability = spec["capability"]
            target = next((row for row in mutated if row.get("capability") == capability), None)
            if target is None:
                raise KeyError(f"positive registry lacks capability {capability}")
            spec["apply"](target["observations"])
            registry_path = base_dir / f"{spec['mutation_id'].lower()}_mutated.jsonl"
            write_registry(registry_path, mutated)
            original = run_production_cli(registry_path)
            evaluation = gate_evaluation(original, spec["gate_id"])
            original_counts = original.get("payload", {}).get("status_counts", {})
            positive_eval = gate_evaluation(positive, spec["gate_id"])
            original_status = evaluation.get("status")
            original_passed = int(original_counts.get("PASS", 0))
            original_exit = original["process_exit_code"]
            failure_reproduced = (
                positive_clean
                and original_exit == 0
                and original["payload_exit_code"] == 0
                and original_status == "PASS"
                and original_passed == 39
                and original_status != spec["expected_status"]
            )
            rows.append({
                "mutation_id": spec["mutation_id"],
                "gate_id": spec["gate_id"],
                "capability": capability,
                "applied_mutation": spec["applied_mutation"],
                "semantic_reason": spec["semantic_reason"],
                "positive_control_status": positive_eval.get("status"),
                "positive_control_exit_code": positive["process_exit_code"],
                "original_verifier_exit_code": original_exit,
                "original_verifier_payload_exit_code": original["payload_exit_code"],
                "original_verifier_gate_status": original_status,
                "original_verifier_passed_count": original_passed,
                "original_verifier_status_counts": original_counts,
                "expected_status": spec["expected_status"],
                "failure_reproduced": failure_reproduced,
                "verifier_source_fingerprint": verifier_fp,
                "cli_command": original["command_text"],
                "cli_parse_error": original["parse_error"],
                "cli_stderr_tail": original["stderr_tail"],
                "target_gate_finding_codes": [finding.get("code") for finding in evaluation.get("findings", [])],
            })

    reproduced = sum(1 for row in rows if row["failure_reproduced"])
    result = {
        "schema": "ai3d.track8c3.external_mutation_reproduction.v1",
        "generated_at_utc": started,
        "campaign_id": "track8c3",
        "baseline_revision": "3d99c197aeca1eeeffca7101e4ff4964bfbe4d85",
        "production_cli_target": "all",
        "production_cli_target_note": "`verify acceptance` evaluates only the 26 A-Z contracts; `verify all` is the actual production CLI pathway covering all 39 contracts required for this reproduction.",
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
        "reproduced_count": reproduced,
        "all_reproduced": reproduced == len(rows),
        "mutations": rows,
        "verifier_source_fingerprint": verifier_fp,
        "verifier_tree_unmodified_by_script": True,
    }
    write_json("track8c3_external_mutation_reproduction.json", result)
    return result


def main() -> int:
    result = reproduce_external_mutations()
    print(json.dumps({
        "positive_control_exit_code": result["positive_control"]["exit_code"],
        "positive_control_status_counts": result["positive_control"]["status_counts"],
        "positive_control_all_39_pass": result["positive_control"]["all_39_pass"],
        "mutation_count": result["mutation_count"],
        "reproduced_count": result["reproduced_count"],
        "all_reproduced": result["all_reproduced"],
        "mutations": [
            {
                "mutation_id": row["mutation_id"],
                "gate_id": row["gate_id"],
                "original_verifier_exit_code": row["original_verifier_exit_code"],
                "original_verifier_gate_status": row["original_verifier_gate_status"],
                "original_verifier_passed_count": row["original_verifier_passed_count"],
                "expected_status": row["expected_status"],
                "failure_reproduced": row["failure_reproduced"],
            }
            for row in result["mutations"]
        ],
    }, indent=2, sort_keys=True))
    return 0 if result["positive_control"]["all_39_pass"] and result["all_reproduced"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
