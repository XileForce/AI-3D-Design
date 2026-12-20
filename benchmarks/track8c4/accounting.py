"""Expense and duration accounting for Track 8C.4 harness executions."""
from __future__ import annotations

from typing import Any


def account_job(record: dict[str, Any]) -> dict[str, Any]:
    duration = record.get("duration_s")
    filament = record.get("filament_g")
    expense = record.get("evaluation_expense_s")
    missing = []
    if duration is None:
        missing.append("duration")
    if filament is None:
        missing.append("filament")
    return {
        "job_id": record.get("job_id"),
        "duration_s": duration,
        "filament_g": filament,
        "evaluation_expense_s": expense,
        "missing": missing,
        "complete": not missing and record.get("status") == "SUCCEEDED",
        "backend": record.get("backend"),
        "estimate_class": "simulated_fixture" if record.get("backend") == "SIMULATED" else "real_slicer",
    }
