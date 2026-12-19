"""Phase A: Independent baseline reproduction of the six Track 8C.1 acceptance failures.

Runs against the committed Track 8C.1 evidence registry and the unmodified Track 8C.1
evaluator (revision 545f14bd84a37aaf25c55530c50e3b49db8dd0da) on isolated in-memory
copies of the receipts. Never modifies reports/track8c1_evidence_registry.jsonl.
"""

from __future__ import annotations

import copy
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from benchmarks.track8c1.acceptance_rules import TRACK8C1_GATES
from studio.evidence.provenance import fingerprint_sources, git_revision, sha256_file, sha256_json
from studio.evidence.storage import load_receipts
from studio.evidence.validation import evaluate_gate

BASELINE_REVISION = "545f14bd84a37aaf25c55530c50e3b49db8dd0da"
VERIFIER_FILES = [
    REPO_ROOT / "studio" / "evidence" / "validation.py",
    REPO_ROOT / "studio" / "evidence" / "schema.py",
    REPO_ROOT / "benchmarks" / "track8c1" / "acceptance_rules.py",
    REPO_ROOT / "benchmarks" / "track8c1" / "independent_audit.py",
]

REVIEWER_MUTATIONS: list[dict[str, Any]] = [
    {
        "id": "mutation_1_observer_never_operated",
        "title": "Observer never operated",
        "gate_id": "D",
        "capability": "observer_lifecycle",
        "mutation": {
            "worker_started": False,
            "heartbeat_verified": False,
            "worker_stopped": False,
        },
        "expected_valid_statuses": ["FAIL", "INVALID_EVIDENCE"],
        "previously_observed_status": "PASS",
    },
    {
        "id": "mutation_2_hybrid_never_executed",
        "title": "Hybrid algorithm never executed",
        "gate_id": "L",
        "capability": "optimizer_hybrid_reference",
        "mutation": {
            "hybrid_actual_invoked": False,
        },
        "expected_valid_statuses": ["FAIL", "INVALID_EVIDENCE"],
        "previously_observed_status": "PASS",
    },
    {
        "id": "mutation_3_empty_confirmation_population",
        "title": "Empty confirmation population",
        "gate_id": "P",
        "capability": "optimizer_confirmation_6000",
        "mutation": {
            "instances": 0,
            "families": 0,
            "bootstrap_draws": 0,
        },
        "expected_valid_statuses": ["FAIL", "INVALID_EVIDENCE"],
        "previously_observed_status": "PASS",
    },
    {
        "id": "mutation_4_production_safety_failure",
        "title": "Production safety failure",
        "gate_id": "Y",
        "capability": "production_safety_defaults",
        "mutation": {
            "readonly_printer": False,
            "history_influence_enabled": True,
            "production_engine": "unknown",
        },
        "expected_valid_statuses": ["FAIL", "INVALID_EVIDENCE"],
        "previously_observed_status": "PASS",
    },
    {
        "id": "mutation_5_no_real_slicing_executed",
        "title": "No real slicing executed",
        "gate_id": "R",
        "capability": "real_slicing_pairwise",
        "mutation": {
            "cases_verified": 0,
            "cases_total": 0,
            "engines_executed": [],
        },
        "expected_valid_statuses": ["FAIL", "INVALID_EVIDENCE"],
        "previously_observed_status": "PASS_WITH_LIMITATIONS",
    },
    {
        "id": "mutation_6_negative_tests_detect_nothing",
        "title": "Negative tests detect nothing",
        "gate_id": "C",
        "capability": "negative_acceptance",
        "mutation": {
            "mutations_detected": 0,
        },
        "expected_valid_statuses": ["FAIL", "INVALID_EVIDENCE"],
        "previously_observed_status": "PASS",
    },
]


def run_baseline_reproduction(
    registry_path: Path | None = None,
    out_path: Path | None = None,
) -> dict[str, Any]:
    reg_path = registry_path or (REPO_ROOT / "reports" / "track8c1_evidence_registry.jsonl")
    original_receipts = load_receipts(reg_path)
    spec_by_gate = {s.gate_id: s for s in TRACK8C1_GATES}

    current_rev = git_revision(REPO_ROOT)
    verifier_fp = fingerprint_sources(VERIFIER_FILES, repo_root=REPO_ROOT)
    registry_sha = sha256_file(reg_path)

    reproductions: list[dict[str, Any]] = []
    for case in REVIEWER_MUTATIONS:
        spec = spec_by_gate[case["gate_id"]]
        orig_res = evaluate_gate(spec, original_receipts, base_dir=REPO_ROOT)

        # Locate original matching SUCCEEDED receipt(s) for fingerprint recording
        matching_orig = [
            r for r in original_receipts
            if isinstance(r, dict)
            and r.get("capability") == case["capability"]
            and r.get("execution_status") == "SUCCEEDED"
        ]
        orig_receipt_fps = [
            {"execution_id": r.get("execution_id"), "sha256": sha256_json(r)}
            for r in matching_orig
        ]

        # Apply mutation to isolated deep copy of all matching receipts
        mutated_receipts = copy.deepcopy(original_receipts)
        for r in mutated_receipts:
            if isinstance(r, dict) and r.get("capability") == case["capability"]:
                obs = r.setdefault("observations", {})
                obs.update(copy.deepcopy(case["mutation"]))

        mutated_res = evaluate_gate(spec, mutated_receipts, base_dir=REPO_ROOT)
        reproduced = (
            mutated_res["status"] == case["previously_observed_status"]
            and mutated_res["status"] not in case["expected_valid_statuses"]
        )

        reproductions.append({
            "id": case["id"],
            "title": case["title"],
            "original_gate": case["gate_id"],
            "capability": case["capability"],
            "original_receipt_fingerprints": orig_receipt_fps,
            "original_acceptance_status": orig_res["status"],
            "applied_mutation": case["mutation"],
            "mutated_acceptance_status": mutated_res["status"],
            "expected_acceptance_status": " or ".join(case["expected_valid_statuses"]),
            "previously_observed_status": case["previously_observed_status"],
            "failure_reproduced": reproduced,
            "executed_verifier_fingerprint": verifier_fp,
        })

    payload = {
        "schema_version": 1,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "expected_baseline_revision": BASELINE_REVISION,
        "actual_starting_revision": current_rev,
        "revision_matches_baseline": current_rev == BASELINE_REVISION,
        "registry_path": str(reg_path.relative_to(REPO_ROOT)),
        "registry_sha256": registry_sha,
        "total_receipts_in_registry": len(original_receipts),
        "verifier_files": [str(p.relative_to(REPO_ROOT)) for p in VERIFIER_FILES],
        "verifier_file_sha256s": {
            str(p.relative_to(REPO_ROOT)): sha256_file(p) for p in VERIFIER_FILES
        },
        "executed_verifier_fingerprint": verifier_fp,
        "total_mutations": len(reproductions),
        "reproduced_count": sum(1 for r in reproductions if r["failure_reproduced"]),
        "all_six_reproduced": all(r["failure_reproduced"] for r in reproductions),
        "reproductions": reproductions,
    }

    target = out_path or (REPO_ROOT / "reports" / "track8c2_baseline_reproduction.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return payload


if __name__ == "__main__":
    result = run_baseline_reproduction()
    print(json.dumps({
        "revision_matches_baseline": result["revision_matches_baseline"],
        "reproduced_count": result["reproduced_count"],
        "total_mutations": result["total_mutations"],
        "all_six_reproduced": result["all_six_reproduced"],
        "summary": [
            (r["original_gate"], r["capability"], r["original_acceptance_status"], "->", r["mutated_acceptance_status"], r["failure_reproduced"])
            for r in result["reproductions"]
        ],
    }, indent=2))
