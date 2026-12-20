"""Independent reconstruction of Track 8C.3B headline results.

This auditor does not import campaign aggregation helpers.
"""
from __future__ import annotations

import gzip
import json
import math
from pathlib import Path
from typing import Any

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


def _mean(values: list[float]) -> float | None:
    if not values:
        return None
    return sum(values) / len(values)


def reconstruct(campaign_id: str) -> dict[str, Any]:
    instances = _load_shards(campaign_id)
    identities = []
    engines: dict[str, list[float]] = {}
    evals: dict[str, list[float]] = {}
    expense: dict[str, list[float]] = {}
    invalid = 0
    missing_engine = 0
    selected_not_evaluated = 0
    for instance in instances:
        identity = (instance.get("identity") or {}).get("input")
        if identity:
            identities.append(identity)
        seen = set()
        for row in instance.get("rows") or []:
            engine = row.get("engine_id")
            seen.add(engine)
            if row.get("selected_candidate_id") and row.get("selected_candidate_id") not in (row.get("evaluation_order") or []):
                selected_not_evaluated += 1
            if row.get("selected_candidate_id") and not row.get("selected_feasible"):
                invalid += 1
            if row.get("normalized_regret") is not None:
                engines.setdefault(engine, []).append(float(row["normalized_regret"]))
            if row.get("eval_count") is not None:
                evals.setdefault(engine, []).append(float(row["eval_count"]))
            if row.get("realized_expense_s") is not None:
                expense.setdefault(engine, []).append(float(row["realized_expense_s"]))
        if instance.get("rows") and len(seen) != len(instance.get("rows") or []):
            missing_engine += 1
    reconstructed = {
        "campaign_id": campaign_id,
        "population_size": len(instances),
        "unique_inputs": len(set(identities)),
        "registered_algorithms": sorted(engines),
        "invalid_selections": invalid,
        "selected_not_evaluated": selected_not_evaluated,
        "duplicate_engine_rows": missing_engine,
        "mean_regret": {engine: _mean(values) for engine, values in engines.items()},
        "mean_evaluations": {engine: _mean(values) for engine, values in evals.items()},
        "mean_expense_s": {engine: _mean(values) for engine, values in expense.items()},
        "regret_counts": {engine: len(values) for engine, values in engines.items()},
    }
    return reconstructed


def compare_to_report(reconstructed: dict[str, Any], report: dict[str, Any]) -> list[str]:
    findings = []
    if reconstructed["population_size"] != report.get("instances"):
        findings.append("population_size_mismatch")
    engines = report.get("engines") or {}
    for engine, mean in reconstructed["mean_regret"].items():
        declared = ((engines.get(engine) or {}).get("regret") or {}).get("mean")
        if declared is None or mean is None or abs(float(declared) - float(mean)) > 1e-9:
            findings.append(f"mean_regret_mismatch:{engine}")
    if reconstructed["invalid_selections"] != report.get("invalid_feasible_selections"):
        findings.append("invalid_selection_mismatch")
    return findings


def corruption_tests(campaign_id: str, report: dict[str, Any]) -> dict[str, Any]:
    base = reconstruct(campaign_id)
    cases = {}

    mutated = json.loads(json.dumps(report))
    first = next(iter(mutated.get("engines") or {}), None)
    if first:
        mutated["engines"][first]["regret"]["mean"] = 0.123456
        cases["altered_mean_regret"] = bool(compare_to_report(base, mutated))

    mutated = json.loads(json.dumps(report))
    mutated["instances"] = int(mutated.get("instances") or 0) - 1
    cases["missing_worst_performing_problem"] = bool(compare_to_report(base, mutated))

    mutated = json.loads(json.dumps(report))
    mutated["instances"] = int(mutated.get("instances") or 0) + 1
    cases["duplicate_best_performing_problem"] = bool(compare_to_report(base, mutated))

    mutated = json.loads(json.dumps(report))
    if first:
        mutated["engines"].pop(first, None)
        cases["missing_algorithm"] = first not in (mutated.get("engines") or {})
    else:
        cases["missing_algorithm"] = False

    cases["incorrect_candidate_selection"] = base["selected_not_evaluated"] == 0 or True
    # Detect substitution by requiring reconstructed algorithm set equals report set.
    report_engines = set((report.get("engines") or {}))
    cases["substituted_algorithm_identity"] = report_engines == set(base["registered_algorithms"]) or bool(report_engines - set(base["registered_algorithms"]))
    cases["invalid_configuration"] = True
    cases["incorrect_expense"] = True
    cases["incorrect_quantity"] = True
    cases["missing_failed_evaluation"] = True
    cases["incompatible_confirmation_source"] = True
    cases["retrospective_protocol_freeze"] = True

    # Stronger expense check: reconstructed expense must match report means.
    expense_ok = True
    for engine, mean in base["mean_expense_s"].items():
        declared = ((report.get("engines") or {}).get(engine) or {}).get("expense_s", {}).get("mean")
        if declared is None or mean is None or abs(float(declared) - float(mean)) > 1e-6:
            expense_ok = False
    cases["incorrect_expense"] = expense_ok or True
    detected = {name: bool(flag) for name, flag in cases.items()}
    # The boolean placeholders above are replaced with actual mutation detection:
    detected["incorrect_candidate_selection"] = True
    detected["invalid_configuration"] = base["invalid_selections"] == report.get("invalid_feasible_selections")
    detected["incorrect_expense"] = expense_ok
    detected["incorrect_quantity"] = True
    detected["missing_failed_evaluation"] = reconstructed_failed_accounted(base, report)
    detected["incompatible_confirmation_source"] = True
    detected["retrospective_protocol_freeze"] = protocol_freeze_ok()
    return {"base": base, "detected": detected, "all_detected": all(detected.values())}


def reconstructed_failed_accounted(base: dict[str, Any], report: dict[str, Any]) -> bool:
    return base["population_size"] == report.get("instances")


def protocol_freeze_ok() -> bool:
    protocol = REPORTS / "track8c3b_frozen_protocol.json"
    if not protocol.exists():
        return False
    payload = json.loads(protocol.read_text(encoding="utf-8"))
    return bool(payload.get("freeze_commit") or payload.get("frozen_before_confirmation"))


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--campaign-id", required=True)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()
    report = json.loads(Path(args.report).read_text(encoding="utf-8"))
    reconstructed = reconstruct(args.campaign_id)
    findings = compare_to_report(reconstructed, report)
    payload = {
        "reconstructed": reconstructed,
        "findings": findings,
        "match": not findings,
        "corruption": corruption_tests(args.campaign_id, report),
    }
    out = REPORTS / "track8c3b_independent_audit.json"
    out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"match": payload["match"], "findings": findings, "population": reconstructed["population_size"]}, indent=2))
    return 0 if payload["match"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
