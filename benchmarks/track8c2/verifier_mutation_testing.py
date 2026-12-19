"""Isolated source-mutation testing for the Track 8C.2 evidence verifier."""
from __future__ import annotations

import json, os, shutil, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DRIVER = ROOT / "benchmarks" / "track8c2" / "verifier_mutation_driver.py"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"


def m(mid, category, path, old, new, driver, description):
    return {"mutant_id":mid,"category":category,"path":path,"old":old,"new":new,"driver":driver,"description":description}

P="studio/evidence/predicates.py"; V="studio/evidence/validators.py"; I="studio/evidence/integrity.py"; CA="studio/evidence/campaigns.py"; CO="studio/evidence/compatibility.py"; R="studio/evidence/reconstruction.py"
S="studio/evidence/capabilities/safety.py"; O="studio/evidence/capabilities/observer.py"; OP="studio/evidence/capabilities/optimizer.py"; MA="studio/evidence/capabilities/manufacturing.py"

MUTANTS=[
# Critical safety and evidence-integrity mutants.
m("crit_strict_int_accepts_bool","critical_safety",P,"return isinstance(v, int) and not isinstance(v, bool)","return isinstance(v, int)","types","bool accepted as integer"),
m("crit_finite_accepts_nan","critical_safety",P,"return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)","return isinstance(v, (int, float)) and not isinstance(v, bool)","types","NaN/Inf accepted as finite"),
m("crit_wrong_execution_kind","critical_safety",V,"if receipt.get(\"execution_kind\") not in contract.required_kinds:","if receipt.get(\"execution_kind\") in contract.required_kinds:","wrongkind","wrong execution class accepted"),
m("crit_source_fp_inverted","critical_safety",V,"if expected_source_fingerprint is not None and receipt.get(\"source_fingerprint\") != expected_source_fingerprint:","if expected_source_fingerprint is not None and receipt.get(\"source_fingerprint\") == expected_source_fingerprint:","source","source-compatibility equality inverted"),
m("crit_ignore_failed_execution","critical_safety",V,"if status != \"SUCCEEDED\":","if False:","failed","unsuccessful executions silently ignored"),
m("crit_validator_artifact_bypass","critical_safety",V,"ok, why = verify_artifact_checksum(artifact, base_dir=base_dir)","ok, why = True, \"mutant-bypass\"","artifact","artifact checksum verification bypassed"),
m("crit_readonly_inverted","critical_safety",S,"fr(\"readonly_printer\", ptrue()),","fr(\"readonly_printer\", pfalse()),","gateY","read-only printer safety boolean inverted"),
m("crit_history_influence_inverted","critical_safety",S,"fr(\"history_influence_enabled\", pfalse()),","fr(\"history_influence_enabled\", ptrue()),","gateY","history influence safety boolean inverted"),
m("crit_production_engine_inverted","critical_safety",S,"fr(\"production_engine\", peq(\"track6c\")),","fr(\"production_engine\", peq(\"hybrid\")),","gateY","production engine expectation inverted"),
m("crit_integrity_sha_bypass","critical_safety",I,"if observed_sha is None or observed_sha.lower() != record.content_fingerprint.lower():","if False:","artifact","artifact record checksum verification removed"),
# Six original acceptance-regression mutants.
m("reviewer_gateD_remove_readonly","reviewer_regression",O,"        fr(\"read_only\", ptrue()),\n","", "gateD","Gate D required read-only predicate removed"),
m("reviewer_gateL_remove_selection","reviewer_regression",OP,"    cross=(cr(\"selection_reconstructed_from_sequence\", _selected_in_sequence),),","    cross=(),","gateL","Gate L selection reconstruction removed"),
m("reviewer_gateP_lower_population","reviewer_regression",OP,"(\"instances\", 6000)","(\"instances\", 600)","gateP","Gate P population minimum weakened"),
m("reviewer_gateY_remove_engine","reviewer_regression",S,"        fr(\"production_engine\", peq(\"track6c\")),\n","", "gateY","Gate Y production-engine predicate removed"),
m("reviewer_gateR_remove_pairwise","reviewer_regression",MA,"    cross=(cr(\"complete_pairwise_denominator\", _pairwise_cases), cr(\"pairwise_engine_executed\", _engines_include_pairwise)),","    cross=(cr(\"complete_pairwise_denominator\", _pairwise_cases),),","gateR","Gate R pairwise-engine validation removed"),
m("reviewer_gateC_arithmetic_inverted","reviewer_regression",S,"    if det + und != exe:","    if det + und == exe:","gateC","Gate C mutation arithmetic inverted"),
# Predicate boundary and equality mutants.
m("pred_positive_int_boundary","predicate_boundary",P,"return _ok() if is_strict_int(value) and value > 0 else _fail(pred, \"value is not a positive strict integer\", actual=value)","return _ok() if is_strict_int(value) and value >= 0 else _fail(pred, \"value is not a positive strict integer\", actual=value)","types","positive integer boundary >= mutated"),
m("pred_nonnegative_int_boundary","predicate_boundary",P,"return _ok() if is_strict_int(value) and value >= 0 else _fail(pred, \"value is not a nonnegative strict integer\", actual=value)","return _ok() if is_strict_int(value) and value > 0 else _fail(pred, \"value is not a nonnegative strict integer\", actual=value)","types","nonnegative integer boundary mutated"),
m("pred_range_lower_boundary","predicate_boundary",P,"if minimum is not None and float(value) < float(minimum):","if minimum is not None and float(value) <= float(minimum):","types","numeric lower boundary mutated"),
m("pred_range_upper_boundary","predicate_boundary",P,"if maximum is not None and float(value) > float(maximum):","if maximum is not None and float(value) >= float(maximum):","types","numeric upper boundary mutated"),
m("pred_exact_population_inverted","predicate_boundary",P,"ok = actual_count == expected_count if kind is PredicateKind.EXACT_POPULATION else actual_count >= expected_count","ok = actual_count != expected_count if kind is PredicateKind.EXACT_POPULATION else actual_count >= expected_count","population","exact-population equality inverted"),
m("pred_minimum_population_boundary","predicate_boundary",P,"ok = actual_count == expected_count if kind is PredicateKind.EXACT_POPULATION else actual_count >= expected_count","ok = actual_count == expected_count if kind is PredicateKind.EXACT_POPULATION else actual_count > expected_count","population","minimum-population boundary mutated"),
m("pred_strict_equality_inverted","predicate_boundary",P,"return bool(a == b)","return bool(a != b)","gateY","strict equality inverted"),
m("pred_float_nan_check_removed","predicate_boundary",P,"if isinstance(a, float) and (math.isnan(a) or math.isinf(a)):","if False:","types","float NaN equality guard removed"),
m("pred_observation_chronology_removed","predicate_boundary",P,"if start is None or end is None or start > end:","if False:","types","observation timestamp ordering removed"),
# Provenance, campaign, artifact, and duplicate mutants.
m("prov_campaign_mismatch_inverted","provenance_campaign",V,"if expected_campaign_id is not None and receipt.get(\"campaign_id\") != expected_campaign_id:","if expected_campaign_id is not None and receipt.get(\"campaign_id\") == expected_campaign_id:","source","campaign equality inverted"),
m("prov_receipt_chronology_removed","provenance_campaign",V,"if start is None or finish is None or start > finish:","if False:","timestamps","receipt start/finish chronology removed"),
m("prov_scoped_source_inverted","provenance_campaign",CO,"if receipt_fp != expected_fp:","if receipt_fp == expected_fp:","source","scoped source compatibility inverted"),
m("prov_scoped_empty_allowed","provenance_campaign",CO,"if not is_strict_str(receipt_fp) or not receipt_fp.strip() or not is_strict_str(expected_fp) or not expected_fp.strip():","if False:","source","empty scoped fingerprints accepted"),
m("prov_cross_campaign_inverted","provenance_campaign",CA,"if campaign_id != manifest.campaign_id:","if campaign_id == manifest.campaign_id:","campaign","cross-campaign comparison inverted"),
m("prov_campaign_dimension_inverted","provenance_campaign",CA,"return any(value == expected for value in values), values[0]","return any(value != expected for value in values), values[0]","campaign","campaign dimension equality inverted"),
m("prov_freeze_chronology_inverted","provenance_campaign",CA,"if confirmation and (started is None or started < frozen):","if confirmation and (started is None or started > frozen):","campaign","confirmation freeze chronology inverted"),
m("prov_schedule_validation_removed","provenance_campaign",CA,"if manifest.scheduled_logical_jobs:","if False:","campaign","scheduled-job population validation removed"),
m("prov_retry_conflict_inverted","provenance_campaign",CA,"if len(outcomes) > 1:","if len(outcomes) == 1:","campaign","conflicting retry detection inverted"),
m("prov_duplicate_execution_inverted","provenance_campaign",I,"elif len(canonical) == 1:","elif len(canonical) != 1:","duplicates","duplicate execution canonical comparison inverted"),
m("prov_artifact_size_bypass","provenance_campaign",I,"if observed_size != record.byte_size:","if False:","artifact","artifact byte-size verification removed"),
# Reconstruction and statistical mutants.
m("recon_population_reconciliation_inverted","reconstruction",R,"exact_reconciliation = additive == scheduled_count","exact_reconciliation = additive != scheduled_count","population","population reconciliation equality inverted"),
m("recon_unaccounted_zero_inverted","reconstruction",R,"clean = exact_reconciliation and counts[\"unaccounted\"] == 0 and not conflicting_logical_jobs and unscheduled_rows == 0 and invalid_rows == 0 and bool(scheduled_ids)","clean = exact_reconciliation and counts[\"unaccounted\"] != 0 and not conflicting_logical_jobs and unscheduled_rows == 0 and invalid_rows == 0 and bool(scheduled_ids)","population","unaccounted-population requirement inverted"),
m("recon_slicer_missing_material_disabled","reconstruction",R,"        if material is None:","        if False:","slicer","missing material accounting disabled"),
m("recon_engine_coverage_inverted","reconstruction",R,"comparable = all(cases == reference for cases in nonempty_sets.values())","comparable = all(cases != reference for cases in nonempty_sets.values())","slicer","engine coverage equality inverted"),
m("recon_causal_order_inverted","reconstruction",R,"if ranks != sorted(ranks):","if ranks == sorted(ranks):","budget","ledger causal-order validation inverted"),
m("recon_future_cost_explicit_disabled","reconstruction",R,"if explicit_use and not already_evaluated:","if False:","budget","explicit future-cost leakage detection disabled"),
m("recon_future_cost_citation_disabled","reconstruction",R,"if cited_realized is not None and candidate is not None and not already_evaluated:","if False:","budget","unevaluated realized-cost citation detection disabled"),
m("recon_metric_tolerance_boundary","reconstruction",P,"same = abs(float(observed) - float(reconstructed)) <= float(tolerance)","same = abs(float(observed) - float(reconstructed)) < float(tolerance)","statistics","metric tolerance boundary mutated"),
m("recon_duplicate_population_inverted","reconstruction",R,"if input_identities and len(set(map(repr, input_identities))) < len(input_identities):","if input_identities and len(set(map(repr, input_identities))) == len(input_identities):","statistics","duplicate-input population detection inverted"),
# Contract-logic mutants across observer, optimizer, manufacturing, and physical evidence.
m("logic_queue_exactness_inverted","contract_logic",O,"if any(obs[k] != inserted for k in keys[1:]):","if any(obs[k] == inserted for k in keys[1:]):","gateF","queue exact reconstruction inverted"),
m("logic_gaming_order_inverted","contract_logic",O,"if deferred is None or cleared is None or deferred >= cleared:","if deferred is None or cleared is None or deferred < cleared:","gateG","gaming deferral strict order inverted"),
m("logic_gateN_leakage_inverted","contract_logic",OP,"if obs.get(\"future_cost_leakage_detected\") is True:","if obs.get(\"future_cost_leakage_detected\") is not True:","gateN","Gate N future-cost flag inverted"),
m("logic_confirmation_diversity_boundary","contract_logic",OP,"if is_strict_int(pools) and pools >= 30 and is_strict_int(inputs) and inputs >= 6000:","if is_strict_int(pools) and pools > 30 and is_strict_int(inputs) and inputs > 6000:","gateP","confirmation diversity boundary mutated"),
m("logic_pairwise_membership_inverted","contract_logic",MA,"return isinstance(engines, list) and \"pairwise\" in engines, \"engines_executed must include pairwise\"","return isinstance(engines, list) and \"pairwise\" not in engines, \"engines_executed must include pairwise\"","gateR","pairwise engine membership inverted"),
m("logic_pairwise_denominator_inverted","contract_logic",MA,"if verified != total:","if verified == total:","gateR","pairwise denominator equality inverted"),
m("logic_outstanding_jobs_inverted","contract_logic",MA,"return is_strict_int(required) and required == 43 and is_strict_int(completed) and completed == 43, \"all 43 outstanding historical jobs must be completed and retained in the denominator\"","return is_strict_int(required) and required != 43 and is_strict_int(completed) and completed != 43, \"all 43 outstanding historical jobs must be completed and retained in the denominator\"","gateQ","historical outstanding-job equality inverted"),
m("logic_physical_lifecycle_or","contract_logic",MA,'return check_physical_lifecycle_state_machine(\n        obs.get("lifecycle_transitions"),\n        session_class=obs.get("observation_session_class"),\n        expected_occurrence_id=obs.get("occurrence_id"),\n    )','return True, ""',"gateZ","physical lifecycle invariant bypassed"),
m("logic_selection_membership_inverted","contract_logic",OP,"return isinstance(seq, list) and bool(seq) and selected in seq, \"selected candidate is absent from the reconstructed evaluation sequence\"","return isinstance(seq, list) and bool(seq) and selected not in seq, \"selected candidate is absent from the reconstructed evaluation sequence\"","gateL","selected-candidate membership inverted"),
]


EQUIVALENT_EXPLANATIONS={"pred_float_nan_check_removed":"equivalent defensive duplicate: the symmetric second-operand NaN/Inf guard rejects the same floating-point equality cases","prov_receipt_chronology_removed":"redundant defense-in-depth mutant: strict receipt schema validation rejects reversed start/finish timestamps before this validator branch can change acceptance behavior"}

def copy_studio(destination: Path) -> None:
    shutil.copytree(ROOT / "studio", destination / "studio", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))


def run_driver(overlay: Path, driver: str, timeout: int = 20) -> dict:
    cmd = [str(PYTHON), str(DRIVER), driver, "--overlay", str(overlay), "--repo", str(ROOT)]
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    started = time.perf_counter()
    try:
        proc = subprocess.run(cmd, cwd=str(overlay), env=env, text=True, capture_output=True, timeout=timeout)
        return {"returncode": proc.returncode, "stdout": proc.stdout[-4000:], "stderr": proc.stderr[-4000:], "timeout": False, "runtime_s": time.perf_counter()-started}
    except subprocess.TimeoutExpired as exc:
        return {"returncode": None, "stdout": (exc.stdout or "")[-4000:] if isinstance(exc.stdout,str) else "", "stderr": (exc.stderr or "")[-4000:] if isinstance(exc.stderr,str) else "", "timeout": True, "runtime_s": time.perf_counter()-started}


def execute_mutant(mutant: dict, workspace: Path) -> dict:
    overlay = workspace / mutant["mutant_id"]
    overlay.mkdir(parents=True)
    copy_studio(overlay)
    target = overlay / mutant["path"]
    if not target.is_file():
        return {**mutant, "outcome":"invalid_mutant", "reason":"target file missing"}
    text = target.read_text(encoding="utf-8")
    count = text.count(mutant["old"])
    if count != 1:
        return {**mutant, "outcome":"invalid_mutant", "reason":f"target count {count}, expected exactly 1"}
    target.write_text(text.replace(mutant["old"], mutant["new"], 1), encoding="utf-8")
    result = run_driver(overlay, mutant["driver"])
    if result["timeout"]:
        outcome = "timeout"
    elif result["returncode"] == 0:
        outcome = "survived"
    else:
        outcome = "killed"
    reason = None
    if outcome == "survived" and mutant["mutant_id"] in EQUIVALENT_EXPLANATIONS:
        outcome = "equivalent"
        reason = EQUIVALENT_EXPLANATIONS[mutant["mutant_id"]]
    return {**mutant, "outcome":outcome, "reason":reason, "returncode":result["returncode"], "runtime_s":result["runtime_s"], "stdout":result["stdout"], "stderr":result["stderr"]}


def run_mutation_testing(output_json=None, output_jsonl=None, workers: int = 4) -> dict:
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="track8c2-verifier-mutation-") as td:
        workspace = Path(td)
        # Validate each targeted driver once against an unmutated isolated copy so
        # driver/harness defects are not misclassified as killed mutants.
        baseline = workspace / "baseline"; baseline.mkdir(); copy_studio(baseline)
        drivers = sorted({m["driver"] for m in MUTANTS})
        with ThreadPoolExecutor(max_workers=workers) as pool:
            baseline_results = dict(zip(drivers, pool.map(lambda d: run_driver(baseline, d), drivers)))
        bad_drivers = {d:r for d,r in baseline_results.items() if r["timeout"] or r["returncode"] != 0}
        rows = []
        if bad_drivers:
            for mutant in MUTANTS:
                rows.append({**mutant, "outcome":"invalid_mutant", "reason":"baseline driver failed", "driver_baseline":bad_drivers.get(mutant["driver"])})
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = {pool.submit(execute_mutant, mutant, workspace / "mutants"): mutant for mutant in MUTANTS}
                for future in as_completed(futures):
                    rows.append(future.result())
        rows.sort(key=lambda row: row["mutant_id"])
        total=len(rows); invalid=sum(r["outcome"]=="invalid_mutant" for r in rows); timeouts=sum(r["outcome"]=="timeout" for r in rows)
        killed=sum(r["outcome"]=="killed" for r in rows); surviving=sum(r["outcome"]=="survived" for r in rows); equivalent=sum(r["outcome"]=="equivalent" for r in rows)
        executed=total-invalid
        denominator=executed-equivalent
        score=(killed/denominator) if denominator else 0.0
        crit=[r for r in rows if r["category"]=="critical_safety"]; reviewer=[r for r in rows if r["category"]=="reviewer_regression"]
        out={
            "schema":"ai3d.track8c2.verifier_mutation_score.v1","total_mutants":total,"executed_mutants":executed,"killed_mutants":killed,
            "surviving_mutants":surviving,"equivalent_mutants":equivalent,"invalid_mutants":invalid,"timeouts":timeouts,
            "mutation_score":score,"critical_safety_killed":sum(r["outcome"]=="killed" for r in crit),"critical_safety_total":len(crit),
            "reviewer_regression_killed":sum(r["outcome"]=="killed" for r in reviewer),"reviewer_regression_total":len(reviewer),
            "critical_safety_all_killed":all(r["outcome"]=="killed" for r in crit),"reviewer_regression_all_killed":all(r["outcome"]=="killed" for r in reviewer),
            "meets_threshold":score>=0.90 and all(r["outcome"]=="killed" for r in crit) and all(r["outcome"]=="killed" for r in reviewer),
            "surviving_mutant_ids":[r["mutant_id"] for r in rows if r["outcome"]=="survived"],"runtime_s":time.perf_counter()-started,"mutants":rows,
        }
        output_json=output_json or ROOT/"reports/track8c2_verifier_mutation_score.json"; output_jsonl=output_jsonl or ROOT/"reports/track8c2_verifier_mutation_score.jsonl"
        output_json.parent.mkdir(parents=True,exist_ok=True); output_json.write_text(json.dumps(out,indent=2,sort_keys=True),encoding="utf-8")
        output_jsonl.write_text("".join(json.dumps(r,sort_keys=True)+"\n" for r in rows),encoding="utf-8")
        return out

if __name__ == "__main__":
    result=run_mutation_testing()
    print(json.dumps({k:result[k] for k in ("total_mutants","executed_mutants","killed_mutants","surviving_mutants","equivalent_mutants","invalid_mutants","timeouts","mutation_score","critical_safety_killed","critical_safety_total","reviewer_regression_killed","reviewer_regression_total","meets_threshold","runtime_s")},indent=2))
    if result["surviving_mutant_ids"]: print("surviving:", result["surviving_mutant_ids"])
    raise SystemExit(0 if result["meets_threshold"] else 1)



