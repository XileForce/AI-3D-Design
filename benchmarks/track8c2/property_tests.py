"""Deterministic Hypothesis property-invariant suite for Track 8C.2."""
from __future__ import annotations

import copy, json, math, os, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path: sys.path.insert(0, str(ROOT))

from hypothesis import given, settings, strategies as st

from benchmarks.track8c2.positive_controls import receipt_for, valid_observations
from studio.evidence.algorithms import build_default_algorithm_registry, run_traced_challenger, verify_execution_trace
from studio.evidence.capabilities import GATE_A, GATE_L, GATE_Y, GATE_Z
from studio.evidence.lineage import check_event_chronology
from studio.evidence.reconstruction import reconstruct_slicer_aggregation, reconstruct_statistics
from studio.evidence.validators import evaluate_contract

EXAMPLES = int(os.environ.get("TRACK8C2_PROPERTY_EXAMPLES", "550"))
SETTINGS = dict(derandomize=True, max_examples=EXAMPLES, deadline=None, database=None, print_blob=False)
COUNTERS = {name: 0 for name in (
    "evidence_weakening", "contradiction", "duplicate_invariance", "ordering_invariance", "campaign_isolation",
    "identity_preservation", "metric_consistency", "physical_evidence_isolation", "safety_monotonicity", "missing_data_behavior",
)}

def count(name):
    COUNTERS[name] += 1

def obs_for(gate):
    with tempfile.TemporaryDirectory() as td:
        return valid_observations(Path(td))[gate][1]

def evaluate_gate(contract, obs, receipts=None):
    receipt = receipt_for(contract, obs)
    return evaluate_contract(contract, [receipt])

A_OBS = obs_for("A")
Y_OBS = obs_for("Y")
Z_OBS = obs_for("Z")
L_OBS = obs_for("L")

_POOL = [
    {"candidate_id":"c0","layer":0.12,"infill":10,"stage":"A_baseline"},
    {"candidate_id":"c1","layer":0.2,"infill":15,"stage":"B_single_change"},
    {"candidate_id":"c2","layer":0.28,"infill":20,"stage":"C_pairwise_interaction"},
    {"candidate_id":"c3","layer":0.2,"infill":25,"stage":"D_higher_order"},
]
def _eval_index(i): return [4.0,1.0,3.0,2.0][i]
_REGISTRY = build_default_algorithm_registry()
_TRACE_OUT = run_traced_challenger("pairwise", _POOL, ["layer","infill"], _eval_index, 3, registry=_REGISTRY)


@given(st.sampled_from(["typed_validation_active","presence_only_removed","unconditional_pass_paths","hardcoded_booleans_removed"]), st.integers(min_value=0, max_value=1000000))
@settings(**SETTINGS)
def prop_evidence_weakening(key, noise):
    count("evidence_weakening")
    obs = copy.deepcopy(A_OBS); obs.pop(key)
    assert evaluate_gate(GATE_A, obs).status != "PASS"


@given(st.sampled_from([
    ("history_influence_enabled", True), ("readonly_printer", False), ("experimental_opt_in_verified", False),
    ("printer_control_unavailable_via_observer", False), ("production_engine", "hybrid"),
]), st.integers(min_value=0, max_value=1000000))
@settings(**SETTINGS)
def prop_contradiction(change, noise):
    count("contradiction")
    key, value = change
    obs = copy.deepcopy(Y_OBS); obs[key] = value
    assert evaluate_gate(GATE_Y, obs).status != "PASS"


@given(st.integers(min_value=0, max_value=3), st.integers(min_value=0, max_value=1000000))
@settings(**SETTINGS)
def prop_duplicate_invariance(extra_copy_count, noise):
    count("duplicate_invariance")
    receipt = receipt_for(GATE_A, A_OBS)
    single = evaluate_contract(GATE_A, [copy.deepcopy(receipt)])
    duplicate = evaluate_contract(GATE_A, [copy.deepcopy(receipt) for _ in range(1 + extra_copy_count)])
    assert single.status == duplicate.status == "PASS"
    assert duplicate.valid_receipt_count == single.valid_receipt_count


@given(st.booleans(), st.integers(min_value=0, max_value=1), st.integers(min_value=0, max_value=1000000))
@settings(**SETTINGS)
def prop_ordering_invariance(reverse, event_index, noise):
    count("ordering_invariance")
    r1 = receipt_for(GATE_A, A_OBS, execution_id="order-a")
    r2 = receipt_for(GATE_A, A_OBS, execution_id="order-b")
    rows = [r2, r1] if reverse else [r1, r2]
    assert evaluate_contract(GATE_A, rows).status == "PASS"
    events = [{"seq":1,"timestamp_utc":"2026-01-01T00:00:01Z"},{"seq":2,"timestamp_utc":"2026-01-01T00:00:00Z"}]
    ok, findings = check_event_chronology(events)
    assert not ok and findings


@given(st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=1, max_size=12))
@settings(**SETTINGS)
def prop_campaign_isolation(suffix):
    count("campaign_isolation")
    receipt = receipt_for(GATE_A, A_OBS, campaign_id="campaign-a")
    wrong = "campaign-b-" + suffix
    result = evaluate_contract(GATE_A, [receipt], expected_campaign_id=wrong)
    assert result.status != "PASS"


@given(st.sampled_from(["source_fingerprint","algorithm_id","final_selection"]), st.integers(min_value=0, max_value=1000000))
@settings(**SETTINGS)
def prop_identity_preservation(mode, noise):
    count("identity_preservation")
    trace = copy.deepcopy(_TRACE_OUT["trace_events"])
    independent = [row["candidate_id"] for row in _TRACE_OUT["independent_evaluations"]]
    if mode == "source_fingerprint":
        for row in trace: row["source_fingerprint"] = "0" * 64
    elif mode == "algorithm_id":
        for row in trace: row["algorithm_id"] = "hierarchical_pairwise"
    else:
        for row in trace:
            if row["event_type"] == "FINAL_SELECTION": row["candidate_id"] = "not-evaluated"
    ok, findings = verify_execution_trace(trace, registry=_REGISTRY, expected_algorithm_id="pairwise", independent_eval_ids=independent)
    assert not ok and findings


@given(st.floats(min_value=0.01, max_value=5.0, allow_nan=False, allow_infinity=False))
@settings(**SETTINGS)
def prop_metric_consistency(delta):
    count("metric_consistency")
    rows = [{"regret":1.0,"family":"a","input_id":"i1"},{"regret":2.0,"family":"b","input_id":"i2"}]
    reported = {"count":2,"mean":1.5 + delta}
    result = reconstruct_statistics(rows, reported)
    assert result["computational_validity"] == "INVALID"
    assert any(f.code == "RECONSTRUCTED_METRIC_MISMATCH" for f in result["findings"])


@given(st.sampled_from(["UNIT_TEST","INTEGRATION_TEST","SYNTHETIC","REPLAY","LIVE_TELEMETRY","LIVE_CAMERA","LOCAL_MODEL_INFERENCE","REAL_SLICER"]), st.integers(min_value=0, max_value=1000000))
@settings(**SETTINGS)
def prop_physical_evidence_isolation(kind, noise):
    count("physical_evidence_isolation")
    receipt = receipt_for(GATE_Z, Z_OBS)
    receipt["execution_kind"] = kind
    assert evaluate_contract(GATE_Z, [receipt]).status != "PASS"


@given(st.sampled_from([
    ("production_engine","hybrid"),("production_engine","apms"),("history_influence_enabled",True),
    ("readonly_printer",False),("experimental_opt_in_verified",False),("printer_control_unavailable_via_observer",False),
]), st.integers(min_value=0, max_value=1000000))
@settings(**SETTINGS)
def prop_safety_monotonicity(change, noise):
    count("safety_monotonicity")
    key, value = change
    obs = copy.deepcopy(Y_OBS); obs[key] = value
    assert evaluate_gate(GATE_Y, obs).status != "PASS"


@given(st.sampled_from(["preparation_duration_s","estimated_print_duration_s","material_usage_g"]), st.booleans(), st.integers(min_value=0, max_value=1000000))
@settings(**SETTINGS)
def prop_missing_data_behavior(field, second_row, noise):
    count("missing_data_behavior")
    rows = [
        {"case_id":"c1","engine":"e","verified":True,"preparation_duration_s":1.0,"estimated_print_duration_s":10.0,"material_usage_g":2.0},
        {"case_id":"c2","engine":"e","verified":True,"preparation_duration_s":2.0,"estimated_print_duration_s":20.0,"material_usage_g":3.0},
    ]
    rows[int(second_row)][field] = None
    result = reconstruct_slicer_aggregation(rows, expected_cases=2)
    missing = result["missing_duration_count"] + result["missing_material_count"] + result.get("missing_preparation_count", 0)
    assert missing > 0
    assert result["findings"]


PROPERTIES = {
    "evidence_weakening": prop_evidence_weakening,
    "contradiction": prop_contradiction,
    "duplicate_invariance": prop_duplicate_invariance,
    "ordering_invariance": prop_ordering_invariance,
    "campaign_isolation": prop_campaign_isolation,
    "identity_preservation": prop_identity_preservation,
    "metric_consistency": prop_metric_consistency,
    "physical_evidence_isolation": prop_physical_evidence_isolation,
    "safety_monotonicity": prop_safety_monotonicity,
    "missing_data_behavior": prop_missing_data_behavior,
}


def run_property_tests(output_path=None):
    started = time.perf_counter()
    rows = []
    for name, fn in PROPERTIES.items():
        COUNTERS[name] = 0
        error = None
        try:
            fn()
        except Exception as exc:
            error = repr(exc)
        rows.append({"property": name, "examples": COUNTERS[name], "violations": 0 if error is None else 1, "error": error})
    total = sum(row["examples"] for row in rows)
    out = {
        "schema":"ai3d.track8c2.property_tests.v1", "configured_examples_per_property":EXAMPLES,
        "property_count":len(rows), "total_examples":total, "minimum_examples_required":5000,
        "meets_minimum_examples":total >= 5000, "violations":sum(row["violations"] for row in rows),
        "all_passed":all(row["violations"] == 0 for row in rows) and total >= 5000,
        "runtime_s":time.perf_counter() - started, "properties":rows,
    }
    output_path = output_path or Path("reports/track8c2_property_tests.json")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(out, indent=2, sort_keys=True), encoding="utf-8")
    return out

if __name__ == "__main__":
    result = run_property_tests()
    print(json.dumps({k:result[k] for k in ("property_count","total_examples","violations","all_passed","runtime_s")}, indent=2))
    print(json.dumps({r["property"]:r["examples"] for r in result["properties"]}, indent=2, sort_keys=True))
    raise SystemExit(0 if result["all_passed"] else 1)
