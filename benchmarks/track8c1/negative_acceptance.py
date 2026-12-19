"""Mandatory negative acceptance mutation suite for Track 8C.1 (Gate C).

Every mutation corrupts or removes required evidence in an isolated temp directory
and asserts that the independent evaluator flips the affected gate away from PASS.
"""

from __future__ import annotations

import copy
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from studio.evidence.provenance import sha256_file
from studio.evidence.validation import GateSpec, evaluate_gate


def _valid_vision_receipt(art_path: Path) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "execution_id": "exec-vis-1",
        "campaign_id": "camp-mut",
        "capability": "vision_inference",
        "execution_kind": "LOCAL_MODEL_INFERENCE",
        "started_at_utc": "2026-12-18T00:00:00+00:00",
        "finished_at_utc": "2026-12-18T00:00:05+00:00",
        "source_revision": "ee780e9",
        "source_fingerprint": "src-abc",
        "configuration_fingerprint": "cfg-abc",
        "input_fingerprint": "in-abc",
        "environment_fingerprint": "env-abc",
        "backend_fingerprint": "be-abc",
        "execution_status": "SUCCEEDED",
        "observations": {
            "model": "qwen3.5:9b",
            "model_digest": "56671c2ab9385f9c",
            "response_sha256": "resp-123",
            "inference_s": 4.2,
            "schema_valid": True,
        },
        "artifacts": [{"path": str(art_path), "sha256": sha256_file(art_path), "check_on_disk": True}],
        "validation_results": [{"check": "json_schema", "passed": True}],
        "failure_reason": None,
        "limitations": [],
    }


def _valid_camera_receipt(art_path: Path) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "execution_id": "exec-cam-1",
        "campaign_id": "camp-mut",
        "capability": "live_camera",
        "execution_kind": "LIVE_CAMERA",
        "started_at_utc": "2026-12-18T00:00:00+00:00",
        "finished_at_utc": "2026-12-18T00:00:01+00:00",
        "source_revision": "ee780e9",
        "source_fingerprint": "src-abc",
        "configuration_fingerprint": "cfg-abc",
        "input_fingerprint": "in-abc",
        "environment_fingerprint": "env-abc",
        "backend_fingerprint": "be-abc",
        "execution_status": "SUCCEEDED",
        "observations": {"frame_sha256": "f1", "width": 1920, "height": 1080, "capture_classification": "idle_chamber"},
        "artifacts": [{"path": str(art_path), "sha256": sha256_file(art_path), "check_on_disk": True}],
        "validation_results": [],
        "failure_reason": None,
        "limitations": [],
    }


def run_negative_acceptance_suite(out_path: Path | None = None) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        img = tmp_dir / "frame.png"
        img.write_bytes(b"real-png-bytes-fixture")

        vision_spec = GateSpec(
            gate_id="H",
            capability="vision_inference",
            required_kinds=("LOCAL_MODEL_INFERENCE",),
            required_observations=("model", "model_digest", "response_sha256", "inference_s", "schema_valid"),
            require_artifact_on_disk=True,
            expected_source_fingerprint="src-abc",
            expected_model_digest="56671c2ab9385f9c",
        )
        camera_spec = GateSpec(
            gate_id="E",
            capability="live_camera",
            required_kinds=("LIVE_CAMERA",),
            required_observations=("frame_sha256", "width", "height", "capture_classification"),
            require_artifact_on_disk=True,
        )
        slicer_spec = GateSpec(
            gate_id="R",
            capability="real_slicing_pairwise",
            required_kinds=("REAL_SLICER",),
            required_observations=("engines_executed", "cases_total"),
        )
        observer_spec = GateSpec(
            gate_id="D",
            capability="observer_lifecycle",
            required_kinds=("LIVE_TELEMETRY",),
            required_observations=("worker_started", "heartbeat_fresh", "worker_stopped"),
        )
        hist_spec = GateSpec(
            gate_id="Q",
            capability="historical_7d3_qualification",
            required_kinds=("REAL_SLICER",),
            required_observations=("historical_revision", "jobs_accounted"),
        )
        browser_spec = GateSpec(
            gate_id="J",
            capability="browser_workflow",
            required_kinds=("INTEGRATION_TEST",),
            required_observations=("steps_completed",),
        )
        pop_spec = GateSpec(
            gate_id="P",
            capability="optimizer_confirmation_6000",
            required_kinds=("SYNTHETIC",),
            required_observations=("families", "engines", "failed_included_in_denominator"),
        )

        # Baseline sanity check: valid receipt passes
        base_ok = evaluate_gate(vision_spec, [_valid_vision_receipt(img)])
        assert base_ok["status"] == "PASS", f"Baseline failed: {base_ok}"

        def record(name: str, res: dict[str, Any], expected_not_pass: bool = True) -> None:
            detected = res["status"] != "PASS" if expected_not_pass else res["status"] == "PASS"
            results.append({
                "mutation": name,
                "resulting_status": res["status"],
                "reasons": res.get("reasons", []),
                "detected": detected,
            })

        # 1. Remove vision execution receipt
        record("remove_vision_receipt", evaluate_gate(vision_spec, []))

        # 2. Remove model response fingerprint
        r2 = copy.deepcopy(_valid_vision_receipt(img))
        r2["observations"].pop("response_sha256")
        record("remove_model_response", evaluate_gate(vision_spec, [r2]))

        # 3. Alter model digest fingerprint
        r3 = copy.deepcopy(_valid_vision_receipt(img))
        r3["observations"]["model_digest"] = "deadbeef00000000"
        record("alter_model_fingerprint", evaluate_gate(vision_spec, [r3]))

        # 4. Delete camera artifact
        missing_img = tmp_dir / "deleted.png"
        r4 = _valid_camera_receipt(img)
        r4["artifacts"][0]["path"] = str(missing_img)
        record("delete_camera_artifact", evaluate_gate(camera_spec, [r4]))

        # 5. Supply stale worker heartbeat (missing/empty heartbeat_fresh)
        r5 = {
            **_valid_camera_receipt(img),
            "capability": "observer_lifecycle",
            "execution_kind": "LIVE_TELEMETRY",
            "observations": {"worker_started": True, "heartbeat_fresh": "", "worker_stopped": True},
        }
        record("stale_worker_heartbeat", evaluate_gate(observer_spec, [r5]))

        # 6. Replace real camera evidence with synthetic fixture
        r6 = copy.deepcopy(_valid_camera_receipt(img))
        r6["execution_kind"] = "SYNTHETIC"
        record("synthetic_as_live_camera", evaluate_gate(camera_spec, [r6]))

        # 7. Remove one mandatory benchmark family (empty/incomplete observation)
        r7 = {
            **_valid_camera_receipt(img),
            "capability": "optimizer_confirmation_6000",
            "execution_kind": "SYNTHETIC",
            "observations": {"families": "", "engines": 4, "failed_included_in_denominator": True},
        }
        record("remove_benchmark_family", evaluate_gate(pop_spec, [r7]))

        # 8. Remove one required engine
        r8 = {
            **_valid_camera_receipt(img),
            "capability": "optimizer_confirmation_6000",
            "execution_kind": "SYNTHETIC",
            "observations": {"families": 30, "engines": "", "failed_included_in_denominator": True},
        }
        record("remove_required_engine", evaluate_gate(pop_spec, [r8]))

        # 9. Corrupt artifact checksum
        r9 = copy.deepcopy(_valid_vision_receipt(img))
        r9["artifacts"][0]["sha256"] = "0" * 64
        record("corrupt_artifact_checksum", evaluate_gate(vision_spec, [r9]))

        # 10. Remove browser execution trace
        record("remove_browser_trace", evaluate_gate(browser_spec, []))

        # 11. Replace actual slicer result with mock/synthetic result
        r11 = {
            **_valid_camera_receipt(img),
            "capability": "real_slicing_pairwise",
            "execution_kind": "SYNTHETIC",
            "observations": {"engines_executed": ["pairwise"], "cases_total": 41},
        }
        record("mock_as_real_slicer", evaluate_gate(slicer_spec, [r11]))

        # 12. Change optimizer/vision source after freeze
        r12 = copy.deepcopy(_valid_vision_receipt(img))
        r12["source_fingerprint"] = "modified-after-freeze"
        record("source_changed_after_freeze", evaluate_gate(vision_spec, [r12]))

        # 13. Remove failed attempts from denominator
        r13 = {
            **_valid_camera_receipt(img),
            "capability": "optimizer_confirmation_6000",
            "execution_kind": "SYNTHETIC",
            "observations": {"families": 30, "engines": 4, "failed_included_in_denominator": ""},
        }
        record("remove_failed_from_denominator", evaluate_gate(pop_spec, [r13]))

        # 14. Failed execution status
        r14 = copy.deepcopy(_valid_vision_receipt(img))
        r14["execution_status"] = "FAILED"
        record("failed_execution_status", evaluate_gate(vision_spec, [r14]))

        # 15. Replace historical engine with current implementation (wrong kind/missing rev)
        r15 = {
            **_valid_camera_receipt(img),
            "capability": "historical_7d3_qualification",
            "execution_kind": "REPLAY",
            "observations": {"historical_revision": "current", "jobs_accounted": 43},
        }
        record("wrong_historical_provenance", evaluate_gate(hist_spec, [r15]))

    detected = sum(1 for r in results if r["detected"])
    payload = {
        "schema_version": 1,
        "mutations_total": len(results),
        "mutations_detected": detected,
        "all_detected": detected == len(results),
        "mutations": results,
    }
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    return payload


if __name__ == "__main__":
    out = run_negative_acceptance_suite(REPO_ROOT / "reports" / "track8c1_negative_acceptance.json")
    print(json.dumps({"mutations_total": out["mutations_total"], "mutations_detected": out["mutations_detected"], "all_detected": out["all_detected"]}, indent=2))
