"""Track 8C.4D verification, discovery, policy, and cost regressions."""
from __future__ import annotations

import json
from pathlib import Path

from benchmarks.track8c4.manifest import qualification_manifest
from benchmarks.track8c4b.campaign import audit_smoke
from benchmarks.track8c4d.decisions import native_decision
from benchmarks.track8c4d.discovery import reconstruct_four_setting
from benchmarks.track8c4d.economics import net_seconds_saved, replay_order_invariant, standalone_cold_cost
from benchmarks.track8c4d.policy import execute_three_candidate, fourth_option_allowed, three_candidate_policy
from benchmarks.track8c4d.verify import verify_pilot_audit, verify_real_job, verify_smoke
from tests.evidence.synth_3mf import write_synth_3mf

SMOKE_SPECS = {
    "smoke_pla:pla:track6c": {"filament": "Bambu PLA Basic @BBL H2D", "grams": 12.4, "duration_s": 1800.0},
    "smoke_generic_petg:petg:track6c": {"filament": "Generic PETG @BBL H2D", "grams": 14.1, "duration_s": 2100.0},
    "smoke_support:pla:track6c": {"filament": "Bambu PLA Basic @BBL H2D", "grams": 18.0, "duration_s": 2400.0, "support": True},
    "smoke_ironing:pla:track6c": {"filament": "Bambu PLA Basic @BBL H2D", "grams": 13.2, "duration_s": 1950.0, "ironing": "top"},
    "smoke_brim:pla:track6c": {"filament": "Bambu PLA Basic @BBL H2D", "grams": 13.8, "duration_s": 1880.0, "brim": "outer_only"},
}


def _job(case_id: str, result: dict) -> dict:
    return {"case": {"id": case_id}, "result": result, "verdict": {"passed": True}}


def build_synthetic_smoke(root: Path) -> dict:
    jobs = []
    for case in qualification_manifest()["smoke"]["cases"]:
        case_id = case["id"]
        if case_id.startswith("smoke_strict"):
            jobs.append(_job(case_id, {
                "status": "REJECTED",
                "detail": "strict_support_free geometry review required: floating_region",
            }))
            continue
        if case_id.startswith("smoke_variant_mismatch"):
            jobs.append(_job(case_id, {
                "status": "REJECTED",
                "detail": "requested filament was not replaced",
            }))
            continue
        spec = SMOKE_SPECS[case_id]
        path = root / f"{case_id.replace(':', '_')}.3mf"
        digest = write_synth_3mf(
            path,
            filament=spec["filament"],
            grams=spec["grams"],
            duration_s=spec["duration_s"],
            ironing=spec.get("ironing", "no ironing"),
            brim=spec.get("brim", "no_brim"),
            support=bool(spec.get("support")),
        )
        jobs.append(_job(case_id, {
            "status": "SUCCEEDED",
            "artifact": str(path),
            "artifact_sha256": digest,
            "filament_g": spec["grams"],
            "duration_s": spec["duration_s"],
        }))
    return {"jobs": jobs, "synthetic": True, "evidence_class": "SYNTHETIC"}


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


def test_synthetic_smoke_control_passes_before_mutations(tmp_path: Path):
    smoke = build_synthetic_smoke(tmp_path / "archives")
    result = verify_smoke(smoke)
    assert result["passed"] is True, result["findings"]
    assert len(smoke["jobs"]) == 7
    rejected = [job for job in smoke["jobs"] if job["result"]["status"] == "REJECTED"]
    assert len(rejected) == 2


def test_legacy_campaign_audit_rejects_seven_rejected_copies(tmp_path: Path):
    smoke = build_synthetic_smoke(tmp_path / "archives")
    rejected = next(job for job in smoke["jobs"] if job["result"]["status"] == "REJECTED")
    forged = {"jobs": [dict(rejected, verdict={"job_id": rejected["case"]["id"], "passed": True}) for _ in range(7)]}
    assert verify_smoke(forged)["passed"] is False
    audited = audit_smoke(forged, report_root=tmp_path / "reports")
    assert audited["passed"] is False
    assert (tmp_path / "reports" / "track8c4d_smoke_audit.json").is_file()


def test_shared_pla_archive_fails_identity_checks(tmp_path: Path):
    smoke = build_synthetic_smoke(tmp_path / "archives")
    pla = next(job for job in smoke["jobs"] if job["case"]["id"].startswith("smoke_pla"))
    forged_jobs = []
    for job in smoke["jobs"]:
        row = json.loads(json.dumps(job))
        if row["result"].get("status") == "SUCCEEDED":
            row["result"]["artifact"] = pla["result"]["artifact"]
            row["result"]["artifact_sha256"] = pla["result"]["artifact_sha256"]
        forged_jobs.append(row)
    result = verify_smoke({"jobs": forged_jobs})
    assert result["passed"] is False
    joined = " ".join(result["findings"])
    assert "filament_mismatch" in joined or "cross_job_reuse" in joined or "missing_ironing" in joined or "missing_brim" in joined


def test_real_job_rejects_material_grams_checksum_and_placeholder_execution(tmp_path: Path):
    path = tmp_path / "pla.3mf"
    digest = write_synth_3mf(path, filament="Bambu PLA Basic @BBL H2D", grams=12.4, duration_s=1800.0)
    base = {
        "artifact": str(path),
        "artifact_sha256": digest,
        "filament_g": 12.4,
        "duration_s": 1800.0,
        "execution_id": "exec-test",
    }
    content = verify_real_job(base, {"material": "pla"}, live=False)
    assert content["passed"] is True, content["findings"]
    assert "filament_mismatch" in verify_real_job(base, {"material": "petg", "profile": "Generic PETG"}, live=False)["findings"]
    grams = dict(base, filament_g=999)
    assert "filament_grams_mismatch" in verify_real_job(grams, {"material": "pla"}, live=False)["findings"]
    missing = dict(base)
    missing.pop("artifact_sha256")
    assert "missing_checksum" in verify_real_job(missing, {"material": "pla"}, live=False)["findings"]
    omitted = dict(base)
    omitted.pop("filament_g")
    omitted.pop("duration_s")
    live_placeholder = verify_real_job(omitted, {"material": "pla"}, live=True)
    assert live_placeholder["passed"] is False
    assert "missing_grams" in live_placeholder["findings"] or "missing_duration" in live_placeholder["findings"]
    assert "unverified_execution" in live_placeholder["findings"]
    live_ok = verify_real_job(base, {
        "material": "pla",
        "profile": "Bambu PLA Basic",
        "execution": {
            "execution_id": "exec-test",
            "artifact_sha256": digest,
            "profile": "Bambu PLA Basic",
            "filament_g": 12.4,
            "duration_s": 1800.0,
            "evidence_class": "REAL_SLICER",
            "backend": "REAL_BAMBU_STUDIO",
            "run_id": "control-run",
            "configuration_fingerprint": "cfg-test",
            "toolpath_verified": True,
        },
    }, live=True)
    assert live_ok["content_passed"] is True
    assert live_ok["live_credit"] is False
    caller_flag = verify_real_job(base, {
        "material": "pla",
        "execution": {"execution_id": "exec-test", "artifact_sha256": digest, "verified": True},
    }, live=True)
    assert caller_flag["live_credit"] is False


def test_deleted_archive_is_rejected(tmp_path: Path):
    smoke = build_synthetic_smoke(tmp_path / "archives")
    pla = next(job for job in smoke["jobs"] if job["case"]["id"].startswith("smoke_pla"))
    Path(pla["result"]["artifact"]).unlink()
    result = verify_smoke(smoke)
    assert result["passed"] is False
    assert any("missing_3mf" in item for item in result["findings"])


def test_empty_completed_pilot_audit_fails():
    result = verify_pilot_audit({"status": "COMPLETED", "cases": []}, {"run_id": "x", "frozen": True})
    assert result["passed"] is False
    assert "empty_cases" in result["findings"] or "missing_plan_run_id" in result["findings"]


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


def test_index_zero_is_a_valid_selection():
    decision = execute_three_candidate({
        "gyroid": {"status": "SUCCEEDED", "duration_s": 70, "index": 0},
        "cubic": {"status": "SUCCEEDED", "duration_s": 80},
        "grid": {"status": "SUCCEEDED", "duration_s": 90},
    })
    assert decision["native_selected_pattern"] == "gyroid"
    assert decision["selected"]["index"] == 0


def test_brief_permissions_block_reduced_walls_and_coarser_layers():
    decision = execute_three_candidate(
        {
            "gyroid": {"status": "SUCCEEDED", "duration_s": 100, "wall_loops": 3, "layer_height_mm": 0.20},
            "cubic": {"status": "SUCCEEDED", "duration_s": 80, "wall_loops": 2, "layer_height_mm": 0.24},
            "grid": {"status": "SUCCEEDED", "duration_s": 90, "wall_loops": 3, "layer_height_mm": 0.20},
        },
        brief={"allow_reduced_walls": False, "allow_coarser_layers": False},
    )
    assert decision["native_selected_pattern"] == "grid"
    assert any(row.get("pattern") == "cubic" and row.get("vetoed") for row in decision["evaluations"])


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
    partial = standalone_cold_cost([
        {"cost_key": "known", "fresh_slice_s": 4.0},
        {"cost_key": "unknown", "fresh_slice_s": None},
    ])
    assert partial["unknown"] is True
    assert partial.get("known_partial_s") == 4.0
