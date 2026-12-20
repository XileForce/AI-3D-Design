"""Actual Track 8C.4 manufacturing manifests recovered from prior reports."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "reports"


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _portable_source(source: str | None) -> str | None:
    if not source:
        return None
    text = str(source).replace("\\\\?\\", "").replace("\\", "/")
    marker = "/AI-3D-Design/"
    if marker in text:
        return text.split(marker, 1)[1]
    return text


def load_track7e3_jobs() -> list[dict[str, Any]]:
    path = REPORTS / "track7e3_full.json"
    payload = _load(path)
    jobs = []
    for row in payload.get("jobs") or []:
        jobs.append({
            "id": row.get("id"),
            "fixture": row.get("fixture"),
            "material": row.get("material"),
            "profile": row.get("profile"),
            "arm": row.get("arm"),
            "policy": row.get("policy"),
            "expected_rejection": row.get("expected_rejection"),
            "geometry_sha256": row.get("geometry_sha256"),
            "geometry_reference": _portable_source(row.get("source")),
            "optional": bool(row.get("optional")),
            "reject_material_mismatch": bool(row.get("reject_material_mismatch")),
            "require_support": bool(row.get("require_support")),
            "require_ironing": bool(row.get("require_ironing")),
            "require_brim": bool(row.get("require_brim")),
        })
    return jobs


def smoke_cases(jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [row for row in jobs if str(row.get("id") or "").startswith("smoke_")]


def comparable_cases(jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Comparable manufacturing cases: fixture/material pairs with Track 6C and Hybrid arms."""
    by_pair: dict[tuple[str, str], dict[str, Any]] = {}
    for row in jobs:
        if str(row.get("id") or "").startswith("smoke_"):
            continue
        key = (str(row.get("fixture")), str(row.get("material")))
        entry = by_pair.setdefault(key, {
            "case_id": f"{row.get('fixture')}:{row.get('material')}",
            "fixture": row.get("fixture"),
            "material": row.get("material"),
            "geometry_sha256": row.get("geometry_sha256"),
            "geometry_reference": row.get("geometry_reference"),
            "arms": [],
            "job_ids": [],
        })
        entry["arms"].append(row.get("arm"))
        entry["job_ids"].append(row.get("id"))
    comparable = []
    for entry in by_pair.values():
        arms = set(entry["arms"])
        if "track6c" in arms and any(str(arm).startswith("hybrid") for arm in arms):
            entry["arms"] = sorted(arms)
            comparable.append(entry)
    comparable.sort(key=lambda row: row["case_id"])
    return comparable


def historical_engine_jobs(jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [row for row in jobs if row.get("arm") == "hybrid_7d3_reference"]


def f1_cases(jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [row for row in jobs if "f1" in str(row.get("fixture") or "").lower()]


def handle_cases(jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [row for row in jobs if "handle" in str(row.get("fixture") or "").lower()]


def qualification_manifest() -> dict[str, Any]:
    jobs = load_track7e3_jobs()
    smoke = smoke_cases(jobs)
    comparable = comparable_cases(jobs)
    historical = historical_engine_jobs(jobs)
    f1 = f1_cases(jobs)
    handle = handle_cases(jobs)
    return {
        "track": "8C.4",
        "source_report": "reports/track7e3_full.json",
        "smoke": {"count": len(smoke), "cases": smoke},
        "comparable_manufacturing_cases": {"count": len(comparable), "cases": comparable},
        "historical_engine_jobs": {"count": len(historical), "cases": historical},
        "f1_rejection_cases": {"count": len(f1), "cases": f1},
        "handle_regression_cases": {"count": len(handle), "cases": handle},
        "population_separation": {
            "smoke_and_comparable_not_combined": True,
            "historical_engine_jobs_separate": True,
            "f1_separate": True,
            "handle_separate": True,
        },
        "claimed_previous_counts": {
            "comparable_manufacturing_cases": 41,
            "historical_engine_jobs": 43,
            "note": "Counts below are enumerated from reports/track7e3_full.json rather than assumed.",
        },
        "enumerated_counts": {
            "smoke": len(smoke),
            "comparable": len(comparable),
            "historical_engine_jobs": len(historical),
            "f1": len(f1),
            "handle": len(handle),
            "all_jobs": len(jobs),
        },
    }


def historical_manifest() -> dict[str, Any]:
    payload = qualification_manifest()
    return {
        "historical_revision": "7f9213402ca1c98dddb3d78a9ceb285eb34ec211",
        "historical_engine_jobs": payload["historical_engine_jobs"],
        "comparable_manufacturing_cases": payload["comparable_manufacturing_cases"],
        "smoke": payload["smoke"],
        "f1_rejection_cases": payload["f1_rejection_cases"],
        "handle_regression_cases": payload["handle_regression_cases"],
        "enumerated_counts": payload["enumerated_counts"],
        "isolation": "Historical source must be loaded from the recorded revision in an isolated worktree.",
    }
