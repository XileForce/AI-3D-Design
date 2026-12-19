"""Generate markdown summary strictly from audited evidence files."""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def generate_summary(out_path: Path | None = None) -> str:
    audit_path = REPO_ROOT / "reports" / "track8c1_independent_audit.json"
    neg_path = REPO_ROOT / "reports" / "track8c1_negative_acceptance.json"
    audit = json.loads(audit_path.read_text(encoding="utf-8")) if audit_path.is_file() else {"gates": [], "gate_counts": {}}
    neg = json.loads(neg_path.read_text(encoding="utf-8")) if neg_path.is_file() else {}

    lines = [
        "# Track 8C.1 Summary (Evidence-Derived)",
        "",
        f"- Total receipts read: `{audit.get('total_receipts_read', 0)}`",
        f"- Negative acceptance mutations detected: `{neg.get('mutations_detected', 0)}/{neg.get('mutations_total', 0)}`",
        f"- Gate counts: `{json.dumps(audit.get('gate_counts', {}), sort_keys=True)}`",
        "",
        "## Acceptance Gates",
        "",
        "| Gate | Capability | Status | Receipts | Reasons |",
        "|---|---|---|---:|---|",
    ]
    for g in audit.get("gates", []):
        reasons = ", ".join(g.get("reasons") or []) or "-"
        lines.append(
            f"| {g['gate_id']} | `{g['capability']}` | `{g['status']}` | {g.get('receipt_count', 0)} | {reasons} |"
        )
    text = "\n".join(lines) + "\n"
    target = out_path or (REPO_ROOT / "reports" / "track8c1_summary.md")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return text


if __name__ == "__main__":
    print(generate_summary())
