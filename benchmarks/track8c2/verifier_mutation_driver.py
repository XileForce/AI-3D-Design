"""Targeted correctness driver executed inside an isolated mutated-evidence interpreter."""
from __future__ import annotations

import argparse, copy, sys, tempfile
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("driver")
    parser.add_argument("--overlay", required=True)
    parser.add_argument("--repo", required=True)
    args = parser.parse_args()
    overlay = str(Path(args.overlay).resolve())
    repo = str(Path(args.repo).resolve())
    sys.path.insert(0, overlay)
    # Import the mutated package before loading the benchmark helpers. Once the
    # package/module objects are in sys.modules, helper imports reuse this copy.
    import studio.evidence.validators  # noqa: F401
    import studio.evidence.reconstruction  # noqa: F401
    import studio.evidence.campaigns  # noqa: F401
    import studio.evidence.integrity  # noqa: F401
    sys.path.insert(1, repo)

    from benchmarks.track8c2.positive_controls import receipt_for, valid_observations
    from studio.evidence.campaigns import CampaignManifest, validate_campaign_compatibility
    from studio.evidence.capabilities import GATE_A, GATE_C, GATE_D, GATE_E, GATE_F, GATE_G, GATE_L, GATE_N, GATE_P, GATE_Q, GATE_R, GATE_Y, GATE_Z
    from studio.evidence.integrity import detect_duplicates, ArtifactRecord, verify_artifact_record
    from studio.evidence.predicates import Predicate, PredicateKind, evaluate_predicate, is_strict_int, is_strict_number
    from studio.evidence.compatibility import check_source_compatibility
    from studio.evidence.reconstruction import reconstruct_optimizer_budget, reconstruct_population, reconstruct_slicer_aggregation, reconstruct_statistics
    from studio.evidence.validators import evaluate_contract

    def gate_case(gate, mutate=None, receipt_mutate=None, artifact_corrupt=False, remove=None, receipt_status=None, corrupt_content=None):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            contract, obs, artifacts = valid_observations(base)[gate]
            obs = copy.deepcopy(obs)
            if remove:
                for key in remove: obs.pop(key, None)
            if mutate:
                obs.update(mutate)
            receipt = receipt_for(contract, obs, artifacts=artifacts)
            if receipt_mutate:
                receipt_mutate(receipt)
            if receipt_status:
                receipt["execution_status"] = receipt_status
            if artifact_corrupt and artifacts:
                (base / artifacts[0]["path"]).write_bytes(corrupt_content if corrupt_content is not None else b"corrupted-mutant-driver")
            return evaluate_contract(contract, [receipt], base_dir=base)

    def expect_gate(gate, bad_cases):
        if gate_case(gate).status != "PASS":
            return False
        return all(gate_case(gate, **bad).status != "PASS" for bad in bad_cases)

    def zstatus(status):
        return "PASS" if status == 0 else "FAIL"

    driver = args.driver
    try:
        if driver == "types":
            def ep(kind, value, expected=None):
                return evaluate_predicate(Predicate(kind, expected), value)[0]
            ok = (not is_strict_int(True) and not is_strict_number(float("nan"))
                  and gate_case("C", mutate={"mutations_detected": True}).status != "PASS"
                  and gate_case("C", mutate={"mutations_executed": 0}).status != "PASS"
                  and gate_case("H", mutate={"inference_s": float("nan")}).status != "PASS"
                  and ep(PredicateKind.POSITIVE_INTEGER, 1) and not ep(PredicateKind.POSITIVE_INTEGER, 0)
                  and ep(PredicateKind.NONNEGATIVE_INTEGER, 0) and not ep(PredicateKind.NONNEGATIVE_INTEGER, -1)
                  and ep(PredicateKind.NUMERIC_RANGE, 1.0, (1.0, 2.0)) and ep(PredicateKind.NUMERIC_RANGE, 2.0, (1.0, 2.0))
                  and not ep(PredicateKind.NUMERIC_RANGE, 0.5, (1.0, 2.0)) and not ep(PredicateKind.NUMERIC_RANGE, 2.5, (1.0, 2.0))
                  and not ep(PredicateKind.EQUALS, float("nan"), float("nan"))
                  and not ep(PredicateKind.OBSERVATIONS_CONSISTENT, {"started_at_utc":"2026-01-01T00:00:02Z","finished_at_utc":"2026-01-01T00:00:01Z"}))
        elif driver == "artifact":
            ok = gate_case("E4").status == "PASS" and gate_case("E4", artifact_corrupt=True, corrupt_content=b"bad").status != "PASS"
            if ok:
                with tempfile.TemporaryDirectory() as td:
                    p = Path(td) / "a.bin"; p.write_bytes(b"abc")
                    import hashlib
                    rec = ArtifactRecord("a", "test", "a.bin", hashlib.sha256(b"abc").hexdigest(), 3, "2026-01-01T00:00:00Z", "e", "public", "on_disk")
                    valid, finding = verify_artifact_record(rec, base_dir=Path(td))
                    rec_bad = ArtifactRecord("a", "test", "a.bin", "0" * 64, 3, "2026-01-01T00:00:00Z", "e", "public", "on_disk")
                    valid_bad, finding_bad = verify_artifact_record(rec_bad, base_dir=Path(td))
                    rec_size = ArtifactRecord("a", "test", "a.bin", hashlib.sha256(b"abc").hexdigest(), 4, "2026-01-01T00:00:00Z", "e", "public", "on_disk")
                    size_bad, _ = verify_artifact_record(rec_size, base_dir=Path(td))
                    ok = valid and not valid_bad and not size_bad
        elif driver == "source":
            contract, obs, arts = valid_observations(Path(tempfile.mkdtemp()))["A"]
            receipt = receipt_for(contract, obs)
            ok = evaluate_contract(contract, [receipt], expected_source_fingerprint="control-source-fp").status == "PASS"
            scoped_ok, _ = check_source_compatibility("abc", "abc")
            scoped_bad, _ = check_source_compatibility("abc", "def")
            scoped_empty, _ = check_source_compatibility("", "def")
            scoped_empty_equal, _ = check_source_compatibility("", "")
            ok = ok and scoped_ok and not scoped_bad and not scoped_empty and not scoped_empty_equal
            ok = ok and evaluate_contract(contract, [receipt], expected_source_fingerprint="wrong").status != "PASS"
            ok = ok and evaluate_contract(contract, [receipt], expected_campaign_id="wrong").status != "PASS"
        elif driver == "failed":
            ok = gate_case("A", receipt_status="FAILED").status == "FAIL"
        elif driver == "wrongkind":
            ok = gate_case("E", receipt_mutate=lambda r: r.update(execution_kind="SYNTHETIC")).status != "PASS"
        elif driver == "missing":
            ok = expect_gate("A", [{"remove": ["typed_validation_active"]}, {"remove": ["hardcoded_booleans_removed"]}])
        elif driver == "population":
            clean = reconstruct_population(["j1","j2"], [{"logical_job_id":"j1","status":"SUCCEEDED"},{"logical_job_id":"j2","status":"FAILED"}])
            missing = reconstruct_population(["j1","j2"], [{"logical_job_id":"j1","status":"SUCCEEDED"}])
            conflict = reconstruct_population(["j1"], [{"logical_job_id":"j1","status":"SUCCEEDED"},{"logical_job_id":"j1","status":"FAILED"}])
            exact_ok = evaluate_predicate(Predicate(PredicateKind.EXACT_POPULATION, 2), [1, 2])[0]
            exact_bad = evaluate_predicate(Predicate(PredicateKind.EXACT_POPULATION, 2), [1])[0]
            min_ok = evaluate_predicate(Predicate(PredicateKind.MINIMUM_POPULATION, 2), [1, 2])[0]
            min_bad = evaluate_predicate(Predicate(PredicateKind.MINIMUM_POPULATION, 2), [1])[0]
            ok = clean["reconciliation_clean"] and missing["unaccounted"] == 1 and not missing["reconciliation_clean"] and conflict["conflicting_logical_jobs"] and exact_ok and not exact_bad and min_ok and not min_bad
        elif driver == "slicer":
            rows = [{"case_id":"c1","engine":"e","verified":True,"preparation_duration_s":1.0,"estimated_print_duration_s":1.0,"material_usage_g":1.0}]
            clean = reconstruct_slicer_aggregation(rows, expected_cases=1)
            bad = reconstruct_slicer_aggregation([dict(rows[0], material_usage_g=None)], expected_cases=1)
            mismatch = reconstruct_slicer_aggregation(rows, expected_cases=2)
            same_rows = rows + [{"case_id":"c1","engine":"other","verified":True,"preparation_duration_s":1.0,"estimated_print_duration_s":1.0,"material_usage_g":1.0}]
            same_coverage = reconstruct_slicer_aggregation(same_rows, expected_cases=1)
            coverage = reconstruct_slicer_aggregation(rows + [{"case_id":"c2","engine":"other","verified":True,"preparation_duration_s":1.0,"estimated_print_duration_s":1.0,"material_usage_g":1.0}], expected_cases=2)
            ok = not any(f.severity == "ERROR" for f in clean["findings"]) and bad["missing_material_count"] == 1 and bad["findings"] and mismatch["findings"] and not any(f.code == "SLICER_COMPARABLE_COVERAGE_MISMATCH" for f in same_coverage["findings"]) and any(f.code == "SLICER_COMPARABLE_COVERAGE_MISMATCH" for f in coverage["findings"])
        elif driver == "budget":
            rows = [
                {"seq":1,"timestamp_utc":"2026-01-01T00:00:00Z","event_type":"CANDIDATE_AVAILABLE","candidate_id":"c","predicted_cost_s":1.0},
                {"seq":2,"timestamp_utc":"2026-01-01T00:00:01Z","event_type":"STOPPING_DECISION","candidate_id":"c","decision_used_realized_cost":True,"realized_cost_s":1.0},
                {"seq":3,"timestamp_utc":"2026-01-01T00:00:02Z","event_type":"EVALUATION_COMPLETED","candidate_id":"c","realized_cost_s":1.0,"objective_value":1.0,"eligible":True},
                {"seq":4,"timestamp_utc":"2026-01-01T00:00:03Z","event_type":"FINAL_SELECTION","candidate_id":"c"},
            ]
            result = reconstruct_optimizer_budget(rows, budget_expense_s=10.0)
            explicit_rows = copy.deepcopy(rows)
            explicit_rows[1].pop("realized_cost_s", None)
            explicit = reconstruct_optimizer_budget(explicit_rows, budget_expense_s=10.0)
            cited_rows = copy.deepcopy(rows)
            cited_rows[1].pop("decision_used_realized_cost", None)
            cited = reconstruct_optimizer_budget(cited_rows, budget_expense_s=10.0)
            causal_rows = [
                {"seq":1,"timestamp_utc":"2026-01-01T00:00:00Z","event_type":"EVALUATION_COMPLETED","candidate_id":"c","realized_cost_s":1.0,"objective_value":1.0},
                {"seq":2,"timestamp_utc":"2026-01-01T00:00:01Z","event_type":"EVALUATION_STARTED","candidate_id":"c"},
            ]
            causal = reconstruct_optimizer_budget(causal_rows, budget_expense_s=10.0)
            ok = (result["future_cost_leakage_detected"] and any(f.code == "FUTURE_COST_LEAKAGE" for f in result["findings"])
                  and explicit["future_cost_leakage_detected"] and cited["future_cost_leakage_detected"]
                  and any(f.code == "LEDGER_SEMANTIC_ORDER_INVALID" for f in causal["findings"]))
        elif driver == "statistics":
            rows = [{"regret":1.0,"family":"a","input_id":"i1"},{"regret":2.0,"family":"b","input_id":"i2"}]
            good = reconstruct_statistics(rows, {"mean":1.5})
            bad = reconstruct_statistics(rows, {"mean":1.4})
            dup = reconstruct_statistics(rows + [dict(rows[0])], {"mean":4.0/3.0,"count":3})
            metric_pred = Predicate(PredicateKind.RECONSTRUCTED_METRIC_MATCHES, lambda raw: sum(raw) / len(raw), tolerance=0.25)
            metric_exact = evaluate_predicate(metric_pred, 1.25, context={"source_data":[1.0, 2.0]})[0]
            metric_outside = evaluate_predicate(metric_pred, 1.0, context={"source_data":[1.0, 2.0]})[0]
            ok = good["computational_validity"] == "VALID" and bad["computational_validity"] == "INVALID" and dup["experimental_validity"] == "INVALID" and metric_exact and not metric_outside
        elif driver == "campaign":
            obs = {"protocol_id":"p","dataset_id":"d","algorithm_revision":"a","hardware_class":"h","execution_class":"INTEGRATION_TEST","logical_job_id":"j"}
            receipt = receipt_for(GATE_A, obs, campaign_id="camp")
            manifest = CampaignManifest("camp","p","2025-12-31T00:00:00Z","d","control-config-fp","control-backend-fp","a","h","INTEGRATION_TEST",["j"])
            clean, _ = validate_campaign_compatibility([receipt], manifest)
            foreign = copy.deepcopy(receipt); foreign["campaign_id"] = "other"
            foreign_bad, ff = validate_campaign_compatibility([foreign], manifest)
            frozen = copy.deepcopy(receipt); frozen["started_at_utc"] = "2025-12-30T00:00:00Z"; frozen["observations"]["confirmation"] = True
            frozen_bad, pf = validate_campaign_compatibility([frozen], manifest)
            retry = copy.deepcopy(receipt); retry["execution_id"] = "retry"; retry["execution_status"] = "FAILED"
            retry_bad, rf = validate_campaign_compatibility([receipt, retry], manifest)
            unscheduled = copy.deepcopy(receipt); unscheduled["observations"]["logical_job_id"] = "j2"
            unscheduled_bad, _ = validate_campaign_compatibility([unscheduled], manifest)
            ok = clean and not foreign_bad and not frozen_bad and not retry_bad and not unscheduled_bad
        elif driver == "duplicates":
            a = receipt_for(GATE_A, {"logical_job_id":"j","result":"ok"}, execution_id="same")
            b = copy.deepcopy(a); b["observations"]["result"] = "different"
            report = detect_duplicates([a,b])
            ok = bool(report["conflicting_duplicate_ids"]) and any(f.code == "CONFLICTING_DUPLICATE_EXECUTION_ID" for f in report["findings"])
        elif driver == "gateC":
            ok = expect_gate("C", [{"mutate":{"mutations_executed":0}}, {"mutate":{"mutations_undetected":1}}, {"mutate":{"mutations_detected":True}}])
        elif driver == "gateD":
            ok = expect_gate("D", [{"mutate":{"read_only":False}}, {"mutate":{"heartbeat_worker_id":"wrong"}}, {"mutate":{"printer_commands_issued":1}}])
        elif driver == "gateF":
            ok = expect_gate("F", [{"mutate":{"jobs_completed":2}}, {"mutate":{"duplicate_results":1}}])
        elif driver == "gateG":
            ok = expect_gate("G", [{"mutate":{"gaming_cleared_at_utc":"2026-01-01T00:00:01Z"}}, {"mutate":{"dropped_frames":1}}])
        elif driver == "gateL":
            ok = expect_gate("L", [{"mutate":{"selected_candidate_id":"unevaluated"}}, {"mutate":{"registered_algorithm_id":"pairwise"}}, {"remove":["execution_trace_verified"]}])
        elif driver == "gateN":
            ok = expect_gate("N", [{"mutate":{"future_cost_leakage_detected":True}}, {"mutate":{"cost_ledger":[{"cost_s":-1.0,"cumulative_spent_s":-1.0}]}}])
        elif driver == "gateP":
            ok = expect_gate("P", [{"mutate":{"instances":5999,"unique_manufacturing_inputs":5999,"diversity_disclosed":True}}, {"mutate":{"unique_manufacturing_inputs":30}}, {"mutate":{"post_hoc_protocol_freeze":True}}])
        elif driver == "gateY":
            ok = expect_gate("Y", [{"mutate":{"production_engine":"hybrid"}}, {"mutate":{"history_influence_enabled":True}}, {"mutate":{"readonly_printer":False}}])
        elif driver == "gateQ":
            ok = expect_gate("Q", [{"mutate":{"outstanding_jobs_completed":42}}, {"mutate":{"jobs_accounted":221}}])
        elif driver == "gateR":
            ok = expect_gate("R", [{"mutate":{"engines_executed":["track6c"]}}, {"mutate":{"cases_total":40,"cases_verified":40}}, {"mutate":{"cases_verified":40}}])
        elif driver == "gateZ":
            ok = expect_gate("Z", [{"mutate":{"lifecycle_transitions":["started"]}}, {"receipt_mutate":lambda r: r.update(execution_kind="SYNTHETIC")}])
        elif driver == "timestamps":
            def reverse(r): r.update(started_at_utc="2026-01-01T00:00:02Z", finished_at_utc="2026-01-01T00:00:01Z")
            ok = gate_case("A").status == "PASS" and gate_case("A", receipt_mutate=reverse).status != "PASS"
        else:
            raise ValueError(f"unknown driver {driver}")
    except Exception as exc:
        print(f"driver-error:{type(exc).__name__}:{exc}")
        return 2
    print(f"{driver}:{'correct' if ok else 'mutant-behavior-observed'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

