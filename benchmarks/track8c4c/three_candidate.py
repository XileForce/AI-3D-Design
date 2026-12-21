"""Research-only three-candidate infill comparison.

Retrospective replay uses existing 8C.4B traces. This is not a production
promotion and not a timed three-trial execution.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.track8c4c.reconstruct import reconstruct

ROOT = Path(__file__).resolve().parents[2]


def three_candidate_policy(
    baseline_pattern: str,
    allowed_alternatives: tuple[str, ...] = ("cubic", "grid"),
    *,
    locked_pattern: str | None = None,
) -> dict[str, Any]:
    if locked_pattern:
        return {
            "candidates": [locked_pattern],
            "skipped": True,
            "reason": "locked_pattern",
        }
    ordered = [baseline_pattern]
    for pattern in allowed_alternatives:
        if pattern not in ordered:
            ordered.append(pattern)
    return {"candidates": ordered, "skipped": False, "reason": None}


def replay_existing() -> dict[str, Any]:
    payload = reconstruct()
    replay = payload["three_candidate_replay"]
    return {
        "policy": three_candidate_policy("gyroid"),
        "replay": replay,
        "production_engine": "track6c",
        "promotion": False,
        "claim": "retrospective_three_candidate_replay",
        "infill_only_claim": False,
        "note": "Settings other than infill were not independently re-verified on every 3MF in this retrospective pass.",
    }


def main() -> int:
    payload = replay_existing()
    out = ROOT / "reports" / "track8c4c_three_candidate_policy.json"
    out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload["replay"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
