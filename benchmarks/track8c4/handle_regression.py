"""Contoured-handle regression population for Track 8C.4."""
from __future__ import annotations

from typing import Any

from benchmarks.track8c4.manifest import handle_cases, load_track7e3_jobs


def handle_manifest() -> dict[str, Any]:
    jobs = load_track7e3_jobs()
    cases = handle_cases(jobs)
    return {
        "population": "contoured_handle_regression",
        "count": len(cases),
        "cases": cases,
        "separate_from_comparable": True,
    }
