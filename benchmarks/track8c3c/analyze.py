"""Statistical analysis for Track 8C.3C confirmation campaigns."""
from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Any

from benchmarks.track8c3c.campaign import WORK, write_json
from benchmarks.track8c3c.independent_audit import load_shards, reconstruct_instances
from benchmarks.track8c3c.stats import analyze_family

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "reports"


def load_campaign(campaign_id: str) -> list[dict[str, Any]]:
    folder = WORK / campaign_id
    rows = load_shards(folder)
    if rows:
        return rows
    archive = folder / "instances.jsonl.gz"
    out = []
    if archive.exists():
        with gzip.open(archive, "rt", encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    out.append(json.loads(line))
    return out


def family_breakdown(instances: list[dict[str, Any]], engine: str) -> dict[str, Any]:
    buckets: dict[str, list[float]] = {}
    for instance in instances:
        for row in instance.get("rows") or []:
            if row["engine_id"] != engine or row.get("normalized_regret") is None:
                continue
            buckets.setdefault(instance["family"], []).append(float(row["normalized_regret"]))
    return {
        family: {"n": len(values), "mean_regret": sum(values) / len(values)}
        for family, values in buckets.items()
    }


def analyze_confirmation(campaign_id: str, protocol: dict[str, Any]) -> dict[str, Any]:
    instances = load_campaign(campaign_id)
    comparisons = [tuple(pair) for pair in protocol.get("primary_comparisons") or []]
    stats = analyze_family(instances, comparisons, draws=2000, seed=17)
    challenger = protocol.get("primary_portfolio") or "MOSAIC_EXPERIMENTAL"
    families = family_breakdown(instances, challenger)
    worst = sorted(families.items(), key=lambda item: item[1]["mean_regret"], reverse=True)[:5]
    reconstructed = reconstruct_instances(instances)
    report = {
        "campaign_id": campaign_id,
        "instances": len(instances),
        "protocol_fingerprint": protocol.get("protocol_fingerprint"),
        "primary_comparator": protocol.get("primary_comparator"),
        "statistical_analysis": stats,
        "worst_families_for_challenger": worst,
        "family_breakdown_challenger": families,
        "independent_reconstruction": {
            "population_size": reconstructed["population_size"],
            "mean_regret": reconstructed["mean_regret"],
            "invalid_selections": reconstructed["invalid_selections"],
            "selected_not_evaluated": reconstructed["selected_not_evaluated"],
        },
    }
    write_json(REPORTS / "track8c3c_statistical_analysis.json", report)
    write_json(REPORTS / "track8c3c" / "confirmation_enriched" / "statistical_analysis.json", report)
    return report
