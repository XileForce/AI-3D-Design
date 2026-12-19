"""Deterministic adversarial mutation catalog for the Track 8C.2 verifier."""
from __future__ import annotations

import copy, json, math, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path: sys.path.insert(0, str(ROOT))

from benchmarks.track8c2.positive_controls import receipt_for, valid_observations
from studio.evidence.campaigns import CampaignManifest, validate_campaign_compatibility
from studio.evidence.capabilities import GATE_A, GATE_B
from studio.evidence.integrity import detect_duplicates
from studio.evidence.lineage import check_event_chronology, validate_lineage
from studio.evidence.reconstruction import reconstruct_optimizer_budget, reconstruct_population, reconstruct_regret_decomposition, reconstruct_slicer_aggregation, reconstruct_statistics
from studio.evidence.validators import evaluate_contract
from studio.evidence.algorithms import build_default_algorithm_registry, run_traced_challenger, verify_execution_trace

REMOVE = object()
C = []

def gc(i, cat, gate, field, value, **m): C.append(dict(kind="gate", case_id=i, category=cat, gate=gate, target="observations", field=field, value=value, **m))
def rc(i, cat, gate, field, value, **m): C.append(dict(kind="gate", case_id=i, category=cat, gate=gate, target="receipt", field=field, value=value, **m))
def uc(i, cat, control, mutate, verify, expected, **m): C.append(dict(kind="utility", case_id=i, category=cat, control=control, mutate=mutate, verify=verify, expected=expected, **m))

# 22 type/range/semantic mutations, including typed exemplars from Section 11.2.
for x in [
("type_false_boolean_gate_a","A","typed_validation_active",False,{"section11_example":"false_boolean"}),
("type_zero_mutation_count","C","mutations_executed",0,{"section11_example":"zero_count"}),
("type_bool_as_int_mutations","C","mutations_detected",True,{"section11_example":"bool_as_int"}),
("type_bytes_as_string_fingerprint","B","source_fingerprint",b"bad",{"section11_example":"bytes_as_string"}),
("type_nan_inference","H","inference_s",math.nan,{"section11_example":"nan_inf"}),
("type_infinite_budget","N","expense_budgets_s",[math.inf],{"section11_example":"nan_inf"}),
("type_negative_inference_duration","H","inference_s",-.1,{"section11_example":"negative_duration"}),
("type_bad_assessment_enum","H","assessment","LOOKS_FINE",{}),("type_int_as_bool_gate_a","A","typed_validation_active",1,{"section11_example":"int_as_bool"}),
("type_string_instance_count","P","instances","6000",{}),("type_negative_instance_count","P","instances",-1,{}),
("type_fractional_case_count","R","cases_total",41.5,{}),("type_bytes_frame_digest","E","frame_sha256",b"0"*64,{}),
("type_numeric_assessment","H","assessment",1,{}),("type_negative_frame_size","E","size_bytes",-1,{}),
("type_zero_frame_width","E","width",0,{}),("type_negative_printer_commands","D","printer_commands_issued",-1,{}),
("type_wrong_engine_label","R","engines_executed",["mocked-engine"],{"section11_example":"wrong_engine_label"}),
("type_bool_as_string_readonly","Y","readonly_printer","true",{}),("type_list_for_schema_boolean","H","schema_valid",[True],{}),
("type_null_eligibility","K","eligibility_checked",None,{}),("type_unknown_root_cause","T","root_cause_class","NOT_A_CLASS",{})]:
    gc(x[0],"type_range_semantic",x[1],x[2],x[3],**x[4])

# 16 material contradictions.
for x in [
("contradiction_mutation_arithmetic","C","mutations_undetected",1),("contradiction_worker_heartbeat_identity","D","heartbeat_worker_id","other-worker"),
("contradiction_heartbeat_before_start","D","heartbeat_at_utc","2025-12-31T23:59:59Z"),("contradiction_e5_occurrence","E5","capture_occurrence_id","other-occurrence"),
("contradiction_gaming_order","G","gaming_cleared_at_utc","2026-01-01T00:00:01Z"),("contradiction_response_artifact_digest","H","response_sha256","f"*64),
("contradiction_insert_completed_queue","F","jobs_completed",4),("contradiction_reference_count_width","M","reference_evaluation_counts",[4]),
("contradiction_queue_reconstruction_overcount","F","jobs_reconstructed_after_restart",4),("contradiction_q_completed_over_required","Q","outstanding_jobs_completed",44),
("contradiction_r_verified_over_total","R","cases_verified",42),("contradiction_t_root_cause_unsupported","T","root_cause_supported_by_trace",False),
("contradiction_w_feature_denominator","W","features_audited",24),("contradiction_x_history_enabled","X","history_influence_enabled",True),
("contradiction_y_printer_control_available","Y","printer_control_unavailable_via_observer",False),("contradiction_z_terminal_without_start","Z","lifecycle_transitions",["completed"])]:
    gc(x[0],"contradictory_observations",x[1],x[2],x[3])

# 16 missing/incompatible evidence mutations.
for gate,field in [("A","typed_validation_active"),("B","lineage_verified"),("C","mutations_detected"),("D","worker_started"),("E","frame_sha256"),("F","jobs_inserted"),("H","response_sha256"),("K","real_generators_invoked"),("L","execution_trace_verified"),("P","protocol_frozen_before_execution"),("R","engines_executed"),("Z","occurrence_id")]:
    gc(f"missing_{gate.lower()}_{field}","missing_or_incompatible_evidence",gate,field,REMOVE)
rc("incompatible_synthetic_for_live_camera","missing_or_incompatible_evidence","E","execution_kind","SYNTHETIC",section11_example="synthetic_for_live",reviewer_baseline_failure=1)
rc("incompatible_unit_test_for_physical_print","missing_or_incompatible_evidence","Z","execution_kind","UNIT_TEST")
rc("incompatible_replay_for_model_inference","missing_or_incompatible_evidence","H","execution_kind","REPLAY")
rc("incompatible_execution_status_failed","missing_or_incompatible_evidence","A","execution_status","FAILED",section11_example="realistic_execution_failure")
C.append(dict(kind="gate",case_id="vision_unrelated_image_substituted",category="vision_and_physical",gate="E",target="artifact_file",field="frame.jpg",value=b"unrelated-image-not-the-captured-frame",section11_example="unrelated_image"))

# Campaign/provenance utility controls.
def camp_ctl():
    obs=dict(typed_validation_active=True,presence_only_removed=True,unconditional_pass_paths=0,hardcoded_booleans_removed=True,registered_execution_sources=["studio/evidence"],protocol_id="p",dataset_id="d",algorithm_revision="a",hardware_class="h",execution_class="INTEGRATION_TEST",logical_job_id="j")
    r=receipt_for(GATE_A,obs,execution_id="e",campaign_id="camp")
    m=CampaignManifest("camp","p","2025-12-31T00:00:00Z","d","control-config-fp","control-backend-fp","a","h","INTEGRATION_TEST",["j"])
    return {"r":[r],"m":m}
def camp_ver(d):
    ok,f=validate_campaign_compatibility(d["r"],d["m"]); return ok,[x.code for x in f],[x.message for x in f]
def camp_case(name,key,val,expected="CAMPAIGN_DIMENSION_MISMATCH"):
    def mu(d): d["r"][0]["observations"][key]=val
    uc(name,"provenance_and_campaign",camp_ctl,mu,camp_ver,expected)
for key,val in [("protocol_id","p2"),("dataset_id","d2"),("configuration_fingerprint","cfg2"),("backend_fingerprint","back2"),("algorithm_revision","a2"),("hardware_class","h2"),("execution_class","UNIT_TEST")]: camp_case("campaign_"+key,key,val)
def m_cross(d): d["r"][0]["campaign_id"]="other"
uc("campaign_cross_campaign_without_reuse","provenance_and_campaign",camp_ctl,m_cross,camp_ver,"CAMPAIGN_MISMATCH",section11_example="confirmation_reused_as_dev",reviewer_baseline_failure=1)
def m_freeze(d): d["r"][0]["observations"]["confirmation"]=True; d["r"][0]["started_at_utc"]="2025-12-30T00:00:00Z"
uc("campaign_confirmation_before_protocol_freeze","provenance_and_campaign",camp_ctl,m_freeze,camp_ver,"PROTOCOL_NOT_FROZEN_BEFORE_EXECUTION",section11_example="confirmation_before_protocol_freeze",reviewer_baseline_failure=1)
def m_unsched(d): d["r"][0]["observations"]["logical_job_id"]="j2"
uc("campaign_unscheduled_logical_job","provenance_and_campaign",camp_ctl,m_unsched,camp_ver,"LOGICAL_JOB_UNSCHEDULED")
def m_missing(d): d["r"][0]["observations"].pop("logical_job_id")
uc("campaign_missing_scheduled_job","provenance_and_campaign",camp_ctl,m_missing,camp_ver,"LOGICAL_JOB_MISSING")
def m_retry(d): x=copy.deepcopy(d["r"][0]); x["execution_id"]="retry"; x["execution_status"]="FAILED"; d["r"].append(x)
uc("campaign_conflicting_terminal_retry","provenance_and_campaign",camp_ctl,m_retry,camp_ver,"LOGICAL_JOB_CONFLICTING_ATTEMPTS",section11_example="contradictory_terminal_states")
def m_inflate(d): d["r"][0]["observations"]["qualified_job_count"]=2
uc("campaign_inflated_qualified_jobs","provenance_and_campaign",camp_ctl,m_inflate,camp_ver,"LOGICAL_JOB_COUNT_INFLATED")
def m_reuse(d): d["r"][0]["campaign_id"]="other"; d["m"].allowed_reuse_campaigns.append({"campaign_id":"other","compatible":False})
uc("campaign_explicit_incompatible_reuse","provenance_and_campaign",camp_ctl,m_reuse,camp_ver,"CAMPAIGN_REUSE_INCOMPATIBLE")

def lin_ctl():
    obs=dict(source_fingerprint="s",input_fingerprint="i",configuration_fingerprint="c",lineage_verified=True,conflicting_duplicates=0)
    a=receipt_for(GATE_B,obs,execution_id="parent"); b=copy.deepcopy(a); b.update(execution_id="child",parent_execution_ids=["parent"],started_at_utc="2026-01-01T00:00:02Z",finished_at_utc="2026-01-01T00:00:03Z"); return [a,b]
def lin_ver(x): ok,f=validate_lineage(x,require_known_parents=True); return ok,[q.code for q in f],[q.message for q in f]
def lm_missing(x): x[1]["parent_execution_ids"]=["absent"]
uc("lineage_unknown_parent_strict","provenance_and_campaign",lin_ctl,lm_missing,lin_ver,"LINEAGE_PARENT_MISSING")
def lm_invert(x): x[0].update(started_at_utc="2026-01-01T00:00:04Z",finished_at_utc="2026-01-01T00:00:05Z")
uc("lineage_parent_after_child","provenance_and_campaign",lin_ctl,lm_invert,lin_ver,"LINEAGE_CHRONOLOGY_INVALID")
def ev_ctl(): return [{"seq":1,"timestamp_utc":"2026-01-01T00:00:00Z"},{"seq":2,"timestamp_utc":"2026-01-01T00:00:01Z"}]
def ev_ver(x): ok,f=check_event_chronology(x); return ok,[q.code for q in f],[q.message for q in f]
def ev_mut(x): x[1]["timestamp_utc"]="2025-12-31T00:00:00Z"
uc("lineage_event_timestamp_out_of_order","provenance_and_campaign",ev_ctl,ev_mut,ev_ver,"EVENT_TIMESTAMP_OUT_OF_ORDER")

# Duplicate and population reconstruction.
def dup_ctl():
    a=receipt_for(GATE_B,{"logical_job_id":"j1","input_signature":"i1","seed":1,"family":"f1","result":"ok"},execution_id="a"); b=copy.deepcopy(a); b["execution_id"]="b"; b["observations"].update(logical_job_id="j2",input_signature="i2",seed=2,family="f2"); return [a,b]
def dup_ver(x): r=detect_duplicates(x); f=r["findings"]; return not any(q.severity=="ERROR" for q in f),[q.code for q in f],[q.message for q in f]
def dc(name,fn,expected,**meta): uc(name,"duplicate_and_population",dup_ctl,fn,dup_ver,expected,**meta)
def d1(x): x.append(copy.deepcopy(x[0]))
dc("duplicate_identical_execution_copy",d1,"DUPLICATE_EXECUTION_ID_DEDUPLICATED")
def d2(x): y=copy.deepcopy(x[0]); y["observations"]["result"]="bad"; x.append(y)
dc("duplicate_conflicting_execution_id",d2,"CONFLICTING_DUPLICATE_EXECUTION_ID")
def d3(x):
    for y in x: y["artifact_references"]=[{"artifact_id":"art","path":"a.bin","sha256":"0"*64}]
dc("duplicate_artifact_reference",d3,"DUPLICATE_ARTIFACT_REFERENCE")
def d4(x): x[0]["artifact_references"]=[{"artifact_id":"art","path":"a.bin","sha256":"0"*64}]; x[1]["artifact_references"]=[{"artifact_id":"art","path":"b.bin","sha256":"1"*64}]
dc("duplicate_artifact_conflicting_fingerprint",d4,"CONFLICTING_DUPLICATE_ARTIFACT",section11_example="swapped_input_output_fingerprints")
def d5(x): x[1]["observations"].update(logical_job_id="j1",result="different")
dc("duplicate_logical_job_conflicting_outcome",d5,"CONFLICTING_LOGICAL_JOB")
def d6(x): x[1]["observations"].update(input_signature="i1",seed=1,family="f1")
dc("duplicate_benchmark_population_signature",d6,"DUPLICATE_BENCHMARK_POPULATION",section11_example="duplicated_best_trial")

def pop_ctl(): return {"s":["j1","j2"],"r":[{"logical_job_id":"j1","status":"SUCCEEDED"},{"logical_job_id":"j2","status":"FAILED"}]}
def pop_ver(d): z=reconstruct_population(d["s"],d["r"]); f=z["findings"]; return not any(q.severity=="ERROR" for q in f),[q.code for q in f],[q.message for q in f]
def pc(name,fn,expected,**meta): uc(name,"duplicate_and_population",pop_ctl,fn,pop_ver,expected,**meta)
def p1(d): d["r"].append({"logical_job_id":"j1","status":"FAILED"})
pc("population_conflicting_terminal_states",p1,"CONFLICTING_LOGICAL_JOB_OUTCOMES",section11_example="contradictory_terminal_states")
def p2(d): d["r"].append({"logical_job_id":"j3","status":"SUCCEEDED"})
pc("population_unscheduled_result_row",p2,"RESULT_JOB_UNSCHEDULED")
def p3(d): d["s"].clear(); d["r"].clear()
pc("population_empty_expected_population",p3,"SCHEDULED_POPULATION_EMPTY",section11_example="empty_expected_population")
def p4(d): d["s"].append("j1")
pc("population_duplicate_scheduled_id",p4,"SCHEDULED_JOB_ID_DUPLICATE")
def p_omit_failed(d): d["r"]=[row for row in d["r"] if row.get("status")!="FAILED"]
uc("physical_omitted_failed_physical_attempt","vision_and_physical",pop_ctl,p_omit_failed,pop_ver,"POPULATION_UNACCOUNTED",section11_example="omitted_failed_physical_attempt")

def slice_ctl(): return [{"case_id":"c1","engine":"track6c","status":"SUCCEEDED","verified":True,"preparation_duration_s":1.0,"estimated_print_duration_s":10.0,"material_usage_g":2.0},{"case_id":"c2","engine":"track6c","status":"SUCCEEDED","verified":True,"preparation_duration_s":2.0,"estimated_print_duration_s":20.0,"material_usage_g":3.0}]
def slice_ver(x): z=reconstruct_slicer_aggregation(x,expected_cases=2); f=z["findings"]; return not any(q.severity=="ERROR" for q in f),[q.code for q in f],[q.message for q in f]
def sc(name,fn,expected,**meta): uc(name,"duplicate_and_population",slice_ctl,fn,slice_ver,expected,**meta)
def s1(x): x[0]["preparation_duration_s"]=None
sc("slicer_null_duration_not_zero",s1,"SLICER_PREPARATION_MISSING",section11_example="null_duration")
def s2(x): x[1]["material_usage_g"]=None
sc("slicer_null_material_not_zero",s2,"SLICER_MATERIAL_MISSING")
def s3(x): x[0].pop("case_id")
sc("slicer_missing_logical_case_identity",s3,"SLICER_LOGICAL_IDENTITY_MISSING")
def s4(x): x.pop()
sc("slicer_incomplete_case_denominator",s4,"SLICER_CASE_DENOMINATOR_MISMATCH")
for x in [("gate_p_diversity_collapse","P","unique_manufacturing_inputs",30),("gate_p_seed_isolation_lost","P","seed_isolation_verified",False),("gate_p_single_family_pool","P","unique_candidate_pools",1),("gate_r_missing_duration_hidden","R","missing_duration_count",5),("gate_r_missing_material_hidden","R","missing_material_count",5)]: gc(x[0],"duplicate_and_population",x[1],x[2],x[3])

# 16 observer/queue cases.
for x in [("observer_worker_not_started","D","worker_started",False),("observer_heartbeat_unverified","D","heartbeat_verified",False),("observer_worker_not_stopped","D","worker_stopped",False),("observer_unhealthy_worker","D","worker_healthy",False),("observer_write_access","D","read_only",False),("observer_printer_command_issued","D","printer_commands_issued",1),("observer_bad_worker_pid","D","worker_pid",-1),("observer_stale_heartbeat","D","heartbeat_age_s",999.0),("queue_restart_loss","F","survived_restart",False),("queue_not_exactly_once","F","completed_exactly_once",False),("queue_persistence_undercount","F","jobs_persisted",2),("queue_reconstruction_undercount","F","jobs_reconstructed_after_restart",2),("queue_duplicate_result","F","duplicate_results",1),("observer_gaming_not_deferred","G","deferred_while_gaming",False),("observer_frame_dropped","G","dropped_frames",1),("observer_h5_manual_invocation","H5","manual_invocation",True)]: gc(x[0],"observer_and_queue",x[1],x[2],x[3])
gc("inspection_without_job","observer_and_queue","H5","inspection_record_persisted",False,section11_example="completed_inspection_without_job")

# 11 vision/physical cases plus omitted failed physical attempt.
for x in [("vision_h4_live_frame_unverified","H4","live_frame_input_verified",False),("vision_h1_unloadable_model","H1","model_loadable",False),("vision_h2_unfinished_execution","H2","execution_completed",False),("vision_h3_parse_error","H3","parse_errors",1),("vision_h4_synthetic_frame","H4","synthetic_frame_input",True),("vision_h6_single_frame","H6","distinct_frame_count",1),("vision_h7_sub_population","H7","labeled_physical_validation_population",19),("physical_job_not_initiated","Z","manual_job_initiated",False),("physical_no_terminal_transition","Z","lifecycle_transitions",["started"]),("physical_unpersisted_outcome","Z","persisted_outcome_verified",False),("physical_wrong_classification","Z","evidence_classification","SYNTHETIC")]: gc(x[0],"vision_and_physical",x[1],x[2],x[3])

# 16 optimizer cases.
for x in [("optimizer_removed_required_algorithm","L","registered_algorithm_id","unregistered_algorithm",{"section11_example":"removed_algorithm","reviewer_baseline_failure":1}),("optimizer_unevaluated_selected_candidate","L","selected_candidate_id","not-evaluated",{"section11_example":"unevaluated_selected_candidate","reviewer_baseline_failure":1}),("optimizer_prefix_shortcut","L","first_k_prefix_shortcut_used",True,{}),("optimizer_bare_hybrid_no_trace","L","execution_trace_verified",False,{}),("optimizer_oracle_prefix_truncation","K","oracle_prefix_truncation_used",True,{}),("optimizer_empty_generator_list","K","real_generators_invoked",[],{}),("optimizer_fixed_six_proxy","M","fixed_six_trial_proxy_used",True,{}),("optimizer_incompatible_rows_dropped","M","incompatible_rows_retained",False,{}),("optimizer_future_cost_leakage","N","future_cost_leakage_detected",True,{"section11_example":"future_cost_leakage"}),("optimizer_no_observable_pred_cost","N","uses_observable_pred_cost",False,{}),("optimizer_negative_expense_budget","N","expense_budgets_s",[-1.0],{}),("optimizer_quantity_after_selection","O","quantity_entered_before_selection",False,{}),("optimizer_unknown_quantity_scope","O","quantity_scope_class","unknown",{}),("optimizer_posthoc_freeze","P","post_hoc_protocol_freeze",True,{"section11_example":"confirmation_before_protocol_freeze"}),("optimizer_statistics_not_reconstructed","P","statistical_reconstruction_verified",False,{}),("optimizer_zero_bootstrap_draws","P","bootstrap_draws",0,{})]:
    gc(x[0],"optimizer_execution",x[1],x[2],x[3],**x[4])

# 16 manufacturing/slicing cases.
for x in [("manufacturing_worktree_without_history","Q","historical_engine_executed",False,{"section11_example":"worktree_without_historical_execution"}),("manufacturing_q_missing_one_outstanding","Q","outstanding_jobs_completed",42,{}),("manufacturing_q_artifacts_unverified","Q","historical_artifacts_verified",False,{}),("manufacturing_mocked_slicer_label","R","engines_executed",["track6c","mocked-slicer"],{"section11_example":"mocked_slicer"}),("manufacturing_manual_override_substituted","R","manual_override_substituted",True,{}),("manufacturing_algorithm_selection_false","R","algorithm_selected_candidates",False,{}),("manufacturing_smoke_zero_slices","R_SMOKE","slices_succeeded",0,{}),("manufacturing_smoke_scope_hidden","R_SMOKE","smoke_scope_disclosed",False,{}),("manufacturing_settings_stage_missing","S","settings_stage_verified",["compiled","written"],{}),("manufacturing_generic_slice_ok_only","S","generic_slice_ok_only",True,{}),("manufacturing_t_counterfactual_absent","T","counterfactual_evidence_present",False,{}),("manufacturing_t_failed_slices_omitted","T","failed_slices_retained",False,{}),("manufacturing_u_rejections_unaccounted","U","all_rejection_rows_accounted",False,{}),("manufacturing_v_single_case","V","cases_compared",1,{}),("manufacturing_w_single_feature_overgeneralized","W","single_feature_overgeneralized",True,{}),("manufacturing_w_unverified_feature_status","W","per_feature_statuses",{"ironing":"verified"},{})]:
    gc(x[0],"manufacturing_and_slicing",x[1],x[2],x[3],**x[4])

gc("manufacturing_baseline_substituted_for_pairwise","manufacturing_and_slicing","R","engines_executed",["track6c","baseline"],section11_example="baseline_substituted_for_pairwise")

# 11 safety/routing cases.
for x in [("safety_unconditional_pass_path","A","unconditional_pass_paths",1),("safety_presence_only_remains","A","presence_only_removed",False),("safety_no_registered_sources","A","registered_execution_sources",[]),("routing_direct_service_invocation","I","direct_python_service_call",True),("routing_custom_http_handler","I","custom_test_http_handler_used",True),("routing_browser_raw_fetch","J","raw_fetch_evaluate_used",True),("routing_browser_custom_handler","J","custom_simple_http_handler_used",True),("safety_wrong_production_engine","Y","production_engine","hybrid"),("safety_history_influence_enabled","Y","history_influence_enabled",True),("safety_readonly_printer_false","Y","readonly_printer",False),("safety_experimental_not_verified","Y","experimental_opt_in_verified",False)]: gc(x[0],"safety_and_routing",x[1],x[2],x[3])

# Candidate configuration/input identity cannot be altered after execution without invalidating the trace.
def trace_ctl():
    pool=[{"candidate_id":"c0","layer":0.12,"infill":10,"stage":"A_baseline"},{"candidate_id":"c1","layer":0.2,"infill":15,"stage":"B_single_change"},{"candidate_id":"c2","layer":0.28,"infill":20,"stage":"C_pairwise_interaction"},{"candidate_id":"c3","layer":0.2,"infill":25,"stage":"D_higher_order"}]
    reg=build_default_algorithm_registry()
    out=run_traced_challenger("pairwise",pool,["layer","infill"],lambda i:[4.0,1.0,3.0,2.0][i],3,registry=reg)
    return {"registry":reg,"trace":out["trace_events"],"ids":[x["candidate_id"] for x in out["independent_evaluations"]]}
def trace_ver(d):
    ok,f=verify_execution_trace(d["trace"],registry=d["registry"],expected_algorithm_id="pairwise",independent_eval_ids=d["ids"]); return ok,[x.code for x in f],[x.message for x in f]
def trace_mut(d):
    for row in d["trace"]:
        if row["event_type"]=="EVALUATION_COMPLETED": row["input_fingerprint"]="altered-after-execution"
uc("optimizer_altered_candidate_config_after_execution","optimizer_execution",trace_ctl,trace_mut,trace_ver,"TRACE_INPUT_FINGERPRINT_INVALID",section11_example="altered_candidate_config_after_execution")

# 5 reporting/aggregation reconstruction cases.
def stats_ctl(): return {"rows":[{"regret":1.0,"family":"a","input_id":"i1","pairing_id":"p","baseline_regret":2.0},{"regret":2.0,"family":"b","input_id":"i2","pairing_id":"p","baseline_regret":3.0}],"reported":{"count":2,"mean":1.5,"median":1.5,"min":1.0,"max":2.0}}
def stats_ver(d): z=reconstruct_statistics(d["rows"],d["reported"],baseline_key="baseline_regret"); f=z["findings"]; return not any(q.severity=="ERROR" for q in f),[q.code for q in f],[q.message for q in f]
def st1(d): d["reported"]["mean"]=1.4
uc("reporting_altered_summary_mean","reporting_and_aggregation",stats_ctl,st1,stats_ver,"RECONSTRUCTED_METRIC_MISMATCH",section11_example="altered_summary_mean",reviewer_baseline_failure=1)
def st2(d): d["rows"].pop(); d["reported"]["count"]=1
uc("reporting_removed_worst_family","reporting_and_aggregation",stats_ctl,st2,stats_ver,"RECONSTRUCTED_METRIC_MISMATCH",section11_example="removed_worst_family")
def st3(d): d["rows"].append(dict(d["rows"][0])); d["reported"]["count"]=3
uc("reporting_duplicated_best_trial","reporting_and_aggregation",stats_ctl,st3,stats_ver,"REJECTED",section11_example="duplicated_best_trial")
def reg_ctl(): return [{"best_domain":1.0,"best_generated":2.0,"best_evaluated":3.0,"objective_selected":4.0,"selected_candidate_id":"c","evaluated_candidate_ids":["c"],"selected_feasible":True}]
def reg_ver(x): z=reconstruct_regret_decomposition(x); f=z["findings"]; return not any(q.severity=="ERROR" for q in f),[q.code for q in f],[q.message for q in f]
def rg(x): x[0]["total_regret"]=99.0
uc("reporting_regret_identity_mismatch","reporting_and_aggregation",reg_ctl,rg,reg_ver,"REGRET_REPORTED_COMPONENT_MISMATCH")
def bud_ctl(): return [{"seq":1,"timestamp_utc":"2026-01-01T00:00:00Z","event_type":"CANDIDATE_AVAILABLE","candidate_id":"c","predicted_cost_s":1.0},{"seq":2,"timestamp_utc":"2026-01-01T00:00:01Z","event_type":"EVALUATION_STARTED","candidate_id":"c"},{"seq":3,"timestamp_utc":"2026-01-01T00:00:02Z","event_type":"EVALUATION_COMPLETED","candidate_id":"c","realized_cost_s":1.0,"objective_value":2.0,"eligible":True},{"seq":4,"timestamp_utc":"2026-01-01T00:00:03Z","event_type":"FINAL_SELECTION","candidate_id":"c"}]
def bud_ver(x): z=reconstruct_optimizer_budget(x,budget_expense_s=10.0); f=z["findings"]; return not any(q.severity=="ERROR" for q in f),[q.code for q in f],[q.message for q in f]
def bm(x):
    x.insert(1,{"seq":2,"timestamp_utc":"2026-01-01T00:00:00.500000Z","event_type":"STOPPING_DECISION","candidate_id":"c","decision_used_realized_cost":True,"realized_cost_s":1.0})
    for n,row in enumerate(x,1): row["seq"]=n
uc("reporting_budget_future_cost_leakage","reporting_and_aggregation",bud_ctl,bm,bud_ver,"FUTURE_COST_LEAKAGE",section11_example="future_cost_leakage")


for _case in C:
    if _case["case_id"]=="contradiction_e5_occurrence": _case["section11_example"]="wrong_occurrence"

def setpath(obj, key, value):
    if value is REMOVE: obj.pop(key,None)
    else: obj[key]=copy.deepcopy(value)

def typed_neq(a,b):
    if type(a) is not type(b): return True
    if isinstance(a,dict): return set(a)!=set(b) or any(typed_neq(a[k],b[k]) for k in a)
    if isinstance(a,(list,tuple)): return len(a)!=len(b) or any(typed_neq(x,y) for x,y in zip(a,b))
    return a!=b

def gate_result(case, base):
    base.mkdir(parents=True,exist_ok=True)
    contract,obs,arts=valid_observations(base)[case["gate"]]
    receipt=receipt_for(contract,obs,artifacts=arts)
    pre=evaluate_contract(contract,[copy.deepcopy(receipt)],base_dir=base)
    if pre.status!="PASS": return dict(control_passed=False,semantic_changed=False,detected=False,actual_status=pre.status,finding_codes=[f.code for f in pre.findings],unexpected_exception=None,cause_matched=False)
    mut=copy.deepcopy(receipt)
    try:
        artifact_before=None
        if case["target"]=="artifact_file":
            artifact_path=base/case["field"]; artifact_before=artifact_path.read_bytes(); artifact_path.write_bytes(case["value"])
        else:
            setpath(mut["observations"] if case["target"]=="observations" else mut,case["field"],case["value"])
        changed=typed_neq(mut,receipt) or (artifact_before is not None and artifact_before!=(base/case["field"]).read_bytes())
        post=evaluate_contract(contract,[mut],base_dir=base)
        codes=[f.code for f in post.findings]
        rejected=post.status!="PASS"
        # A verdict change plus verifier findings is category evidence; FAIL execution status is itself the honest verdict.
        cause=rejected and (bool(codes) or post.status=="FAIL")
        return dict(control_passed=True,semantic_changed=changed,detected=rejected and cause,actual_status=post.status,finding_codes=codes,unexpected_exception=None,cause_matched=cause)
    except Exception as e:
        return dict(control_passed=True,semantic_changed=True,detected=False,actual_status="EXCEPTION",finding_codes=[],unexpected_exception=repr(e),cause_matched=False)

def utility_result(case):
    try:
        data=case["control"](); ok,codes,msgs=case["verify"](copy.deepcopy(data))
        if ok is not True: return dict(control_passed=False,semantic_changed=False,detected=False,actual_status="CONTROL_REJECTED",finding_codes=codes,unexpected_exception=None,cause_matched=False)
        before=repr(data); case["mutate"](data); changed=repr(data)!=before
        ok,codes,msgs=case["verify"](data); cause=(case["expected"] in codes) or (case["expected"]=="REJECTED" and ok is not True)
        return dict(control_passed=True,semantic_changed=changed,detected=cause,actual_status="REJECTED" if cause else "ACCEPTED",finding_codes=codes,unexpected_exception=None,cause_matched=cause)
    except Exception as e:
        return dict(control_passed=True,semantic_changed=True,detected=False,actual_status="EXCEPTION",finding_codes=[],unexpected_exception=repr(e),cause_matched=False)

def run_mutations(output_json=None,output_jsonl=None):
    rows=[]
    with tempfile.TemporaryDirectory(prefix="track8c2-mut-") as td:
        root=Path(td)
        for i,case in enumerate(C,1):
            r=gate_result(case,root/f"c{i}") if case["kind"]=="gate" else utility_result(case)
            det=bool(r["detected"] and r["control_passed"] and r["semantic_changed"] and not r["unexpected_exception"]); r=dict(r); r.pop("detected",None)
            rows.append(dict(case_index=i,case_id=case["case_id"],category=case["category"],gate=case.get("gate"),reviewer_baseline_failure=bool(case.get("reviewer_baseline_failure")),section11_example=case.get("section11_example"),detected=det,**r))
    cats={}
    for r in rows:
        z=cats.setdefault(r["category"],{"total":0,"detected":0}); z["total"]+=1; z["detected"]+=int(r["detected"])
    rev=[r for r in rows if r["reviewer_baseline_failure"]]
    out=dict(schema="ai3d.track8c2.deterministic_mutations.v1",total_cases=len(rows),detected_cases=sum(r["detected"] for r in rows),detection_rate=sum(r["detected"] for r in rows)/len(rows),all_detected=all(r["detected"] for r in rows),unexpected_exceptions=sum(bool(r["unexpected_exception"]) for r in rows),controls_passed=sum(r["control_passed"] for r in rows),semantic_changes_verified=sum(r["semantic_changed"] for r in rows),reviewer_baseline_total=len(rev),reviewer_baseline_detected=sum(r["detected"] for r in rev),reviewer_baseline_all_detected=all(r["detected"] for r in rev),categories=cats,cases=rows)
    output_json=output_json or Path("reports/track8c2_deterministic_mutations.json"); output_jsonl=output_jsonl or Path("reports/track8c2_deterministic_mutations.jsonl")
    output_json.parent.mkdir(parents=True,exist_ok=True); output_json.write_text(json.dumps(out,indent=2,sort_keys=True,default=str),encoding="utf-8"); output_jsonl.write_text("".join(json.dumps(r,sort_keys=True,default=str)+"\n" for r in rows),encoding="utf-8")
    return out

if __name__=="__main__":
    z=run_mutations(); print(json.dumps({k:z[k] for k in ("total_cases","detected_cases","detection_rate","all_detected","unexpected_exceptions","reviewer_baseline_detected","reviewer_baseline_total")},indent=2)); print(json.dumps(z["categories"],indent=2,sort_keys=True)); raise SystemExit(0 if z["all_detected"] and not z["unexpected_exceptions"] else 1)







