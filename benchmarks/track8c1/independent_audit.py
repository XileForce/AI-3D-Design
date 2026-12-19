"""Independent acceptance evaluator for Track 8C.1.

Strictly Layer C: reads execution receipts from disk, NEVER runs producers,
NEVER manufactures missing evidence, and NEVER hardcodes PASS.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from benchmarks.track8c1.acceptance_rules import TRACK8C1_GATES
from studio.evidence.storage import load_receipts
from studio.evidence.validation import evaluate_gate


def run_independent_audit(
    registry_path: Path | None = None,
    *,
    base_dir: Path | None = None,
    out_audit: Path | None = None,
    out_acceptance: Path | None = None,
) -> dict[str, Any]:
    reg_path = registry_path or (REPO_ROOT / "reports" / "track8c1_evidence_registry.jsonl")
    receipts = load_receipts(reg_path)
    gate_results: list[dict[str, Any]] = []
    for spec in TRACK8C1_GATES:
        res = evaluate_gate(spec, receipts, base_dir=base_dir or REPO_ROOT)
        res["description"] = spec.notes
        gate_results.append(res)

    # Gate Z requires a real physical print started manually by the user
    gate_z = {
        "gate_id": "Z",
        "capability": "real_physical_print_lifecycle",
        "status": "PENDING_REAL_PHYSICAL_PRINT",
        "reasons": ["no_new_physical_print_initiated_during_8c1"],
        "receipt_count": 0,
        "description": "Actual full physical print lifecycle verified when available.",
    }
    for r in receipts:
        if r.get("capability") == "real_physical_print_lifecycle" and r.get("execution_kind") == "PHYSICAL_MANUFACTURING":
            gate_z["status"] = "PASS" if r.get("execution_status") == "SUCCEEDED" else "FAIL"
            gate_z["receipt_count"] += 1
            gate_z["reasons"] = []
    gate_results.append(gate_z)

    counts: dict[str, int] = {}
    for g in gate_results:
        st = g["status"]
        counts[st] = counts.get(st, 0) + 1

    payload = {
        "schema_version": 1,
        "registry_path": str(reg_path),
        "total_receipts_read": len(receipts),
        "gate_counts": counts,
        "gates": gate_results,
        "all_required_passed": all(
            g["status"] in {"PASS", "PASS_WITH_LIMITATIONS", "PENDING_REAL_PHYSICAL_PRINT"}
            for g in gate_results
        ),
    }

    if out_audit is not None:
        out_audit.parent.mkdir(parents=True, exist_ok=True)
        out_audit.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    if out_acceptance is not None:
        out_acceptance.parent.mkdir(parents=True, exist_ok=True)
        out_acceptance.write_text(
            json.dumps({
                "gates": {g["gate_id"]: g["status"] for g in gate_results},
                "gate_counts": counts,
                "all_required_passed": payload["all_required_passed"],
            }, indent=2, sort_keys=True),
            encoding="utf-8",
        )
    return payload


if __name__ == "__main__":
    result = run_independent_audit(
        out_audit=REPO_ROOT / "reports" / "track8c1_independent_audit.json",
        out_acceptance=REPO_ROOT / "reports" / "track8c1_acceptance.json",
    )
    print(json.dumps(result["gate_counts"], indent=2))
