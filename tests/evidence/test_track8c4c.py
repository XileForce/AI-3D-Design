"""Track 8C.4C reconstruction, scanner, artifact, and smoke-audit regressions."""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

from benchmarks.track8c3.check_platform_compatibility import audit_source_for_interpreter_paths
from benchmarks.track8c4.inspect_3mf import gcode_has_positive_extrusion, inspect_sliced_3mf
from benchmarks.track8c4.independent_audit import audit_execution
from benchmarks.track8c4c.reconstruct import reconstruct
from benchmarks.track8c4c.smoke_audit import audit_smoke_report
from benchmarks.track8c4c.three_candidate import three_candidate_policy
from studio.optimizer.compiler import compile_configuration


def test_reconstruction_matches_reviewed_campaign_counts():
    payload = reconstruct()
    assert payload["cases"] == 43
    assert payload["logical_evaluations"] == 2602
    assert payload["evaluation_status"]["SUCCEEDED"] == 2493
    assert payload["evaluation_status"]["REJECTED"] == 108
    assert payload["evaluation_status"]["FAILED_SUBPROCESS"] == 1
    assert payload["cache_hits"] == 1779
    assert payload["uncached_evaluations"] == 823
    assert payload["paired_rows"] == 387
    assert payload["unavailable_paired_rows"] == 18
    assert payload["identical_budget8_settings"]["PAIRWISE@8"] == 41
    assert payload["pairwise_hierarchical_ordered_indices_agree"] == 43
    assert payload["pairwise_cache"]["hits"] == 70
    assert payload["hierarchical_cache"]["hits"] == 328
    assert payload["three_candidate_replay"]["usable_cases"] == 41
    assert payload["three_candidate_replay"]["pattern_wins"]["grid"] == 25
    assert payload["historical"]["eval_count_histogram"]["1"] == 39
    assert payload["historical"]["eval_count_histogram"]["0"] == 4


def test_scanner_ignores_inert_historical_command_and_flags_subprocess():
    inert = '"""ran .venv\\\\Scripts\\\\python.exe -m pytest"""\nCOMMAND = ".venv/Scripts/python.exe -m pytest"\n'
    assert audit_source_for_interpreter_paths(inert) == []
    bad = "import subprocess\nsubprocess.run(['.venv/Scripts/python.exe', '-m', 'pytest'])\n"
    findings = audit_source_for_interpreter_paths(bad, filename="bad.py")
    assert findings and findings[0]["line"] == 2
    joined = "import subprocess\nsubprocess.run(['.venv' + '/Scripts/python.exe'])\n"
    assert audit_source_for_interpreter_paths(joined)
    assigned = "import subprocess\nPYTHON = '.venv/Scripts/python.exe'\nsubprocess.run([PYTHON, '-V'])\n"
    assert audit_source_for_interpreter_paths(assigned)


def test_comment_g1_e_is_not_extrusion():
    parsed = gcode_has_positive_extrusion("; G1 X1 E10\nG1 X1\nG1 E-1\n")
    assert parsed["ok"] is False
    parsed_ok = gcode_has_positive_extrusion("M83\nG1 X1 E0.4\n")
    assert parsed_ok["ok"] is True


def test_json_named_3mf_does_not_qualify_real_backend(tmp_path: Path):
    artifact = tmp_path / "fake.3mf"
    artifact.write_text(json.dumps({"duration_s": 1, "filament_g": 1, "material": "pla", "candidate_id": "c", "engine_id": "e"}), encoding="utf-8")
    report = {
        "run_id": "t",
        "backend": "REAL_BAMBU_STUDIO",
        "jobs": [{
            "job_id": "j1",
            "status": "SUCCEEDED",
            "backend": "REAL_BAMBU_STUDIO",
            "artifact": str(artifact),
            "duration_s": 1,
            "filament_g": 1,
        }],
        "expected_jobs": 1,
    }
    result = audit_execution(report)
    assert result["qualification"] is False
    assert any("artifact_inspection_failed" in item or "real_artifact" in item or "qualification_denied" in item for item in result["findings"])


def test_zip_without_gcode_fails_cleanly(tmp_path: Path):
    artifact = tmp_path / "empty.3mf"
    with zipfile.ZipFile(artifact, "w") as archive:
        archive.writestr("readme.txt", "no gcode")
    inspection = inspect_sliced_3mf(artifact)
    assert inspection["ok"] is False
    assert inspection["reason"] == "missing_gcode"


def test_smoke_audit_rejects_duplicated_rejected_jobs():
    smoke = json.loads(Path("reports/track8c4b_smoke.json").read_text(encoding="utf-8"))
    rejected = next(job for job in smoke["jobs"] if (job.get("result") or {}).get("status") == "REJECTED")
    forged = {"jobs": [dict(rejected, verdict={"job_id": (rejected.get("case") or {}).get("id"), "passed": True}) for _ in range(7)]}
    result = audit_smoke_report(forged)
    assert result["passed"] is False


def test_compiler_preserves_stage_without_changing_fingerprint():
    baseline = {
        "material": "pla",
        "nozzle_mm": 0.4,
        "layer_height_mm": 0.2,
        "wall_loops": 3,
        "top_shell_layers": 5,
        "bottom_shell_layers": 4,
        "infill_density_pct": 15,
        "infill_pattern": "gyroid",
        "brim_type": "no_brim",
        "supports": True,
        "support_strategy": "normal",
    }
    plain = compile_configuration(baseline, {"infill_pattern": "cubic"})
    staged = compile_configuration(baseline, {"infill_pattern": "cubic", "stage": "C_pairwise_interaction"})
    assert staged["stage"] == "C_pairwise_interaction"
    assert plain["configuration_fingerprint"] == staged["configuration_fingerprint"]


def test_three_candidate_policy_honors_lock_and_dedup():
    locked = three_candidate_policy("gyroid", locked_pattern="gyroid")
    assert locked["skipped"] is True
    opened = three_candidate_policy("gyroid", ("cubic", "grid", "cubic"))
    assert opened["candidates"] == ["gyroid", "cubic", "grid"]
