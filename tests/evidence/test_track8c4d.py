"""Track 8C.4D verification, discovery, policy, and cost regressions."""
from __future__ import annotations

import json
from pathlib import Path

from benchmarks.track8c4b.campaign import audit_smoke
from benchmarks.track8c4d.decisions import native_decision
from benchmarks.track8c4d.discovery import reconstruct_four_setting
from benchmarks.track8c4d.economics import net_seconds_saved, replay_order_invariant, standalone_cold_cost
from benchmarks.track8c4d.policy import execute_three_candidate, fourth_option_allowed, three_candidate_policy
from benchmarks.track8c4d.verify import verify_real_job, verify_smoke


def test_four_setting_discovery_matches_reviewed_traces():
    payload = reconstruct_four_setting()
    assert payload["usable_cases"] == 41
    assert payload["wins_by_archived_index"].get("0", 0) == 0
    assert payload["wins_by_archived_index"].get("3", 0) == 9
    assert payload["wins_by_archived_index"].get("10", 0) == 16
    assert payload["wins_by_archived_index"].get("15", 0) == 16
    assert payload["arm_match"]["PAIRWISE@8"] == 41
    assert payload["three_setting_ties_eight_trial"] == 25
    assert payload["fourth_setting_only_improvements"] == 16
    assert payload["additional_gross_seconds"] == 5095.0
    assert payload["saturn_v_additional_gross_seconds"] == 2847.0
    assert payload["findings"] == []


def test_legacy_campaign_audit_rejects_seven_rejected_copies():
    smoke = json.loads(Path("reports/track8c4b_smoke.json").read_text(encoding="utf-8"))
    rejected = next(job for job in smoke["jobs"] if (job.get("result") or {}).get("status") == "REJECTED")
    forged = {"jobs": [dict(rejected, verdict={"job_id": (rejected.get("case") or {}).get("id"), "passed": True}) for _ in range(7)]}
    assert verify_smoke(forged)["passed"] is False
    assert audit_smoke(forged)["passed"] is False


def test_shared_pla_archive_fails_identity_checks():
    smoke = json.loads(Path("reports/track8c4b_smoke.json").read_text(encoding="utf-8"))
    pla = next(job for job in smoke["jobs"] if job["case"]["id"].startswith("smoke_pla"))
    forged_jobs = []
    for job in smoke["jobs"]:
        row = json.loads(json.dumps(job))
        if (row.get("result") or {}).get("status") == "SUCCEEDED":
            row["result"]["artifact"] = pla["result"]["artifact"]
            row["result"]["artifact_sha256"] = pla["result"]["artifact_sha256"]
        forged_jobs.append(row)
    result = verify_smoke({"jobs": forged_jobs})
    assert result["passed"] is False
    joined = " ".join(result["findings"])
    assert "filament_mismatch" in joined or "cross_job_reuse" in joined or "missing_ironing" in joined or "missing_brim" in joined


def test_real_job_rejects_material_grams_and_checksum_mutations():
    smoke = json.loads(Path("reports/track8c4b_smoke.json").read_text(encoding="utf-8"))
    pla = next(job for job in smoke["jobs"] if job["case"]["id"].startswith("smoke_pla"))
    base = {
        "artifact": pla["result"]["artifact"],
        "artifact_sha256": pla["result"]["artifact_sha256"],
        "filament_g": pla["result"]["filament_g"],
        "duration_s": pla["result"]["duration_s"],
        "execution_id": "exec-test",
    }
    spec = {"material": "petg", "profile": "Generic PETG"}
    assert "filament_mismatch" in verify_real_job(base, spec)["findings"]
    grams = dict(base, filament_g=999)
    assert "filament_grams_mismatch" in verify_real_job(grams, {"material": "pla"})["findings"]
    missing = dict(base)
    missing.pop("artifact_sha256")
    assert "missing_checksum" in verify_real_job(missing, {"material": "pla"})["findings"]
    live = verify_real_job(base, {"material": "pla"})
    assert live["passed"] is True


def test_three_candidate_policy_caps_alternatives_and_locks():
    capped = three_candidate_policy("Gyroid", ("cubic", "grid", "honeycomb"))
    assert capped["candidates"] == ["gyroid", "cubic", "grid"]
    locked = three_candidate_policy("gyroid", locked_pattern="cubic")
    assert locked["reason"] == "lock_conflict"
    empty = three_candidate_policy("gyroid", ())
    assert empty["reason"] == "no_eligible_alternative"
    assert fourth_option_allowed({}) is False
    assert fourth_option_allowed({"allow_reduced_walls": True, "allow_coarser_layers": True}) is True


def test_native_selection_does_not_take_faster_vetoed_candidate():
    decision = execute_three_candidate({
        "gyroid": {"status": "SUCCEEDED", "duration_s": 100},
        "cubic": {"status": "SUCCEEDED", "duration_s": 80, "vetoed": True},
        "grid": {"status": "SUCCEEDED", "duration_s": 90},
    })
    assert decision["native_selected_pattern"] == "grid"
    assert decision["fastest_observed"]["pattern"] == "cubic"
    abstain = execute_three_candidate({
        "gyroid": {"status": "REJECTED", "duration_s": None},
        "cubic": {"status": "REJECTED", "duration_s": None},
        "grid": {"status": "REJECTED", "duration_s": None},
    })
    assert abstain["selection_status"] == "ABSTAINED"
    record = native_decision(
        requested_engine="PAIRWISE", executed_engine="PAIRWISE", native_selected_id=None,
        native_fingerprint=None, eligible=[], vetoes=[], abstained=True, stopping_reason="none",
        fallback_used=False, fastest_observed={"duration_s": 1},
    )
    assert record["granted_fastest_as_native"] is False
    assert record["native_selected"] is None


def test_standalone_cold_cost_invariance_and_shared_slice():
    table = {
        "A": [{"cost_key": "slice-1", "fresh_slice_s": 5.0}],
        "B": [{"cost_key": "slice-1", "fresh_slice_s": 5.0}],
    }
    assert standalone_cold_cost(table["A"])["standalone_cold_s"] == 5.0
    assert standalone_cold_cost(table["B"])["standalone_cold_s"] == 5.0
    order = replay_order_invariant(table, [["A", "B"], ["B", "A"], ["B", "A"]])
    assert order["invariant"] is True
    missing = standalone_cold_cost([{"cost_key": "x", "fresh_slice_s": None}])
    assert missing["unknown"] is True
    assert net_seconds_saved(100, 90, 2, 5) == 7
    assert net_seconds_saved(100, None, 2, 5) is None
