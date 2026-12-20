"""Track 8C.4 harness fixture tests. No physical print is started."""
from __future__ import annotations

from benchmarks.track8c4.harness import run_fixture_fault_suite, run_mode
from benchmarks.track8c4.manifest import qualification_manifest
from benchmarks.track8c4.preflight import classify_backend


def test_manifest_enumerates_real_case_identifiers():
    manifest = qualification_manifest()
    assert manifest["smoke"]["count"] >= 5
    assert manifest["historical_engine_jobs"]["count"] >= 1
    assert manifest["comparable_manufacturing_cases"]["cases"][0]["case_id"]
    assert manifest["handle_regression_cases"]["count"] >= 1
    assert manifest["f1_rejection_cases"]["count"] >= 1


def test_real_backend_without_slicer_is_unavailable():
    deps = classify_backend("REAL_BAMBU_STUDIO")
    if not deps["bambu_studio_present"]:
        assert deps["classification"] == "DEPENDENCY_UNAVAILABLE"
        result = run_mode("Preflight", backend="REAL_BAMBU_STUDIO")
        assert result["status"] == "DEPENDENCY_UNAVAILABLE"
        smoke = run_mode("Smoke", backend="REAL_BAMBU_STUDIO")
        assert smoke["status"] == "DEPENDENCY_UNAVAILABLE"
        assert smoke.get("executed_real_slicer") is False


def test_simulated_smoke_executes_selection_and_artifacts():
    result = run_mode("Smoke", backend="SIMULATED")
    assert result["status"] == "COMPLETED"
    assert result["jobs"]
    succeeded = [job for job in result["jobs"] if job.get("status") == "SUCCEEDED"]
    assert succeeded
    assert succeeded[0]["duration_s"] is not None
    assert succeeded[0]["filament_g"] is not None
    assert succeeded[0]["selection"]["selected_candidate_id"]


def test_fault_suite_detects_injected_failures():
    faults = run_fixture_fault_suite()
    assert faults["wrong_material"]["raised"]
    assert faults["missing_profile"]["raised"]
    assert faults["failed_compilation"]["raised"]
    assert faults["incompatible_checkpoint"]["rejected"]
    assert faults["interrupted_campaign"]["resume_completed"]
