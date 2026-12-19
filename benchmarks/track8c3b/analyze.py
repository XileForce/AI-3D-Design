"""Statistical analysis and confirmation freeze helpers for Track 8C.3B."""
from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Any

from benchmarks.track8c3b.campaign import WORK, aggregate_campaign, write_json
from benchmarks.track8c3b.metrics import bootstrap_mean_diff, holm_adjust
from benchmarks.track8c3b.populations import diversity_report, iter_instances

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "reports"


def load_campaign(campaign_id: str) -> list[dict[str, Any]]:
    folder = WORK / campaign_id
    rows = []
    for path in sorted(folder.glob("*.json.gz")):
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            rows.append(json.load(handle))
    return rows


def paired_vectors(instances: list[dict[str, Any]], engine_a: str, engine_b: str, field: str = "normalized_regret"):
    a, b = [], []
    for instance in instances:
        by_engine = {row["engine_id"]: row for row in instance.get("rows") or []}
        if engine_a not in by_engine or engine_b not in by_engine:
            continue
        va = by_engine[engine_a].get(field)
        vb = by_engine[engine_b].get(field)
        if va is None or vb is None:
            continue
        a.append(float(va))
        b.append(float(vb))
    return a, b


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


def analyze_confirmation(campaign_id: str, challenger: str, comparator: str) -> dict[str, Any]:
    instances = load_campaign(campaign_id)
    summary = aggregate_campaign(instances)
    a, b = paired_vectors(instances, challenger, comparator)
    boot = bootstrap_mean_diff(a, b, draws=2000, seed=17)
    # Two-sided bootstrap p-value approximation from sign of differences.
    worse = sum(1 for x, y in zip(a, b) if x > y)
    p = min(1.0, 2.0 * min(worse, len(a) - worse) / max(1, len(a)))
    holm = holm_adjust([p])
    families = family_breakdown(instances, challenger)
    worst = sorted(families.items(), key=lambda item: item[1]["mean_regret"], reverse=True)[:5]
    report = {
        "campaign_id": campaign_id,
        "instances": len(instances),
        "summary": summary,
        "primary_comparison": {
            "challenger": challenger,
            "comparator": comparator,
            "bootstrap": boot,
            "approx_p": p,
            "holm_adjusted_p": holm[0] if holm else None,
        },
        "worst_families_for_challenger": worst,
        "family_breakdown_challenger": families,
    }
    write_json(REPORTS / "track8c3b_statistical_analysis.json", report)
    write_json(REPORTS / "track8c3b_confirmation.json", summary | {"campaign_id": campaign_id})
    return report


def population_manifest() -> dict[str, Any]:
    payload = {}
    for split in ("development", "validation", "confirmation", "stress"):
        problems = list(iter_instances(split, kind="enriched"))
        payload[split] = diversity_report(problems)
        payload[split]["kind"] = "enriched"
    historical = list(iter_instances("confirmation", kind="historical_compatible"))
    payload["confirmation_historical_compatible"] = diversity_report(historical)
    write_json(REPORTS / "track8c3b_population_manifest.json", payload)
    return payload
