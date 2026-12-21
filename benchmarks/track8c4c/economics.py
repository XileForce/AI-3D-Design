"""Offline economics reconstruction from 8C.4B comparison traces."""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]


def reconstruct_economics(comparison: dict[str, Any] | None = None) -> dict[str, Any]:
    comparison = comparison or json.loads((ROOT / "reports" / "track8c4b_comparison.json").read_text(encoding="utf-8"))
    per_arm: dict[str, dict[str, Any]] = {}
    failed = []
    for case in comparison.get("results") or []:
        for arm_name, arm in (case.get("arms") or {}).items():
            bucket = per_arm.setdefault(arm_name, {
                "logical_evaluations": 0,
                "cache_hits": 0,
                "uncached": 0,
                "successes": 0,
                "rejections": 0,
                "failures": 0,
                "unique_fingerprints": set(),
                "cold_start_s": 0.0,
                "warm_observed_s": 0.0,
            })
            for ev in arm.get("evaluations") or []:
                bucket["logical_evaluations"] += 1
                fp = ((ev.get("compiled") or {}).get("configuration_fingerprint"))
                if fp:
                    bucket["unique_fingerprints"].add(fp)
                elapsed = float(ev.get("elapsed_s") or 0.0)
                bucket["warm_observed_s"] += elapsed
                if ev.get("cache_hit"):
                    bucket["cache_hits"] += 1
                else:
                    bucket["uncached"] += 1
                    bucket["cold_start_s"] += elapsed
                status = ev.get("status")
                if status == "SUCCEEDED":
                    bucket["successes"] += 1
                elif status == "REJECTED":
                    bucket["rejections"] += 1
                else:
                    bucket["failures"] += 1
                    failed.append({
                        "case_id": case.get("case_id"),
                        "arm": arm_name,
                        "index": ev.get("index"),
                        "elapsed_s": elapsed,
                        "status": status,
                    })
    serializable = {}
    for arm, bucket in per_arm.items():
        serializable[arm] = {
            **{k: v for k, v in bucket.items() if k != "unique_fingerprints"},
            "unique_configurations": len(bucket["unique_fingerprints"]),
        }
    return {
        "arms": serializable,
        "failed_attempts": failed,
        "campaign_cache_hits": comparison.get("cache_hits"),
        "campaign_invocations": comparison.get("invocations"),
        "physical_evidence": False,
    }


def main() -> int:
    payload = reconstruct_economics()
    (ROOT / "reports" / "track8c4c_economics.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"arms": list(payload["arms"]), "failed": payload["failed_attempts"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
