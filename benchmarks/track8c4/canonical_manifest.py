"""Canonical Track 8C.4 job manifest with explicit cohort membership."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.track8c4.manifest import load_track7e3_jobs

ROOT = Path(__file__).resolve().parents[2]


def canonical_manifest() -> dict[str, Any]:
    jobs = load_track7e3_jobs()
    by_id = {}
    for row in jobs:
        job_id = row["id"]
        entry = by_id.setdefault(job_id, {**row, "cohorts": []})
        if str(job_id).startswith("smoke_"):
            entry["cohorts"].append("smoke")
        if row.get("arm") == "hybrid_7d3_reference":
            entry["cohorts"].append("historical_engine")
        fixture = str(row.get("fixture") or "")
        if "f1" in fixture.lower():
            entry["cohorts"].append("f1_original" if fixture.startswith("original_") else "f1_corrected")
        if fixture == "rel_contoured_handle":
            entry["cohorts"].append("contoured_handle")
        if fixture == "rel7e_curved_handle":
            entry["cohorts"].append("curved_handle")
        entry["cohorts"] = sorted(set(entry["cohorts"]))
    pairs = {}
    for row in jobs:
        if str(row.get("id") or "").startswith("smoke_"):
            continue
        key = f"{row.get('fixture')}:{row.get('material')}"
        pairs.setdefault(key, set()).add(row.get("arm"))
    comparable = sorted(
        key for key, arms in pairs.items()
        if "track6c" in arms and any(str(arm).startswith("hybrid") for arm in arms)
    )
    return {
        "schema": "track8c4.canonical_manifest.v1",
        "source_jobs": len(jobs),
        "distinct_job_ids": len(by_id),
        "jobs": [by_id[key] for key in sorted(by_id)],
        "comparable_fixture_material_pairs": comparable,
        "comparable_pair_count": len(comparable),
        "earlier_41_figure": {
            "claimed": 41,
            "enumerated_comparable_pairs": len(comparable),
            "note": "The earlier 41 figure is reconciled against enumerated fixture/material pairs rather than assumed.",
        },
        "cohort_counts": {
            "smoke": sum(1 for row in by_id.values() if "smoke" in row["cohorts"]),
            "historical_engine": sum(1 for row in by_id.values() if "historical_engine" in row["cohorts"]),
            "f1_original": sum(1 for row in by_id.values() if "f1_original" in row["cohorts"]),
            "f1_corrected": sum(1 for row in by_id.values() if "f1_corrected" in row["cohorts"]),
            "contoured_handle": sum(1 for row in by_id.values() if "contoured_handle" in row["cohorts"]),
            "curved_handle": sum(1 for row in by_id.values() if "curved_handle" in row["cohorts"]),
        },
    }


def write_manifest(path: Path | None = None) -> dict[str, Any]:
    payload = canonical_manifest()
    target = path or (ROOT / "reports" / "track8c4a_canonical_manifest.json")
    target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return payload
