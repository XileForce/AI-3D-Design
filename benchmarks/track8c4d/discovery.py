"""Read-only four-setting discovery reconstruction from 8C.4B traces."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
ARCHIVED_INDICES = (0, 3, 10, 15)
THREE_INDICES = (0, 3, 10)
ARMS = (
    "PAIRWISE@8",
    "HIERARCHICAL_PAIRWISE@8",
    "COST_AWARE_HIERARCHICAL_PAIRWISE@8",
    "GEOMETRY_WEIGHTED_MAXIMIN@8",
)


def _settings(compiled: dict[str, Any] | None) -> tuple[Any, ...]:
    compiled = compiled or {}
    return (
        compiled.get("layer_height_mm"),
        compiled.get("wall_loops"),
        compiled.get("infill_density_pct"),
        compiled.get("infill_pattern"),
        compiled.get("supports"),
    )


def reconstruct_four_setting(comparison: dict[str, Any] | None = None) -> dict[str, Any]:
    comparison = comparison or json.loads((ROOT / "reports" / "track8c4b_comparison.json").read_text(encoding="utf-8"))
    findings: list[str] = []
    wins = Counter()
    arm_match = {arm: 0 for arm in ARMS}
    usable = 0
    three_match = 0
    fourth_only = 0
    extra = 0.0
    saturn = 0.0
    rows = []
    for case in comparison.get("results") or []:
        hier = (case.get("arms") or {}).get("HIERARCHICAL_PAIRWISE@8") or {}
        if hier.get("status") != "SUCCEEDED":
            continue
        usable += 1
        evals = {row.get("index"): row for row in hier.get("evaluations") or []}
        missing = [idx for idx in ARCHIVED_INDICES if idx not in evals]
        if missing:
            findings.append(f"missing_candidates:{case.get('case_id')}:{missing}")
            continue
        selected = hier.get("selected") or {}
        for idx in ARCHIVED_INDICES:
            row = evals[idx]
            if row.get("status") == "SUCCEEDED" and _settings(row.get("compiled")) == _settings(selected.get("compiled")) and row.get("duration_s") == selected.get("duration_s"):
                wins[idx] += 1
                break
        three = [evals[i] for i in THREE_INDICES if evals[i].get("status") == "SUCCEEDED" and evals[i].get("duration_s") is not None]
        four = [evals[i] for i in ARCHIVED_INDICES if evals[i].get("status") == "SUCCEEDED" and evals[i].get("duration_s") is not None]
        best3 = min(three, key=lambda row: float(row["duration_s"])) if three else None
        best4 = min(four, key=lambda row: float(row["duration_s"])) if four else None
        if best3 and selected.get("duration_s") == best3.get("duration_s"):
            three_match += 1
        elif best4 and selected.get("duration_s") == best4.get("duration_s"):
            fourth_only += 1
            delta = float(best3["duration_s"]) - float(best4["duration_s"]) if best3 and best4 else 0.0
            extra += delta
            if "saturn_v_rocket_body" in str(case.get("case_id")):
                saturn += delta
        for arm in ARMS:
            payload = (case.get("arms") or {}).get(arm) or {}
            arm_evals = {row.get("index"): row for row in payload.get("evaluations") or []}
            subset = [arm_evals[i] for i in ARCHIVED_INDICES if i in arm_evals and arm_evals[i].get("status") == "SUCCEEDED" and arm_evals[i].get("duration_s") is not None]
            if not subset:
                findings.append(f"missing_subset:{case.get('case_id')}:{arm}")
                continue
            best = min(subset, key=lambda row: float(row["duration_s"]))
            chosen = payload.get("selected") or {}
            if best.get("duration_s") == chosen.get("duration_s") and _settings(best.get("compiled")) == _settings(chosen.get("compiled")):
                arm_match[arm] += 1
        rows.append({"case_id": case.get("case_id"), "selected_duration_s": selected.get("duration_s")})
    return {
        "usable_cases": usable,
        "wins_by_archived_index": {str(k): v for k, v in wins.items()},
        "arm_match": arm_match,
        "three_setting_ties_eight_trial": three_match,
        "fourth_setting_only_improvements": fourth_only,
        "additional_gross_seconds": extra,
        "saturn_v_additional_gross_seconds": saturn,
        "findings": findings,
        "fastest_observed_not_native": True,
        "shared_artifacts_not_independent_replications": True,
        "rows": rows,
    }
