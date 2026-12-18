"""Synthetic population timings for the Track 8A experience store."""

from __future__ import annotations

import json
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from studio.experience.service import relevant_experience
from studio.experience.store import ExperienceStore


def measure(count: int, root: Path) -> dict:
    store = ExperienceStore(root / str(count), profile="evaluation")
    started = time.perf_counter()
    store.bulk_synthetic(count, geometries=max(1, count // 20))
    registration_s = time.perf_counter() - started
    query = "SELECT physical_print_id FROM physical_prints WHERE project_id = ?"
    tracemalloc.start()
    query_started = time.perf_counter()
    row = store.one(query, (f"synthetic-0",))
    query_s = time.perf_counter() - query_started
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    history_started = time.perf_counter()
    advice = relevant_experience(store, {"question": "generic", "material_family": "PETG"})
    history_s = time.perf_counter() - history_started
    export_started = time.perf_counter()
    store.export_document(include_attachments=False)
    export_s = time.perf_counter() - export_started
    plan = store.explain(query, ("synthetic-0",))
    return {
        "records": count,
        "registration_s": round(registration_s, 4),
        "single_query_s": round(query_s, 6),
        "history_retrieval_s": round(history_s, 4),
        "export_s": round(export_s, 4),
        "database_bytes": store.db_path.stat().st_size,
        "query_peak_bytes": peak,
        "query_found": bool(row),
        "synthetic_rows_in_advice": advice["included_attempts"],
        "query_plan": [dict(item) for item in plan],
    }


def main() -> None:
    reports = Path("reports")
    reports.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="track8a-perf-") as temporary:
        root = Path(temporary)
        results = [measure(count, root) for count in (100, 1000, 10000)]
    payload = {
        "populations": results,
        "synthetic_excluded_from_advice": all(item["synthetic_rows_in_advice"] == 0 for item in results),
        "note": "Populations are synthetic fixtures in a temporary database. They are not production experience.",
    }
    (reports / "track8a_performance.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()
