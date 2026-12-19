"""Permanent regression suite for the Track 8C.2 final independent challenge batch."""

from benchmarks.track8c2.final_challenge import run_final_challenge


def test_final_challenge_all_cases_detected(tmp_path):
    result = run_final_challenge(tmp_path / "final_challenge.json", tmp_path / "final_challenge.jsonl")
    assert result["total_cases"] >= 32
    assert result["detected_cases"] == result["total_cases"]
    assert result["detection_rate"] == 1.0
    assert result["all_detected"] is True
    assert result["mandatory_total"] == 10
    assert result["mandatory_detected"] == 10
    assert result["unexpected_exceptions"] == 0
    assert len(result["verifier_source_frozen_sha256"]) == 64
    int(result["verifier_source_frozen_sha256"], 16)
    assert result["internal_testing_notice"]
