import copy
from io import BytesIO

from PIL import Image

from studio.evidence.capabilities import (
    GATE_D, GATE_E, GATE_E1, GATE_E2, GATE_E3, GATE_E4, GATE_E5, GATE_F, GATE_G,
    build_default_contract_registry,
)
from studio.evidence.validators import evaluate_contract
from tests.evidence.helpers import artifact_file, receipt_for


def evaluate(contract, observations, tmp_path=None, **kwargs):
    artifacts = kwargs.pop("artifacts", [])
    receipt = receipt_for(contract, observations, artifacts=artifacts, **kwargs)
    return evaluate_contract(contract, [receipt], base_dir=tmp_path)


def test_registry_contains_all_gate_and_subgate_contracts():
    registry = build_default_contract_registry()
    assert len(registry) == 39
    assert len({c.gate_id for c in registry.contracts()}) == 39
    for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        assert registry.get(letter) is not None
    for subgate in ("E1", "E2", "E3", "E4", "E5", "H1", "H2", "H3", "H4", "H5", "H6", "H7"):
        assert registry.get(subgate) is not None
    assert registry.get("real_slicing_smoke") is not None


def _gate_d_observations():
    return {
        "worker_started": True,
        "heartbeat_verified": True,
        "worker_stopped": True,
        "worker_healthy": True,
        "read_only": True,
        "printer_commands_issued": 0,
        "worker_pid": 1234,
        "worker_id": "worker-1",
        "heartbeat_worker_id": "worker-1",
        "worker_started_at_utc": "2026-01-01T00:00:00Z",
        "heartbeat_at_utc": "2026-01-01T00:00:01Z",
        "worker_stopped_at_utc": "2026-01-01T00:00:02Z",
        "heartbeat_age_s": 1.5,
    }


def test_gate_d_valid_lifecycle_passes_and_foreign_heartbeat_fails(tmp_path):
    obs = _gate_d_observations()
    assert evaluate(GATE_D, obs, tmp_path).status == "PASS"

    foreign = copy.deepcopy(obs)
    foreign["heartbeat_worker_id"] = "worker-2"
    result = evaluate(GATE_D, foreign, tmp_path)
    assert result.status == "INVALID_EVIDENCE"
    assert any(f.field == "worker_identity_match" for f in result.findings)

    zero_duration = copy.deepcopy(obs)
    zero_duration["heartbeat_at_utc"] = zero_duration["worker_started_at_utc"]
    assert evaluate(GATE_D, zero_duration, tmp_path).status == "INVALID_EVIDENCE"


def test_gate_f_exactly_once_accounting(tmp_path):
    obs = {
        "survived_restart": True,
        "completed_exactly_once": True,
        "jobs_inserted": 3,
        "jobs_persisted": 3,
        "jobs_reconstructed_after_restart": 3,
        "jobs_completed": 3,
        "duplicate_results": 0,
    }
    assert evaluate(GATE_F, obs, tmp_path).status == "PASS"
    obs["jobs_completed"] = 2
    assert evaluate(GATE_F, obs, tmp_path).status == "INVALID_EVIDENCE"


def test_gate_g_deferral_chronology(tmp_path):
    obs = {
        "deferred_while_gaming": True,
        "resumed_after_clear": True,
        "dropped_frames": 0,
        "logical_results_count": 1,
        "gaming_enabled_at_utc": "2026-01-01T00:00:00Z",
        "inspection_received_at_utc": "2026-01-01T00:00:01Z",
        "deferred_at_utc": "2026-01-01T00:00:02Z",
        "gaming_cleared_at_utc": "2026-01-01T00:00:03Z",
        "completed_at_utc": "2026-01-01T00:00:04Z",
    }
    assert evaluate(GATE_G, obs, tmp_path).status == "PASS"
    obs["deferred_at_utc"] = "2026-01-01T00:00:00Z"
    assert evaluate(GATE_G, obs, tmp_path).status == "INVALID_EVIDENCE"


def _test_jpeg_bytes() -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (64, 48), color=(32, 96, 160)).save(buffer, format="JPEG")
    return buffer.getvalue()


TEST_JPEG_BYTES = _test_jpeg_bytes()


def _gate_e_observations():
    return {
        "captured": True,
        "frame_sha256": "f" * 64,
        "width": 64,
        "height": 48,
        "size_bytes": len(TEST_JPEG_BYTES),
        "capture_classification": "live_chamber",
        "is_synthetic": False,
        "occurrence_id": "occ-1",
    }


def test_gate_e_live_camera_artifact_and_synthetic_rejection(tmp_path):
    artifact = artifact_file(tmp_path, "frame.jpg", TEST_JPEG_BYTES)
    obs = _gate_e_observations()
    obs["frame_sha256"] = artifact["sha256"]
    assert evaluate(GATE_E, obs, tmp_path, artifacts=[artifact]).status == "PASS"

    synthetic = _gate_e_observations()
    synthetic["is_synthetic"] = True
    result = evaluate(GATE_E, synthetic, tmp_path, artifacts=[artifact])
    assert result.status == "INVALID_EVIDENCE"


def test_gate_e_private_frame_limitation_requires_sanitized_review_or_scope(tmp_path):
    artifact = artifact_file(tmp_path, "frame.jpg", TEST_JPEG_BYTES)
    scoped_observations = _gate_e_observations()
    scoped_observations["frame_sha256"] = artifact["sha256"]
    receipt = receipt_for(
        GATE_E,
        scoped_observations,
        artifacts=[artifact],
        limitations=["private_frame_kept_local"],
    )
    full = evaluate_contract(GATE_E, [receipt], base_dir=tmp_path)
    assert full.status == "INVALID_EVIDENCE"
    assert any(f.code == "PRIVATE_FRAME_LIMITATION_OUT_OF_SCOPE" for f in full.findings)

    sanitized = evaluate_contract(
        GATE_E, [receipt], base_dir=tmp_path, verification_level="SANITIZED_INDEPENDENT_REVIEW"
    )
    assert sanitized.status == "PASS_WITH_LIMITATIONS"
    assert sanitized.limitations == ["private_frame_kept_local"]

    scoped = evaluate_contract(
        GATE_E, [receipt], base_dir=tmp_path, context={"private_frame_limitation_scoped": True}
    )
    assert scoped.status == "PASS_WITH_LIMITATIONS"


def test_camera_subgates_e1_to_e5_pass_with_typed_evidence(tmp_path):
    sha = "a" * 64
    artifact = artifact_file(tmp_path, "frame.raw", b"raw")
    cases = [
        (GATE_E1, {"telemetry_received": True, "printer_state": "IDLE", "telemetry_timestamp_utc": "2026-01-01T00:00:00Z", "is_replay": False}, []),
        (GATE_E2, {"camera_device_opened": True, "raw_frame_acquired": True, "raw_frame_sha256": artifact["sha256"], "synthetic_source": False}, [artifact]),
        (GATE_E3, {"decode_succeeded": True, "decoded_width": 10, "decoded_height": 10, "pixel_format": "RGB24", "decode_errors": 0}, []),
        (GATE_E4, {"frame_persisted": True, "storage_sha256_verified": True, "persisted_path": "frame.raw", "byte_size": 3}, [artifact]),
        (GATE_E5, {"occurrence_id": "occ-1", "capture_occurrence_id": "occ-1", "frame_id": "frame-1", "association_persisted": True}, []),
    ]
    for contract, observations, artifacts in cases:
        result = evaluate(contract, observations, tmp_path, artifacts=artifacts)
        assert result.status == "PASS", (contract.gate_id, [f.message for f in result.findings])
