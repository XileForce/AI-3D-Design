"""Preregistered Track 8C.3C experimental matrix."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from benchmarks.track8c3c.analyze import analyze_confirmation
from benchmarks.track8c3c.campaign import PRIMARY_ENGINES, REPORTS, ROOT, run_campaign, write_json
from benchmarks.track8c3c.freeze_protocol import freeze
from benchmarks.track8c3c.independent_audit import audit_payload, load_shards
from benchmarks.track8c3c.populations import diversity_report, iter_instances

FIXED_COMPARE_ENGINES = (
    "TRACK6C_BASELINE",
    "HYBRID_CURRENT",
    "PAIRWISE",
    "HIERARCHICAL_PAIRWISE",
    "GEOMETRY_WEIGHTED_MAXIMIN",
    "COST_AWARE_HIERARCHICAL_PAIRWISE",
    "AMS_EXPERIMENTAL",
    "AMS_ADAPTIVE",
    "MOSAIC_EXPERIMENTAL",
    "MOSAIC_ADAPTIVE",
)


def _publish(campaign_id: str, report: dict, alias: Path) -> None:
    write_json(alias, report)
    src = ROOT / "benchmarks" / "track8c3c" / "work" / campaign_id / "instances.jsonl.gz"
    dest_dir = REPORTS / campaign_id
    dest_dir.mkdir(parents=True, exist_ok=True)
    if src.exists():
        shutil.copy2(src, dest_dir / "instances.jsonl.gz")


def diversity() -> dict:
    payload = {}
    for split in ("development", "validation", "confirmation", "stress"):
        problems = list(iter_instances(split, kind="interaction" if split != "stress" else "stress"))
        payload[split] = diversity_report(problems)
    historical = list(iter_instances("confirmation", kind="historical_compatible"))
    payload["confirmation_historical_compatible"] = diversity_report(historical)
    write_json(ROOT / "reports" / "track8c3c_population_manifest.json", payload)
    return payload


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", required=True, choices=[
        "diversity", "development", "validation", "freeze", "confirmation",
        "historical", "stress", "fixed_budgets", "matched", "quantity", "expense", "analyze",
    ])
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--limit-per-family", type=int, default=None)
    args = parser.parse_args()
    protocol_fp = "unfrozen"
    protocol_path = ROOT / "reports" / "track8c3c_frozen_protocol.json"
    if protocol_path.exists():
        protocol_fp = json.loads(protocol_path.read_text(encoding="utf-8")).get("protocol_fingerprint") or "unfrozen"

    if args.phase == "diversity":
        print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk != "identity_definition"} for k, v in diversity().items()}, indent=2))
        return 0
    if args.phase == "development":
        report = run_campaign(campaign_id="development-interaction-b8", split="development", kind="interaction",
                              budget=8, workers=args.workers, limit_per_family=args.limit_per_family,
                              protocol_fingerprint=protocol_fp)
        _publish("development-interaction-b8", report, ROOT / "reports" / "track8c3c_development.json")
        return 0
    if args.phase == "validation":
        report = run_campaign(campaign_id="validation-interaction-b8", split="validation", kind="interaction",
                              budget=8, workers=args.workers, limit_per_family=args.limit_per_family,
                              protocol_fingerprint=protocol_fp)
        _publish("validation-interaction-b8", report, ROOT / "reports" / "track8c3c_validation.json")
        return 0
    if args.phase == "freeze":
        payload = freeze(ROOT / "reports" / "track8c3c_validation.json")
        print(json.dumps({"best_fixed": payload["best_fixed_strategy"], "fp": payload["protocol_fingerprint"]}, indent=2))
        return 0
    if args.phase == "confirmation":
        report = run_campaign(campaign_id="confirmation-interaction-b8", split="confirmation", kind="interaction",
                              budget=8, workers=args.workers, limit_per_family=args.limit_per_family,
                              protocol_fingerprint=protocol_fp)
        _publish("confirmation-interaction-b8", report, ROOT / "reports" / "track8c3c_confirmation_enriched.json")
        return 0
    if args.phase == "historical":
        report = run_campaign(campaign_id="confirmation-historical-b8", split="confirmation", kind="historical_compatible",
                              budget=8, workers=args.workers, limit_per_family=args.limit_per_family,
                              protocol_fingerprint=protocol_fp)
        _publish("confirmation-historical-b8", report, ROOT / "reports" / "track8c3c_confirmation_historical.json")
        return 0
    if args.phase == "stress":
        report = run_campaign(campaign_id="stress-b8", split="stress", kind="stress",
                              budget=8, workers=args.workers, limit_per_family=args.limit_per_family,
                              protocol_fingerprint=protocol_fp)
        _publish("stress-b8", report, ROOT / "reports" / "track8c3c_stress.json")
        return 0
    if args.phase == "fixed_budgets":
        out = {}
        for budget in (1, 2, 3, 4, 5, 6, 8, 10, 12, 18, 32):
            campaign_id = f"confirmation-fixed-b{budget}"
            report = run_campaign(campaign_id=campaign_id, split="confirmation", kind="interaction",
                                  budget=budget, engines=FIXED_COMPARE_ENGINES, workers=args.workers,
                                  limit_per_family=args.limit_per_family or 20,
                                  protocol_fingerprint=protocol_fp)
            _publish(campaign_id, report, REPORTS / "fixed_budgets" / f"b{budget}.json")
            out[str(budget)] = {engine: {
                "mean_regret": ((report.get("engines") or {}).get(engine) or {}).get("regret", {}).get("mean"),
                "p95_regret": ((report.get("engines") or {}).get(engine) or {}).get("regret", {}).get("p95"),
                "gross": ((report.get("engines") or {}).get(engine) or {}).get("gross_benefit_s", {}).get("mean"),
                "net": ((report.get("engines") or {}).get(engine) or {}).get("net_benefit_s", {}).get("mean"),
                "evals": ((report.get("engines") or {}).get(engine) or {}).get("evaluations", {}).get("mean"),
            } for engine in FIXED_COMPARE_ENGINES}
        write_json(ROOT / "reports" / "track8c3c_fixed_budgets.json", out)
        return 0
    if args.phase == "matched":
        matched = run_campaign(campaign_id="confirmation-matched-hybrid", split="confirmation", kind="interaction",
                               budget=8, matched_hybrid=True, workers=args.workers,
                               limit_per_family=args.limit_per_family or 20, protocol_fingerprint=protocol_fp)
        _publish("confirmation-matched-hybrid", matched, ROOT / "reports" / "track8c3c_matched_trials.json")
        return 0
    if args.phase == "expense":
        out = {}
        for expense in (5.0, 15.0, 30.0, 60.0, 120.0, 300.0):
            campaign_id = f"confirmation-expense-{int(expense)}"
            report = run_campaign(campaign_id=campaign_id, split="confirmation", kind="interaction",
                                  budget=32, expense=expense, engines=FIXED_COMPARE_ENGINES, workers=args.workers,
                                  limit_per_family=args.limit_per_family or 10, protocol_fingerprint=protocol_fp)
            out[str(expense)] = report
        write_json(ROOT / "reports" / "track8c3c_matched_expense.json", out)
        return 0
    if args.phase == "quantity":
        out = {}
        for quantity in (1, 5, 10, 25, 100):
            campaign_id = f"confirmation-quantity-{quantity}"
            report = run_campaign(campaign_id=campaign_id, split="confirmation", kind="interaction",
                                  budget=8, quantity=quantity, engines=("AMS_EXPERIMENTAL", "AMS_ADAPTIVE", "MOSAIC_EXPERIMENTAL", "MOSAIC_ADAPTIVE", "HYBRID_CURRENT", "PAIRWISE"),
                                  workers=args.workers, limit_per_family=args.limit_per_family or 20,
                                  protocol_fingerprint=protocol_fp)
            out[str(quantity)] = {engine: {
                "evals": ((report.get("engines") or {}).get(engine) or {}).get("evaluations", {}).get("mean"),
                "regret": ((report.get("engines") or {}).get(engine) or {}).get("regret", {}).get("mean"),
                "net": ((report.get("engines") or {}).get(engine) or {}).get("net_benefit_s", {}).get("mean"),
            } for engine in ("AMS_EXPERIMENTAL", "AMS_ADAPTIVE", "MOSAIC_EXPERIMENTAL", "MOSAIC_ADAPTIVE", "HYBRID_CURRENT", "PAIRWISE")}
        write_json(ROOT / "reports" / "track8c3c_quantity.json", out)
        write_json(ROOT / "reports" / "track8c3c_stopping.json", out)
        return 0
    if args.phase == "analyze":
        protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
        analyze_confirmation("confirmation-interaction-b8", protocol)
        instances = load_shards(ROOT / "benchmarks" / "track8c3c" / "work" / "confirmation-interaction-b8")
        report = json.loads((ROOT / "reports" / "track8c3c_confirmation_enriched.json").read_text(encoding="utf-8"))
        audited = audit_payload(instances, report)
        write_json(ROOT / "reports" / "track8c3c_independent_audit.json", audited)
        return 0 if audited["match"] else 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
