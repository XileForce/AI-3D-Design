"""Independent reconstruction of Track 8C.3B headline results.

Hardcoded mutation successes from the reviewed 8C.3B auditor have been removed.
Track 8C.3C mutation testing is authoritative; this module reconstructs stored
8C.3B shards without unconditional acceptance.
"""
from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Any

from benchmarks.track8c3c.independent_audit import (
    audit_payload,
    independent_regret,
    reconstruct_instances,
    run_mutation_suite,
)

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / "benchmarks" / "track8c3b" / "work"
REPORTS = ROOT / "reports"


def _load_shards(campaign_id: str) -> list[dict[str, Any]]:
    folder = WORK / campaign_id
    rows = []
    if not folder.exists():
        return rows
    for path in sorted(folder.glob("*.json.gz")):
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            rows.append(json.load(handle))
    return rows


def reconstruct(campaign_id: str) -> dict[str, Any]:
    instances = _load_shards(campaign_id)
    reconstructed = reconstruct_instances(instances)
    reconstructed["campaign_id"] = campaign_id
    reconstructed["mean_regret"] = reconstructed.get("mean_regret")
    return reconstructed


def compare_to_report(reconstructed: dict[str, Any], report: dict[str, Any]) -> list[str]:
    from benchmarks.track8c3c.independent_audit import compare_to_report as compare
    return compare(reconstructed, report)


def corruption_tests(campaign_id: str, report: dict[str, Any]) -> dict[str, Any]:
    mutations = run_mutation_suite()
    return {
        "base": reconstruct(campaign_id),
        "detected": mutations["detected"],
        "all_detected": mutations["all_detected"],
        "surviving": mutations["surviving"],
        "n_cases": mutations["n_cases"],
    }


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--campaign-id", required=True)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()
    report = json.loads(Path(args.report).read_text(encoding="utf-8"))
    instances = _load_shards(args.campaign_id)
    reconstructed = reconstruct_instances(instances)
    findings = compare_to_report(reconstructed, report)
    mutations = run_mutation_suite()
    payload = {
        "reconstructed": reconstructed,
        "findings": findings,
        "match": not findings,
        "corruption": mutations,
    }
    out = REPORTS / "track8c3b_independent_audit.json"
    out.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")
    print(json.dumps({
        "match": payload["match"],
        "findings": findings,
        "population": reconstructed["population_size"],
        "mutations_all_detected": mutations["all_detected"],
        "surviving": mutations["surviving"],
    }, indent=2))
    if findings or not mutations["all_detected"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
