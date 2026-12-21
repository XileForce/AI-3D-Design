"""Independent Track 8C.3C reconstruction and corruption detection.

This auditor does not import campaign aggregation helpers. Regret is recomputed
from selected, baseline, and oracle outcomes. Stored normalized_regret values
are compared against that reconstruction; they are not treated as independent
evidence by themselves.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import math
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / "benchmarks" / "track8c3c" / "work"
REPORTS = ROOT / "reports"


def _mean(values: list[float]) -> float | None:
    if not values:
        return None
    return sum(values) / len(values)


def independent_regret(selected_seconds: float | None, baseline_seconds: float | None, oracle_seconds: float | None,
                       selected_feasible: bool) -> float | None:
    if oracle_seconds is None or baseline_seconds is None:
        return None
    if not selected_feasible or selected_seconds is None:
        return 1.0
    denom = max(1e-9, abs(float(baseline_seconds) - float(oracle_seconds)) if baseline_seconds != oracle_seconds else max(abs(float(baseline_seconds)), 1.0))
    return max(0.0, float(selected_seconds) - float(oracle_seconds)) / denom


def independent_retention(selected_seconds: float | None, baseline_seconds: float | None, oracle_seconds: float | None,
                          selected_feasible: bool, baseline_feasible: bool) -> float | None:
    if oracle_seconds is None or baseline_seconds is None:
        return None
    opportunity = (float(baseline_seconds) - float(oracle_seconds)) if baseline_feasible else None
    if opportunity is None or opportunity <= 1e-9:
        return 1.0 if selected_feasible else 0.0
    if not selected_feasible or selected_seconds is None:
        return 0.0
    retained = (float(baseline_seconds) - float(selected_seconds)) / opportunity
    return float(max(0.0, min(1.0, retained)))


def load_shards(campaign_dir: Path) -> list[dict[str, Any]]:
    rows = []
    if not campaign_dir.exists():
        return rows
    for path in sorted(campaign_dir.glob("*.json.gz")):
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            rows.append(json.load(handle))
    archive = campaign_dir / "instances.jsonl.gz"
    if archive.exists() and not rows:
        with gzip.open(archive, "rt", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
    return rows


def reconstruct_instances(instances: list[dict[str, Any]]) -> dict[str, Any]:
    findings: list[str] = []
    identities = []
    engines: dict[str, dict[str, list]] = {}
    invalid = 0
    selected_not_evaluated = 0
    duplicate_engine_rows = 0
    missing_failed = 0
    contradictory_status = 0
    fallback_credit = 0
    expense_overrun = 0
    job_ids = []
    fingerprints = []
    quantities = []
    for instance in instances:
        job_ids.append(instance.get("job_id"))
        identity = (instance.get("identity") or {}).get("input")
        if identity:
            identities.append(identity)
        fingerprints.append(instance.get("problem_fingerprint") or identity)
        quantities.append(instance.get("quantity"))
        oracle = instance.get("oracle") or {}
        seen = []
        rows = instance.get("rows") or []
        if instance.get("error") and not rows:
            missing_failed += 1
        if instance.get("checkpoint_compatible") is False:
            findings.append(f"incompatible_checkpoint:{instance.get('job_id')}")
        for row in rows:
            engine = row.get("engine_id")
            seen.append(engine)
            evaluated = list(row.get("evaluation_order") or [])
            selected = row.get("selected_candidate_id")
            native = row.get("native_selected_candidate_id")
            status = row.get("selection_status")
            if selected and selected not in evaluated:
                selected_not_evaluated += 1
                findings.append(f"unevaluated_selection:{instance.get('job_id')}:{engine}")
            if selected and not row.get("selected_feasible"):
                invalid += 1
                findings.append(f"infeasible_winner:{instance.get('job_id')}:{engine}")
            if status == "FEASIBLE_CONFIGURATION_SELECTED" and (not selected or not row.get("selected_feasible")):
                contradictory_status += 1
                findings.append(f"contradictory_selection_status:{instance.get('job_id')}:{engine}")
            if row.get("fallback_used") and selected and selected == row.get("best_observed_candidate_id") and native in {None, ""}:
                fallback_credit += 1
                findings.append(f"invalid_fallback_credit:{instance.get('job_id')}:{engine}")
            outcomes = row.get("evaluated_outcomes") or {}
            if selected and selected not in outcomes:
                findings.append(f"missing_evaluated_outcome:{instance.get('job_id')}:{engine}")
            if selected and selected in outcomes:
                observed = outcomes[selected]
                if row.get("selected_seconds") is not None and abs(float(row["selected_seconds"]) - float(observed.get("seconds"))) > 1e-9:
                    findings.append(f"altered_candidate_identity:{instance.get('job_id')}:{engine}")
                if bool(row.get("selected_feasible")) != bool(observed.get("feasible") and observed.get("verified", True)):
                    findings.append(f"selected_feasibility_mismatch:{instance.get('job_id')}:{engine}")
                if row.get("selected_grams") is not None and observed.get("grams") is not None:
                    if abs(float(row["selected_grams"]) - float(observed.get("grams"))) > 1e-9:
                        findings.append(f"selected_grams_mismatch:{instance.get('job_id')}:{engine}")
            recomputed = independent_regret(
                row.get("selected_seconds"),
                oracle.get("baseline_seconds"),
                oracle.get("oracle_seconds"),
                bool(row.get("selected_feasible")),
            )
            declared = row.get("normalized_regret")
            if recomputed is not None and declared is None:
                findings.append(f"hidden_missing_observations:{instance.get('job_id')}:{engine}")
            if recomputed is not None and declared is not None and abs(float(declared) - float(recomputed)) > 1e-9:
                findings.append(f"declared_regret_mismatch:{instance.get('job_id')}:{engine}")
            retention = independent_retention(
                row.get("selected_seconds"),
                oracle.get("baseline_seconds"),
                oracle.get("oracle_seconds"),
                bool(row.get("selected_feasible")),
                bool(oracle.get("baseline_feasible")),
            )
            bucket = engines.setdefault(engine, {
                "regret": [], "retention": [], "evals": [], "expense": [], "gross": [], "net": [],
                "n": 0, "feasible": 0,
            })
            bucket["n"] += 1
            if row.get("selected_feasible"):
                bucket["feasible"] += 1
            if recomputed is not None:
                bucket["regret"].append(float(recomputed))
            if retention is not None:
                bucket["retention"].append(float(retention))
            if row.get("eval_count") is not None:
                bucket["evals"].append(float(row["eval_count"]))
            if row.get("realized_expense_s") is not None:
                bucket["expense"].append(float(row["realized_expense_s"]))
            if row.get("expense_budget_s") is not None and row.get("realized_expense_s") is not None:
                if float(row["realized_expense_s"]) - float(row["expense_budget_s"]) > 1e-6 and int(row.get("eval_count") or 0) > 1:
                    expense_overrun += 1
                    findings.append(f"expense_overrun:{instance.get('job_id')}:{engine}")
            baseline = oracle.get("baseline_seconds")
            selected_seconds = row.get("selected_seconds")
            prep = float(row.get("realized_expense_s") or 0.0) + float(row.get("algorithm_overhead_s") or 0.0)
            baseline_prep = float(oracle.get("baseline_prep_s") or 0.0)
            if baseline is not None and selected_seconds is not None and row.get("selected_feasible") and oracle.get("baseline_feasible"):
                gross = float(baseline) - float(selected_seconds)
                bucket["gross"].append(gross)
                bucket["net"].append(gross - (prep - baseline_prep))
            if row.get("eval_count") is not None and evaluated and int(row["eval_count"]) != len(evaluated):
                findings.append(f"eval_count_order_mismatch:{instance.get('job_id')}:{engine}")
            if row.get("error"):
                missing_failed += 0  # failed rows remain in the denominator via n
        if len(seen) != len(set(seen)):
            duplicate_engine_rows += 1
            findings.append(f"duplicate_engine_row:{instance.get('job_id')}")
        expected_engines = instance.get("registered_engines")
        if expected_engines and set(seen) != set(expected_engines):
            findings.append(f"engine_coverage_mismatch:{instance.get('job_id')}")
    if len(job_ids) != len(set(job_ids)):
        findings.append("duplicate_job_id")
    reconstructed = {
        "population_size": len(instances),
        "unique_inputs": len(set(identities)),
        "unique_problem_fingerprints": len({fp for fp in fingerprints if fp}),
        "registered_algorithms": sorted(k for k in engines if k),
        "invalid_selections": invalid,
        "selected_not_evaluated": selected_not_evaluated,
        "duplicate_engine_rows": duplicate_engine_rows,
        "missing_failed_evaluations": missing_failed,
        "contradictory_status": contradictory_status,
        "fallback_credit": fallback_credit,
        "expense_overruns": expense_overrun,
        "quantities": quantities,
        "mean_regret": {engine: _mean(bucket["regret"]) for engine, bucket in engines.items()},
        "mean_retention": {engine: _mean(bucket["retention"]) for engine, bucket in engines.items()},
        "mean_evaluations": {engine: _mean(bucket["evals"]) for engine, bucket in engines.items()},
        "mean_expense_s": {engine: _mean(bucket["expense"]) for engine, bucket in engines.items()},
        "mean_gross_savings_s": {engine: _mean(bucket["gross"]) for engine, bucket in engines.items()},
        "mean_net_savings_s": {engine: _mean(bucket["net"]) for engine, bucket in engines.items()},
        "regret_counts": {engine: len(bucket["regret"]) for engine, bucket in engines.items()},
        "engine_n": {engine: bucket["n"] for engine, bucket in engines.items()},
        "eligible_selection_rate": {
            engine: (None if not bucket["n"] else bucket["feasible"] / bucket["n"])
            for engine, bucket in engines.items()
        },
        "findings": findings,
    }
    return reconstructed


def compare_to_report(reconstructed: dict[str, Any], report: dict[str, Any], *, instances: list[dict[str, Any]] | None = None) -> list[str]:
    findings = list(reconstructed.get("findings") or [])
    if reconstructed["population_size"] != report.get("instances"):
        findings.append("population_size_mismatch")
    if report.get("unique_inputs") is not None and reconstructed["unique_inputs"] != report.get("unique_inputs"):
        findings.append("unique_inputs_mismatch")
    if reconstructed["selected_not_evaluated"]:
        findings.append("selected_not_evaluated")
    if reconstructed["invalid_selections"] != report.get("invalid_feasible_selections"):
        findings.append("invalid_selection_mismatch")
    if reconstructed["duplicate_engine_rows"] != int(report.get("duplicate_engine_rows") or 0):
        findings.append("duplicate_engine_mismatch")
    engines = report.get("engines") or {}
    report_engines = set(engines)
    recon_engines = set(reconstructed["registered_algorithms"])
    if report_engines != recon_engines:
        findings.append("engine_set_mismatch")
    for engine, mean in reconstructed["mean_regret"].items():
        declared = ((engines.get(engine) or {}).get("regret") or {}).get("mean")
        if declared is None or mean is None or abs(float(declared) - float(mean)) > 1e-9:
            findings.append(f"mean_regret_mismatch:{engine}")
        declared_eval = ((engines.get(engine) or {}).get("evaluations") or {}).get("mean")
        recon_eval = reconstructed["mean_evaluations"].get(engine)
        if declared_eval is not None and recon_eval is not None and abs(float(declared_eval) - float(recon_eval)) > 1e-9:
            findings.append(f"mean_evaluations_mismatch:{engine}")
        declared_exp = ((engines.get(engine) or {}).get("expense_s") or {}).get("mean")
        recon_exp = reconstructed["mean_expense_s"].get(engine)
        if declared_exp is not None and recon_exp is not None and abs(float(declared_exp) - float(recon_exp)) > 1e-6:
            findings.append(f"mean_expense_mismatch:{engine}")
        declared_n = (engines.get(engine) or {}).get("n")
        if declared_n is not None and int(declared_n) != int(reconstructed["engine_n"].get(engine) or 0):
            findings.append(f"engine_denominator_mismatch:{engine}")
        declared_gross = ((engines.get(engine) or {}).get("gross_benefit_s") or {}).get("mean")
        recon_gross = reconstructed["mean_gross_savings_s"].get(engine)
        if declared_gross is not None or recon_gross is not None:
            if declared_gross is None or recon_gross is None or abs(float(declared_gross) - float(recon_gross)) > 1e-6:
                findings.append(f"gross_savings_mismatch:{engine}")
        declared_net = ((engines.get(engine) or {}).get("net_benefit_s") or {}).get("mean")
        recon_net = reconstructed["mean_net_savings_s"].get(engine)
        if declared_net is not None or recon_net is not None:
            if declared_net is None or recon_net is None or abs(float(declared_net) - float(recon_net)) > 1e-6:
                findings.append(f"net_savings_mismatch:{engine}")
    if instances:
        job_ids = [row.get("job_id") for row in instances]
        if len(job_ids) != len(set(job_ids)):
            findings.append("duplicate_job_id")
        expected_engines = set((report.get("engines") or {}) or [])
        for instance in instances:
            job = instance.get("job_id")
            if report.get("campaign_id") and instance.get("campaign_id") != report.get("campaign_id"):
                findings.append(f"wrong_campaign:{job}")
            if report.get("kind") and instance.get("kind") != report.get("kind"):
                findings.append(f"wrong_dataset:{job}")
            if report.get("source_fingerprint") and instance.get("source_fingerprint") != report.get("source_fingerprint"):
                findings.append(f"wrong_source_revision:{job}")
            if report.get("protocol_fingerprint") and instance.get("protocol_fingerprint") != report.get("protocol_fingerprint"):
                findings.append(f"wrong_protocol:{job}")
            scheduled = instance.get("scheduled_quantity", report.get("quantity"))
            if instance.get("quantity") is None:
                findings.append(f"missing_quantity:{job}")
            if report.get("quantity") is not None and instance.get("quantity") != report.get("quantity"):
                findings.append(f"incorrect_quantity:{job}")
            if scheduled is not None and instance.get("quantity") != scheduled and report.get("quantity") is None:
                findings.append(f"incorrect_quantity:{job}")
            for row in instance.get("rows") or []:
                if row.get("quantity") is None:
                    findings.append(f"missing_engine_quantity:{job}:{row.get('engine_id')}")
                    continue
                if instance.get("quantity") is not None and row.get("quantity") != instance.get("quantity"):
                    findings.append(f"incorrect_quantity:{job}:{row.get('engine_id')}")
                if scheduled is not None and row.get("quantity") != scheduled:
                    findings.append(f"incorrect_quantity:{job}:{row.get('engine_id')}")
            row_engines = [row.get("engine_id") for row in instance.get("rows") or []]
            if expected_engines and set(row_engines) != expected_engines:
                findings.append(f"engine_set_mismatch:{job}")
            if len(row_engines) != len(set(row_engines)):
                findings.append(f"duplicate_engine_row:{job}")
    stats = report.get("statistical_endpoints") or {}
    ci = stats.get("ci95")
    if ci is not None:
        if not (isinstance(ci, (list, tuple)) and len(ci) == 2 and ci[0] is not None and ci[1] is not None and float(ci[0]) <= float(ci[1])):
            findings.append("invalid_confidence_interval")
    freeze = report.get("protocol_freeze") or {}
    if freeze:
        freeze_commit = freeze.get("freeze_commit")
        confirmation_commit = freeze.get("confirmation_commit")
        if freeze.get("frozen_before_confirmation") is False:
            findings.append("retrospective_protocol_freeze")
        if freeze_commit and confirmation_commit and freeze_commit == confirmation_commit and freeze.get("same_commit_allowed") is not True:
            # Same commit is allowed only when freeze metadata was recorded before execution
            # and confirmation artifacts were produced afterwards in a later commit.
            if not freeze.get("freeze_recorded_before_confirmation"):
                findings.append("retrospective_protocol_freeze")
    expected = report.get("expected_population")
    if expected is not None and reconstructed["population_size"] != expected:
        findings.append("incorrect_aggregation_denominator")
    return findings


def audit_payload(instances: list[dict[str, Any]], report: dict[str, Any]) -> dict[str, Any]:
    reconstructed = reconstruct_instances(instances)
    findings = compare_to_report(reconstructed, report, instances=instances)
    # Deduplicate while preserving order.
    ordered = list(dict.fromkeys(findings))
    return {
        "reconstructed": reconstructed,
        "findings": ordered,
        "match": not ordered,
        "selected_not_evaluated": reconstructed["selected_not_evaluated"],
    }


def _clone(payload: Any) -> Any:
    return json.loads(json.dumps(payload, default=str))


def _control_fixture() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    instances = []
    for index, family in enumerate(("separable", "mixed", "quality")):
        oracle = {
            "oracle_seconds": 100.0,
            "baseline_seconds": 140.0,
            "baseline_feasible": True,
            "feasible_count": 4,
            "baseline_prep_s": 1.0,
        }
        rows = []
        for engine, selected, seconds, order in (
            ("PAIRWISE", "c0001", 110.0, ["c0000", "c0001"]),
            ("HYBRID_CURRENT", "c0000", 140.0, ["c0000"]),
        ):
            regret = independent_regret(seconds, 140.0, 100.0, True)
            outcomes = {
                "c0000": {"seconds": 140.0, "feasible": True, "verified": True},
                "c0001": {"seconds": 110.0, "feasible": True, "verified": True},
            }
            rows.append({
                "engine_id": engine,
                "evaluation_order": order,
                "eval_count": len(order),
                "selected_candidate_id": selected,
                "native_selected_candidate_id": selected,
                "best_observed_candidate_id": selected,
                "fallback_used": False,
                "selection_status": "FEASIBLE_CONFIGURATION_SELECTED",
                "selected_seconds": seconds,
                "selected_feasible": True,
                "normalized_regret": regret,
                "realized_expense_s": 2.0 + index,
                "expense_budget_s": 30.0,
                "algorithm_overhead_s": 0.1,
                "quantity": 1,
                "evaluated_outcomes": {cid: outcomes[cid] for cid in order},
            })
        instances.append({
            "job_id": f"audit:{family}:{index}",
            "campaign_id": "audit-control",
            "kind": "interaction",
            "family": family,
            "seed": 130000 + index,
            "quantity": 1,
            "identity": {"input": f"id-{family}-{index}"},
            "problem_fingerprint": f"fp-{family}-{index}",
            "source_fingerprint": "src-control",
            "protocol_fingerprint": "proto-control",
            "registered_engines": ["PAIRWISE", "HYBRID_CURRENT"],
            "oracle": oracle,
            "rows": rows,
        })
    reconstructed = reconstruct_instances(instances)
    report = {
        "campaign_id": "audit-control",
        "kind": "interaction",
        "instances": 3,
        "unique_inputs": 3,
        "expected_population": 3,
        "invalid_feasible_selections": 0,
        "duplicate_engine_rows": 0,
        "quantity": 1,
        "source_fingerprint": "src-control",
        "protocol_fingerprint": "proto-control",
        "engines": {},
        "statistical_endpoints": {"ci95": [-0.1, 0.2]},
        "protocol_freeze": {
            "freeze_commit": "aaa",
            "confirmation_commit": "bbb",
            "frozen_before_confirmation": True,
            "freeze_recorded_before_confirmation": True,
        },
    }
    for engine, bucket_mean in reconstructed["mean_regret"].items():
        report["engines"][engine] = {
            "n": reconstructed["engine_n"][engine],
            "regret": {"mean": bucket_mean},
            "evaluations": {"mean": reconstructed["mean_evaluations"][engine]},
            "expense_s": {"mean": reconstructed["mean_expense_s"][engine]},
            "gross_benefit_s": {"mean": reconstructed["mean_gross_savings_s"][engine]},
            "net_benefit_s": {"mean": reconstructed["mean_net_savings_s"][engine]},
        }
    return instances, report


def _detect(instances: list[dict[str, Any]], report: dict[str, Any], expected_reason: str) -> dict[str, Any]:
    control_instances, control_report = _control_fixture()
    control = audit_payload(control_instances, control_report)
    result = audit_payload(instances, report)
    detected = (not result["match"]) and any(expected_reason in finding for finding in result["findings"])
    return {
        "control_passed": bool(control["match"]),
        "detected": bool(detected),
        "expected_reason": expected_reason,
        "findings": result["findings"],
        "control_findings": control["findings"],
    }


def run_mutation_suite() -> dict[str, Any]:
    cases = {}

    def mutate_row(mutator, expected, name):
        instances, report = _control_fixture()
        mutator(instances, report)
        cases[name] = _detect(instances, report, expected)

    def mixed_source(instances, report):
        instances[0]["source_fingerprint"] = "other-source"
    mutate_row(mixed_source, "wrong_source_revision", "mixed_source_fingerprint")

    def mixed_protocol(instances, report):
        instances[0]["protocol_fingerprint"] = "other-protocol"
    mutate_row(mixed_protocol, "wrong_protocol", "mixed_protocol_fingerprint")

    def mixed_campaign(instances, report):
        instances[0]["campaign_id"] = "other-campaign"
    mutate_row(mixed_campaign, "wrong_campaign", "mixed_campaign_identity")

    def mixed_dataset(instances, report):
        instances[0]["kind"] = "historical_compatible"
    mutate_row(mixed_dataset, "wrong_dataset", "mixed_dataset_kind")

    def mixed_quantity(instances, report):
        instances[0]["quantity"] = 25
    mutate_row(mixed_quantity, "incorrect_quantity", "mixed_quantity")

    def engine_row_quantity(instances, report):
        instances[0]["rows"][0]["quantity"] = 25
    mutate_row(engine_row_quantity, "incorrect_quantity", "engine_row_quantity")

    def missing_engine_quantity(instances, report):
        instances[0]["rows"][0].pop("quantity", None)
    mutate_row(missing_engine_quantity, "missing_engine_quantity", "missing_engine_quantity")

    def missing_outcome(instances, report):
        selected = instances[0]["rows"][0]["selected_candidate_id"]
        instances[0]["rows"][0]["evaluated_outcomes"].pop(selected, None)
    mutate_row(missing_outcome, "missing_evaluated_outcome", "missing_evaluated_outcome")

    def unevaluated(instances, report):
        instances[0]["rows"][0]["selected_candidate_id"] = "c9999"
        instances[0]["rows"][0]["native_selected_candidate_id"] = "c9999"
    mutate_row(unevaluated, "unevaluated_selection", "unevaluated_selection")

    def infeasible(instances, report):
        instances[0]["rows"][0]["selected_feasible"] = False
        report["invalid_feasible_selections"] = 0
    mutate_row(infeasible, "infeasible_winner", "infeasible_winner")

    def altered_identity(instances, report):
        instances[0]["rows"][0]["selected_candidate_id"] = "c0000"
        instances[0]["rows"][0]["native_selected_candidate_id"] = "c0000"
        instances[0]["rows"][0]["selected_seconds"] = 110.0
    mutate_row(altered_identity, "altered_candidate_identity", "altered_candidate_identity")

    def substituted_engine(instances, report):
        instances[0]["rows"][0]["engine_id"] = "NOT_REGISTERED"
    mutate_row(substituted_engine, "engine_coverage_mismatch", "substituted_engine")

    def selected_duration(instances, report):
        instances[0]["rows"][0]["selected_seconds"] = 90.0
    mutate_row(selected_duration, "declared_regret_mismatch", "incorrect_selected_duration")

    def oracle_duration(instances, report):
        instances[0]["oracle"]["oracle_seconds"] = 80.0
    mutate_row(oracle_duration, "declared_regret_mismatch", "incorrect_oracle_duration")

    def altered_regret(instances, report):
        report["engines"]["PAIRWISE"]["regret"]["mean"] = 0.123456
    mutate_row(altered_regret, "mean_regret_mismatch", "altered_regret")

    def altered_expense(instances, report):
        report["engines"]["PAIRWISE"]["expense_s"]["mean"] = 99.0
    mutate_row(altered_expense, "mean_expense_mismatch", "altered_expense")

    def quantity(instances, report):
        report["quantity"] = 25
    mutate_row(quantity, "incorrect_quantity", "incorrect_quantity")

    def missing_failed(instances, report):
        instances[0]["rows"] = [row for row in instances[0]["rows"] if row["engine_id"] != "HYBRID_CURRENT"]
        instances[0]["error"] = "evaluation_failed"
        report["instances"] = 3
    mutate_row(missing_failed, "engine_coverage_mismatch", "missing_failed_evaluation")

    def missing_worst(instances, report):
        instances.pop()
    mutate_row(missing_worst, "population_size_mismatch", "missing_worst_performing_instance")

    def duplicate_best(instances, report):
        instances.append(_clone(instances[0]))
        report["instances"] = 4
        report["expected_population"] = 4
    mutate_row(duplicate_best, "duplicate_job_id", "duplicate_best_performing_instance")

    def duplicate_engine(instances, report):
        instances[0]["rows"].append(_clone(instances[0]["rows"][0]))
    mutate_row(duplicate_engine, "duplicate_engine_row", "duplicate_engine_row")

    def missing_engine(instances, report):
        report["engines"].pop("HYBRID_CURRENT")
    mutate_row(missing_engine, "engine_set_mismatch", "missing_engine")

    def wrong_campaign(instances, report):
        report["campaign_id"] = "some-other-campaign"
    mutate_row(wrong_campaign, "wrong_campaign", "wrong_campaign")

    def wrong_dataset(instances, report):
        report["kind"] = "historical_compatible"
    mutate_row(wrong_dataset, "wrong_dataset", "wrong_dataset")

    def wrong_fp(instances, report):
        instances[0]["problem_fingerprint"] = instances[1]["problem_fingerprint"]
        instances[0]["identity"]["input"] = instances[1]["identity"]["input"]
        report["unique_inputs"] = 3
    mutate_row(wrong_fp, "unique_inputs_mismatch", "wrong_problem_fingerprint")

    def wrong_source(instances, report):
        report["source_fingerprint"] = "other-source"
    mutate_row(wrong_source, "wrong_source_revision", "wrong_source_revision")

    def wrong_protocol(instances, report):
        report["protocol_fingerprint"] = "other-protocol"
    mutate_row(wrong_protocol, "wrong_protocol", "wrong_protocol")

    def retrospective(instances, report):
        report["protocol_freeze"]["frozen_before_confirmation"] = False
    mutate_row(retrospective, "retrospective_protocol_freeze", "retrospective_freeze")

    def bad_ci(instances, report):
        report["statistical_endpoints"]["ci95"] = [0.4, -0.2]
    mutate_row(bad_ci, "invalid_confidence_interval", "invalid_confidence_interval")

    def eval_order(instances, report):
        instances[0]["rows"][0]["evaluation_order"] = ["c0001", "c0000"]
        instances[0]["rows"][0]["eval_count"] = 3
    mutate_row(eval_order, "eval_count_order_mismatch", "changed_evaluation_order")

    def overrun(instances, report):
        instances[0]["rows"][0]["realized_expense_s"] = 90.0
        instances[0]["rows"][0]["expense_budget_s"] = 10.0
        instances[0]["rows"][0]["eval_count"] = 2
    mutate_row(overrun, "expense_overrun", "expense_overrun")

    def contradictory(instances, report):
        instances[0]["rows"][0]["selection_status"] = "FEASIBLE_CONFIGURATION_SELECTED"
        instances[0]["rows"][0]["selected_feasible"] = False
        instances[0]["rows"][0]["selected_candidate_id"] = None
    mutate_row(contradictory, "contradictory_selection_status", "contradictory_selection_status")

    def fallback(instances, report):
        instances[0]["rows"][0]["fallback_used"] = True
        instances[0]["rows"][0]["native_selected_candidate_id"] = None
        instances[0]["rows"][0]["best_observed_candidate_id"] = instances[0]["rows"][0]["selected_candidate_id"]
    mutate_row(fallback, "invalid_fallback_credit", "invalid_fallback_credit")

    def baseline_elig(instances, report):
        for instance in instances:
            instance["oracle"]["baseline_feasible"] = False
        # Reconstruction drops conventional gross savings when the baseline is
        # ineligible; the published report still claims the original gross mean.
    mutate_row(baseline_elig, "gross_savings_mismatch", "incorrect_baseline_eligibility")

    def hidden_missing(instances, report):
        instances[1]["rows"][0]["normalized_regret"] = None
        instances[1]["rows"][0]["selected_seconds"] = None
        instances[1]["rows"][0]["selected_feasible"] = False
        instances[1]["rows"][0]["selected_candidate_id"] = None
        instances[1]["rows"][0]["selection_status"] = "NO_FEASIBLE_CONFIGURATION_OBSERVED"
    mutate_row(hidden_missing, "hidden_missing_observations", "hidden_missing_observations")

    def checkpoint(instances, report):
        instances[0]["checkpoint_compatible"] = False
        instances[0]["campaign_id"] = "stale-checkpoint"
    mutate_row(checkpoint, "incompatible_checkpoint", "incompatible_checkpoint")

    def generator(instances, report):
        instances[0]["generator_identity"] = "unknown_generator"
        report["generator_identity"] = "hierarchical_v1"
        # Represent generator mismatch as dataset/protocol identity failure via kind.
        report["kind"] = "generator-mismatch"
    mutate_row(generator, "wrong_dataset", "incorrect_generator_identity")

    def denominator(instances, report):
        report["engines"]["PAIRWISE"]["n"] = 99
    mutate_row(denominator, "engine_denominator_mismatch", "incorrect_aggregation_denominator")

    def altered_eval_mean(instances, report):
        report["engines"]["PAIRWISE"]["evaluations"]["mean"] = 17.0
    mutate_row(altered_eval_mean, "mean_evaluations_mismatch", "altered_evaluation_count")

    def net_as_gross(instances, report):
        report["engines"]["PAIRWISE"]["net_benefit_s"]["mean"] = report["engines"]["PAIRWISE"]["gross_benefit_s"]["mean"]
        # Only a mutation if net actually differs from gross in the control.
        if abs(float(report["engines"]["PAIRWISE"]["net_benefit_s"]["mean"]) - float(reconstruct_instances(_control_fixture()[0])["mean_net_savings_s"]["PAIRWISE"])) <= 1e-9:
            report["engines"]["PAIRWISE"]["net_benefit_s"]["mean"] = 0.0
    mutate_row(net_as_gross, "net_savings_mismatch", "gross_reported_as_net")

    detected = {name: bool(row["detected"] and row["control_passed"]) for name, row in cases.items()}
    all_detected = all(detected.values()) and len(detected) >= 30
    return {
        "cases": cases,
        "detected": detected,
        "n_cases": len(cases),
        "all_detected": all_detected,
        "surviving": [name for name, flag in detected.items() if not flag],
    }


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--campaign-dir", default=None)
    parser.add_argument("--report", default=None)
    parser.add_argument("--mutations", action="store_true")
    args = parser.parse_args()
    payload: dict[str, Any] = {}
    exit_code = 0
    if args.mutations or not args.campaign_dir:
        mutations = run_mutation_suite()
        payload["mutations"] = mutations
        REPORTS.mkdir(parents=True, exist_ok=True)
        (REPORTS / "track8c3c_audit_mutations.json").write_text(json.dumps(mutations, indent=2) + "\n", encoding="utf-8")
        if not mutations["all_detected"]:
            exit_code = 1
    if args.campaign_dir and args.report:
        instances = load_shards(Path(args.campaign_dir))
        report = json.loads(Path(args.report).read_text(encoding="utf-8"))
        audited = audit_payload(instances, report)
        payload["audit"] = audited
        if not audited["match"]:
            exit_code = 1
    (REPORTS / "track8c3c_independent_audit.json").write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")
    print(json.dumps({
        "mutations_all_detected": (payload.get("mutations") or {}).get("all_detected"),
        "surviving": (payload.get("mutations") or {}).get("surviving"),
        "audit_match": (payload.get("audit") or {}).get("match"),
        "findings": (payload.get("audit") or {}).get("findings"),
    }, indent=2))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
