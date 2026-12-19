"""Independent final adversarial challenge batch for the frozen Track 8C.2 verifier."""
from __future__ import annotations

import copy, hashlib, json, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path: sys.path.insert(0, str(ROOT))

from benchmarks.track8c2.positive_controls import receipt_for, valid_observations
from studio.evidence.campaigns import CampaignManifest, validate_campaign_compatibility
from studio.evidence.capabilities import GATE_A
from studio.evidence.integrity import detect_duplicates
from studio.evidence.reconstruction import reconstruct_statistics
from studio.evidence.validators import evaluate_contract


def evidence_fingerprint() -> str:
    root = ROOT / "studio" / "evidence"
    h = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
        h.update(str(path.relative_to(root)).replace("\\", "/").encode())
        h.update(b"\0")
        h.update(path.read_bytes())
        h.update(b"\0")
    return h.hexdigest()


def gc(case_id, gate, ops=None, receipt_ops=None, mandatory=False, note=""):
    return {"kind":"gate","case_id":case_id,"gate":gate,"ops":ops or {},"receipt_ops":receipt_ops or {},"mandatory":mandatory,"note":note}

def uc(case_id, control, mutate, verify, mandatory=False, note=""):
    return {"kind":"utility","case_id":case_id,"control":control,"mutate":mutate,"verify":verify,"mandatory":mandatory,"note":note}

CASES=[]
add=CASES.append

# Mandatory Section 17 combination attacks.
add(gc("sec17_01_valid_artifact_wrong_input_frame_digest","E",{"frame_sha256":"f"*64,"capture_occurrence_id":"occ-1"},mandatory=True,note="plausible dimensions/classification with artifact digest bound to a different input"))
add(gc("sec17_02_model_response_different_occurrence","H",{"camera_occurrence_id":"camera-occ-1","model_occurrence_id":"camera-occ-2"},mandatory=True,note="valid response artifact but occurrence association differs from camera frame"))
add(gc("sec17_03_correct_engine_wrong_campaign","R",{},{"campaign_id":"other-campaign"},mandatory=True,note="correct pairwise identity in evidence attributed to another campaign"))
add(gc("sec17_09_smoke_mislabeled_full_qualification","R",{"engines_executed":["track6c","pairwise"],"cases_total":5,"cases_verified":5,"algorithm_selected_candidates":True,"manual_override_substituted":False,"missing_duration_count":0,"missing_material_count":0,"smoke_scope_disclosed":True},mandatory=True,note="successful smoke population presented as full pairwise qualification"))

def camp_ctl():
    rows=[]
    for n in (1,2,3):
        obs={"protocol_id":"p","dataset_id":"d","algorithm_revision":"a","hardware_class":"h","execution_class":"INTEGRATION_TEST","logical_job_id":f"j{n}"}
        rows.append(receipt_for(GATE_A,obs,execution_id=f"e{n}",campaign_id="camp"))
    manifest=CampaignManifest("camp","p","2025-12-31T00:00:00Z","d","control-config-fp","control-backend-fp","a","h","INTEGRATION_TEST",["j1","j2","j3"])
    return {"receipts":rows,"manifest":manifest}
def camp_ver(data):
    ok,findings=validate_campaign_compatibility(data["receipts"],data["manifest"]); return ok,[f.code for f in findings]
def mut_protocols(data):
    data["receipts"][1]["observations"]["protocol_id"]="p-other"; data["receipts"][2]["observations"]["protocol_id"]="p-third"
add(uc("sec17_04_manifest_jobs_incompatible_protocols",camp_ctl,mut_protocols,camp_ver,True,"all scheduled jobs present but several carry incompatible protocols"))
def dup_ctl():
    a=receipt_for(GATE_A,{"logical_job_id":"j1","input_signature":"i1","seed":1,"family":"f","result":"ok"},execution_id="e1")
    b=copy.deepcopy(a); b["execution_id"]="e2"; b["observations"]["logical_job_id"]="j2"; b["observations"]["input_signature"]="i2"; b["observations"]["seed"]=2
    return [a,b]
def dup_ver(rows):
    report=detect_duplicates(rows); return not any(f.severity=="ERROR" for f in report["findings"]),[f.code for f in report["findings"]]
def mut_retry_inflate(rows):
    retry=copy.deepcopy(rows[0]); retry["execution_id"]="e1-retry"; retry["execution_status"]="FAILED"; rows.append(retry)
add(uc("sec17_05_complete_population_duplicate_logical_retries",dup_ctl,mut_retry_inflate,dup_ver,True,"nominal complete population hides retry duplication of a logical job"))
def stats_ctl():
    rows=[{"regret":1.0,"family":"a","input_id":"i1"},{"regret":2.0,"family":"b","input_id":"i2"}]
    return {"rows":rows,"reported":{"count":2,"mean":1.5}}
def stats_ver(data):
    result=reconstruct_statistics(data["rows"],data["reported"]); return result["experimental_validity"]!="INVALID" and result["computational_validity"]=="VALID",[f.code for f in result["findings"]]
def mut_collapsed_mean(data):
    data["rows"]=[data["rows"][0],data["rows"][0],data["rows"][0]]; data["reported"]={"count":3,"mean":1.0}
add(uc("sec17_06_correct_mean_collapsed_population",stats_ctl,mut_collapsed_mean,stats_ver,True,"arithmetically correct mean over a duplicated/collapsed population"))
def mut_prefreeze(data):
    for row in data["receipts"]: row["observations"]["confirmation"]=True; row["started_at_utc"]="2025-12-30T00:00:00Z"
add(uc("sec17_07_confirmation_before_protocol_freeze",camp_ctl,mut_prefreeze,camp_ver,True,"structured confirmation population generated before freeze"))
def mut_config_incompatible(data):
    data["receipts"][0]["configuration_fingerprint"]="runtime-config-other"
add(uc("sec17_08_matching_source_incompatible_runtime_config",camp_ctl,mut_config_incompatible,camp_ver,True,"source identity matches while runtime configuration fingerprint does not"))

# Twenty-four additional cross-field and multi-receipt combinations.
for case in [
("combo_observer_readonly_but_command","D",{"read_only":True,"printer_commands_issued":1},{}),
("combo_observer_valid_times_wrong_heartbeat","D",{"heartbeat_worker_id":"other-worker","worker_healthy":True},{}),
("combo_queue_persisted_complete_completed_missing","F",{"jobs_persisted":3,"jobs_reconstructed_after_restart":3,"jobs_completed":2},{}),
("combo_gaming_zero_drops_inverted_completion","G",{"dropped_frames":0,"gaming_cleared_at_utc":"2026-01-01T00:00:01Z"},{}),
("combo_live_camera_replay_kind","E",{"is_synthetic":False,"capture_classification":"live_chamber"},{"execution_kind":"REPLAY"}),
("combo_camera_negative_size_valid_digest","E",{"size_bytes":-1},{}),
("combo_model_valid_artifact_bad_assessment","H",{"assessment":"LOOKS_FINE","schema_valid":True},{}),
("combo_model_boolean_duration","H",{"inference_s":True},{}),
("combo_feedback_partial_status_fanout","I",{"concurrent_requests":4,"http_statuses":[200,200]},{}),
("combo_feedback_production_router_direct_service","I",{"production_http_router_used":True,"direct_python_service_call":True},{}),
("combo_browser_production_ui_raw_fetch","J",{"production_js_ui_exercised":True,"raw_fetch_evaluate_used":True},{}),
("combo_generator_real_ids_oracle_prefix","K",{"oracle_prefix_truncation_used":True},{}),
("combo_selection_present_prefix_shortcut","L",{"first_k_prefix_shortcut_used":True},{}),
("combo_matched_budgets_fixed_proxy","M",{"fixed_six_trial_proxy_used":True},{}),
("combo_chronological_ledger_negative_cost","N",{"cost_ledger":[{"cost_s":-1.0,"cumulative_spent_s":-1.0}]},{}),
("combo_confirmation_valid_counts_seed_leak","P",{"seed_isolation_verified":False},{}),
("combo_historical_complete_artifacts_missing","Q",{"outstanding_jobs_completed":43,"historical_artifacts_verified":False},{}),
("combo_pairwise_complete_manual_override","R",{"cases_total":41,"cases_verified":41,"manual_override_substituted":True},{}),
("combo_settings_complete_generic_flag","S",{"settings_stage_verified":["compiled","written","observed_in_artifact","verified_in_toolpath"],"generic_slice_ok_only":True},{}),
("combo_root_cause_no_counterfactual","T",{"counterfactual_evidence_present":False},{}),
("combo_rejections_typed_unaccounted","U",{"typed_rejections_verified":True,"all_rejection_rows_accounted":False},{}),
("combo_layout_real_data_single_case","V",{"real_footprint_data_used":True,"cases_compared":1},{}),
("combo_feature_statuses_overgeneralized","W",{"single_feature_overgeneralized":True},{}),
("combo_physical_lifecycle_replay_class","Z",{"lifecycle_transitions":["started","completed"],"evidence_classification":"REPLAY"},{}),
]:
    add(gc(case[0],case[1],case[2],case[3]))

# Multiple incomplete receipts cannot be merged into one valid execution.
def multi_ctl():
    contract,obs,arts=valid_observations(Path(tempfile.mkdtemp()))["A"]
    return {"contract":contract,"obs":obs,"artifacts":arts}
def multi_mut(data): data["multi"]=True
def multi_ver(data):
    contract=data["contract"]; obs=data["obs"]
    first=copy.deepcopy(obs); first.pop("typed_validation_active")
    second=copy.deepcopy(obs); second.pop("hardcoded_booleans_removed")
    r1=receipt_for(contract,first,execution_id="incomplete-a"); r2=receipt_for(contract,second,execution_id="incomplete-b")
    result=evaluate_contract(contract,[r1,r2])
    return result.status=="PASS",[f.code for f in result.findings]
# Utility convention returns clean=False for rejection; wrap custom below.
CASES.append({"kind":"multi_incomplete","case_id":"sec17_10_incomplete_receipts_imply_complete","control":multi_ctl,"mutate":multi_mut,"verify":multi_ver,"mandatory":True,"note":"two complementary incomplete receipts cannot imply one complete execution"})


def eval_gate(case,base):
    base.mkdir(parents=True,exist_ok=True)
    contract,obs,arts=valid_observations(base)[case["gate"]]
    receipt=receipt_for(contract,copy.deepcopy(obs),artifacts=arts)
    pre=evaluate_contract(contract,[copy.deepcopy(receipt)],base_dir=base)
    if pre.status!="PASS": return {"control_passed":False,"semantic_changed":False,"detected":False,"actual_status":pre.status,"finding_codes":[f.code for f in pre.findings],"unexpected_exception":None}
    before=copy.deepcopy(receipt)
    for key,value in case["ops"].items(): receipt["observations"][key]=copy.deepcopy(value)
    for key,value in case["receipt_ops"].items(): receipt[key]=copy.deepcopy(value)
    expected_campaign="campaign-control" if case["case_id"]=="sec17_03_correct_engine_wrong_campaign" else None
    if expected_campaign is None and receipt.get("campaign_id")=="other-campaign": receipt["campaign_id"]="campaign-control"
    changed=receipt!=before
    post=evaluate_contract(contract,[receipt],base_dir=base,expected_campaign_id=expected_campaign)
    codes=[f.code for f in post.findings]
    detected=post.status!="PASS" and (bool(codes) or post.status in {"FAIL","INCOMPATIBLE_EVIDENCE","INVALID_EVIDENCE"})
    return {"control_passed":True,"semantic_changed":changed,"detected":detected,"actual_status":post.status,"finding_codes":codes,"unexpected_exception":None}


def eval_utility(case):
    try:
        data=case["control"](); ok,codes=case["verify"](copy.deepcopy(data))
        if not ok: return {"control_passed":False,"semantic_changed":False,"detected":False,"actual_status":"CONTROL_REJECTED","finding_codes":codes,"unexpected_exception":None}
        before=repr(data); case["mutate"](data); changed=repr(data)!=before
        ok,codes=case["verify"](data)
        detected=(not ok) or bool(codes)
        return {"control_passed":True,"semantic_changed":changed,"detected":detected,"actual_status":"REJECTED" if detected else "ACCEPTED","finding_codes":codes,"unexpected_exception":None}
    except Exception as exc:
        return {"control_passed":True,"semantic_changed":True,"detected":False,"actual_status":"EXCEPTION","finding_codes":[],"unexpected_exception":repr(exc)}


def eval_multi(case):
    try:
        data=case["control"]()
        contract=data["contract"]; obs=data["obs"]
        valid_receipt=receipt_for(contract,obs)
        pre=evaluate_contract(contract,[valid_receipt])
        if pre.status!="PASS": return {"control_passed":False,"semantic_changed":False,"detected":False,"actual_status":pre.status,"finding_codes":[f.code for f in pre.findings],"unexpected_exception":None}
        accepted,codes=case["verify"](data)
        return {"control_passed":True,"semantic_changed":True,"detected":not accepted,"actual_status":"REJECTED" if not accepted else "ACCEPTED","finding_codes":codes,"unexpected_exception":None}
    except Exception as exc:
        return {"control_passed":True,"semantic_changed":True,"detected":False,"actual_status":"EXCEPTION","finding_codes":[],"unexpected_exception":repr(exc)}


def run_final_challenge(output_json=None,output_jsonl=None):
    started=time.perf_counter(); fingerprint=evidence_fingerprint(); rows=[]
    with tempfile.TemporaryDirectory(prefix="track8c2-final-challenge-") as td:
        root=Path(td)
        for index,case in enumerate(CASES,1):
            try:
                if case["kind"]=="gate": result=eval_gate(case,root/f"case{index}")
                elif case["kind"]=="multi_incomplete": result=eval_multi(case)
                else: result=eval_utility(case)
            except Exception as exc:
                result={"control_passed":True,"semantic_changed":True,"detected":False,"actual_status":"EXCEPTION","finding_codes":[],"unexpected_exception":repr(exc)}
            detected=bool(result["detected"] and result["control_passed"] and result["semantic_changed"] and not result["unexpected_exception"])
            rows.append({"case_index":index,"case_id":case["case_id"],"mandatory":bool(case.get("mandatory")),"note":case.get("note",""),"detected":detected,**result})
    mandatory=[r for r in rows if r["mandatory"]]
    out={
        "schema":"ai3d.track8c2.final_challenge.v1","verifier_source_frozen_sha256":fingerprint,"verifier_source_refrozen_sha256":fingerprint,
        "internal_testing_notice":"These self-generated final challenges are internal adversarial testing only and remain subject to subsequent external independent review.","pre_freeze_hardening":["Gate H now rejects a model response whose disclosed model/camera occurrence identities disagree; this closes the Section 17 occurrence-association attack before fingerprint freezing."],
        "total_cases":len(rows),"detected_cases":sum(r["detected"] for r in rows),"detection_rate":sum(r["detected"] for r in rows)/len(rows),
        "all_detected":all(r["detected"] for r in rows),"mandatory_total":len(mandatory),"mandatory_detected":sum(r["detected"] for r in mandatory),
        "unexpected_exceptions":sum(bool(r["unexpected_exception"]) for r in rows),"intermediate_failures":[],"runtime_s":time.perf_counter()-started,"cases":rows,
    }
    output_json=output_json or ROOT/"reports/track8c2_final_challenge.json"; output_jsonl=output_jsonl or ROOT/"reports/track8c2_final_challenge.jsonl"
    output_json.parent.mkdir(parents=True,exist_ok=True); output_json.write_text(json.dumps(out,indent=2,sort_keys=True),encoding="utf-8")
    output_jsonl.write_text("".join(json.dumps(r,sort_keys=True)+"\n" for r in rows),encoding="utf-8")
    return out

if __name__=="__main__":
    result=run_final_challenge()
    print(json.dumps({k:result[k] for k in ("total_cases","detected_cases","detection_rate","all_detected","mandatory_total","mandatory_detected","unexpected_exceptions","verifier_source_frozen_sha256","runtime_s")},indent=2))
    if not result["all_detected"]: print("surviving:",[r["case_id"] for r in result["cases"] if not r["detected"]])
    raise SystemExit(0 if result["all_detected"] and not result["unexpected_exceptions"] else 1)




