"""Memory/time benchmark for streaming evidence verification.

Uses only synthetic receipts in temporary files.  It never touches production
registries, physical experience storage, printer state, or remote services.
"""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from studio.evidence.schema import validate_receipt
from studio.evidence.storage import verify_artifact_checksum
from studio.evidence.streaming import check_receipt_stream, detect_duplicate_receipts

SCALES = (100, 1_000, 10_000, 100_000)
OUTPUT = REPO_ROOT / "reports" / "track8c2_performance.json"


def synthetic_receipt(index: int, *, artifact: dict[str, Any] | None = None) -> dict[str, Any]:
    capability = f"bench_capability_{index % 10}"
    logical_job = f"logical-{index // 4}"
    return {
        "schema_version": 2,
        "execution_id": f"bench-exec-{index:07d}",
        "campaign_id": f"bench-campaign-{index % 3}",
        "capability": capability,
        "execution_kind": "SYNTHETIC",
        "producer": {"name": "track8c2-performance-benchmark", "version": "1.0"},
        "source_revision": "performance-benchmark",
        "source_fingerprint": "benchmark-source",
        "configuration_fingerprint": "benchmark-config",
        "input_fingerprint": f"input-{index}",
        "environment_fingerprint": "benchmark-env",
        "backend_fingerprint": "benchmark-backend",
        "started_at_utc": "2026-01-01T00:00:00Z",
        "finished_at_utc": "2026-01-01T00:00:01Z",
        "execution_status": "SUCCEEDED",
        "observations": {"logical_job_id": logical_job, "index": index, "ok": True},
        "artifact_references": [artifact] if artifact else [],
        "parent_execution_ids": [],
        "limitations": [],
        "failure_details": None,
    }


def write_population(path: Path, count: int, artifact: dict[str, Any] | None) -> None:
    previous_line: str | None = None
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for index in range(count):
            # Every 1,000th row repeats the preceding line exactly, exercising
            # duplicate detection without changing schema validity.
            if index and index % 1000 == 0 and previous_line is not None:
                line = previous_line
            else:
                line = json.dumps(synthetic_receipt(index, artifact=artifact if index < 32 else None), sort_keys=True, separators=(",", ":"))
            handle.write(line + "\n")
            previous_line = line


def measure_failure_reporting(count: int) -> float:
    bad = synthetic_receipt(0)
    bad.pop("execution_id")
    sample = min(count, 1_000)
    start = time.perf_counter()
    findings = []
    for _ in range(sample):
        ok, errors = validate_receipt(bad)
        if not ok:
            findings.append({"code": "SCHEMA_INVALID", "errors": errors})
    if not findings:
        raise RuntimeError("failure-reporting benchmark fixture unexpectedly validated")
    return time.perf_counter() - start


def benchmark_scale(root: Path, count: int) -> dict[str, Any]:
    artifact_content = (f"artifact-{count}".encode() * 128)
    artifact_path = root / f"artifact-{count}.bin"
    artifact_path.write_bytes(artifact_content)
    artifact = {"path": artifact_path.name, "sha256": hashlib.sha256(artifact_content).hexdigest()}
    registry = root / f"receipts-{count}.jsonl"
    write_population(registry, count, artifact)

    # Time validation without tracing overhead, then repeat the streaming pass
    # under tracemalloc solely to measure peak Python allocations.
    start = time.perf_counter()
    validation = check_receipt_stream(registry)
    validation_duration = time.perf_counter() - start
    tracemalloc.start()
    check_receipt_stream(registry)
    _current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    duplicate_start = time.perf_counter()
    duplicates = detect_duplicate_receipts(registry)
    duplicate_duration = time.perf_counter() - duplicate_start

    artifact_start = time.perf_counter()
    artifact_results = [verify_artifact_checksum(artifact, base_dir=root) for _ in range(32)]
    artifact_duration = time.perf_counter() - artifact_start
    if not all(ok for ok, _reason in artifact_results):
        raise RuntimeError("representative artifact checksum benchmark failed")

    failure_overhead = measure_failure_reporting(count)
    return {
        "receipt_count": count,
        "validation_duration_s": validation_duration,
        "peak_memory_mb": peak / (1024 * 1024),
        "throughput_receipts_per_s": count / validation_duration if validation_duration else None,
        "duplicate_detection_duration_s": duplicate_duration,
        "artifact_check_duration_s": artifact_duration,
        "failure_reporting_overhead_s": failure_overhead,
        "registry_bytes": registry.stat().st_size,
        "valid_receipts": validation["valid_receipts"],
        "invalid_receipts": validation["invalid_receipts"],
        "stream_clean": validation["clean"],
        "duplicate_identical_count": duplicates["identical_duplicate_count"],
        "duplicate_conflicting_count": duplicates["conflicting_duplicate_count"],
    }


def run_performance_benchmark(output_path: Path | None = None) -> dict[str, Any]:
    scales: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="track8c2-evidence-perf-") as td:
        root = Path(td)
        for count in SCALES:
            scales.append(benchmark_scale(root, count))
    result = {
        "schema": "ai3d.track8c2.performance.v1",
        "synthetic_only": True,
        "production_storage_touched": False,
        "scales": scales,
        "all_scales_stream_clean": all(row["stream_clean"] for row in scales),
        "max_scale_duration_s": scales[-1]["validation_duration_s"],
    }
    out = output_path or OUTPUT
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result


def main() -> int:
    result = run_performance_benchmark()
    print(json.dumps({
        "all_scales_stream_clean": result["all_scales_stream_clean"],
        "scales": [
            {
                "receipt_count": row["receipt_count"],
                "validation_duration_s": row["validation_duration_s"],
                "peak_memory_mb": row["peak_memory_mb"],
                "throughput_receipts_per_s": row["throughput_receipts_per_s"],
                "duplicate_detection_duration_s": row["duplicate_detection_duration_s"],
                "artifact_check_duration_s": row["artifact_check_duration_s"],
                "failure_reporting_overhead_s": row["failure_reporting_overhead_s"],
            }
            for row in result["scales"]
        ],
    }, indent=2, sort_keys=True))
    return 0 if result["all_scales_stream_clean"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
