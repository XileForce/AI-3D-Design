import copy

from studio.evidence.capabilities import (
    GATE_H, GATE_H1, GATE_H2, GATE_H3, GATE_H4, GATE_H5, GATE_H6, GATE_H7,
)
from studio.evidence.validators import evaluate_contract
from tests.evidence.helpers import artifact_file, receipt_for


def evaluate(contract, observations, tmp_path=None, **kwargs):
    artifacts = kwargs.pop("artifacts", [])
    return evaluate_contract(contract, [receipt_for(contract, observations, artifacts=artifacts, **kwargs)], base_dir=tmp_path)


def _vision_observations():
    return {
        "model": "local-vlm",
        "model_digest": "m" * 64,
        "response_sha256": "a" * 64,
        "inference_s": 1.25,
        "schema_valid": True,
        "assessment": "NO_OBVIOUS_VISIBLE_FAILURE",
        "frame_sha256": "b" * 64,
    }


def test_gate_h_valid_local_inference_passes(tmp_path):
    artifact = artifact_file(tmp_path, "response.json", b"{}")
    obs = _vision_observations()
    obs["response_sha256"] = artifact["sha256"]
    result = evaluate(GATE_H, obs, tmp_path, artifacts=[artifact])
    assert result.status == "PASS", [f.message for f in result.findings]


def test_gate_h_rejects_bad_enum_nonpositive_time_and_bad_digest(tmp_path):
    artifact = artifact_file(tmp_path, "response.json", b"{}")
    for key, value in (
        ("assessment", "LOOKS_FINE"),
        ("inference_s", 0.0),
        ("response_sha256", "not-a-sha"),
    ):
        obs = _vision_observations()
        obs["response_sha256"] = artifact["sha256"]
        obs[key] = value
        result = evaluate(GATE_H, obs, tmp_path, artifacts=[artifact])
        assert result.status == "INVALID_EVIDENCE", key


def test_h7_single_frame_cannot_pass_but_labeled_population_can(tmp_path):
    single = {
        "labeled_physical_validation_population": 1,
        "frames_evaluated": 1,
        "physical_labels_verified": True,
        "calibration_protocol_frozen": True,
    }
    result = evaluate(GATE_H7, single, tmp_path)
    assert result.status == "INVALID_EVIDENCE"
    assert any("20" in f.message for f in result.findings)

    valid = dict(single, labeled_physical_validation_population=20, frames_evaluated=20)
    assert evaluate(GATE_H7, valid, tmp_path).status == "PASS"


def test_h7_does_not_inherit_single_frame_limitation():
    assert not GATE_H7.allow_limitations
    assert "single_live_frame_no_defect_labels" not in GATE_H7.allowed_limitations


def test_h1_to_h6_subgates_pass_with_typed_evidence(tmp_path):
    sha = "a" * 64
    cases = [
        (GATE_H1, {"model_discovered": True, "model_path": "model.gguf", "model_digest": sha, "model_loadable": True}),
        (GATE_H2, {"model": "local-vlm", "execution_completed": True, "inference_s": 0.5, "runtime_backend": "local"}),
        (GATE_H3, {"schema_valid": True, "assessment": "POSSIBLE_ANOMALY", "parse_errors": 0, "response_sha256": sha}),
        (GATE_H4, {"frame_sha256": sha, "live_frame_input_verified": True, "synthetic_frame_input": False, "assessment": "POSSIBLE_ANOMALY"}),
        (GATE_H5, {"observer_triggered": True, "automatic_invocation": True, "manual_invocation": False, "inspection_record_persisted": True}),
        (GATE_H6, {"frames_evaluated": 2, "temporal_sequence_verified": True, "distinct_frame_count": 2}),
    ]
    for contract, observations in cases:
        result = evaluate(contract, observations, tmp_path)
        assert result.status == "PASS", (contract.gate_id, [f.message for f in result.findings])
