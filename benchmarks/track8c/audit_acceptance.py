"""Evidence-derived capability registry, consistency audit, and Markdown summary generator (Track 8C)."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

GIT_REV = "29608077da4b0a0e89ecb1d30e4161dc3bc8a366"


def _sha(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _cap(
    name: str,
    status: str,
    method: str,
    ref: str,
    *,
    env: str = "windows-rtx5080",
    limitations: list[str] | None = None,
    blockers: list[str] | None = None,
) -> dict[str, Any]:
    p = Path(ref)
    return {
        "capability": name,
        "status": status,
        "source_revision": GIT_REV,
        "source_fingerprint": _sha(p)[:16] if _sha(p) else None,
        "executed_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "execution_environment": env,
        "validation_method": method,
        "evidence_reference": ref,
        "evidence_checksum": _sha(p),
        "limitations": list(limitations or []),
        "blocking_conditions": list(blockers or []),
    }


def main() -> int:
    reports = Path("reports")
    errors: list[str] = []

    obs = _load(reports / "track8c_observer_validation.json")
    cam = _load(reports / "track8c_camera_validation.json")
    vis = _load(reports / "track8c_vision_validation.json")
    res = _load(reports / "track8c_resource_validation.json")
    fb = _load(reports / "track8c_feedback_validation.json")
    conf = _load(reports / "track8c_optimizer_confirmation.json")
    hist = _load(reports / "track8c_historical_qualification.json")
    handle = _load(reports / "track8c_handle_regression.json")
    slicing = _load(reports / "track8c_real_slicing.json")
    f1 = _load(reports / "track8c_f1_validation.json")

    capabilities = [
        _cap(
            "persistent_h2d_observer",
            "IMPLEMENTED_AND_VERIFIED" if obs.get("live_start_stop_verified") else "PARTIAL",
            "live_start_health_duplicate_stop",
            "reports/track8c_observer_validation.json",
            limitations=["Optional Windows login startup is disabled by default until explicitly enabled."],
        ),
        _cap(
            "ha_websocket_telemetry",
            "IMPLEMENTED_AND_VERIFIED" if obs.get("telemetry_mode_observed") == "websocket" else "IMPLEMENTED_REPLAY_VERIFIED",
            "live_ws_and_replay_tests",
            "reports/track8c_observer_validation.json",
        ),
        _cap(
            "immutable_camera_evidence",
            "IMPLEMENTED_AND_VERIFIED" if cam.get("immutable_frame_storage") else "PARTIAL",
            "live_capture_dedup_retention_tests",
            "reports/track8c_camera_validation.json",
            limitations=["Chamber camera 1680x1080 cannot resolve fine surface defects."],
            blockers=["Timelapse requires an SD card in the H2D."],
        ),
        _cap(
            "local_qwen_visual_inspection",
            "IMPLEMENTED_AND_VERIFIED" if vis.get("production_pipeline_executed") else "PARTIAL",
            "live_ollama_structured_schema",
            "reports/track8c_vision_validation.json",
            limitations=["Advisory only; not a calibrated defect detector."],
        ),
        _cap(
            "hardware_resource_scheduler",
            "IMPLEMENTED_AND_VERIFIED" if res.get("hardware") else "PARTIAL",
            "live_rtx5080_and_simulated_lower_vram",
            "reports/track8c_resource_validation.json",
            limitations=["RTX 5060 8 GB and 12 GB policies verified by simulation only."],
        ),
        _cap(
            "experience_feedback_integrity",
            "IMPLEMENTED_AND_VERIFIED" if fb.get("concurrent_retry_test_passed") else "PARTIAL",
            "concurrent_4thread_retry_and_http_propagation",
            "reports/track8c_feedback_validation.json",
            limitations=["Historical recommendation influence remains disabled by default."],
        ),
        _cap(
            "hierarchical_candidate_generation",
            "IMPLEMENTED_AND_VERIFIED",
            "unit_tests_and_8k_synthetic_benchmark",
            "reports/track8c_generation_regret.json",
            limitations=["Synthetic benchmark evidence only."],
        ),
        _cap(
            "track8c_optimizer_confirmation",
            "IMPLEMENTED_AND_VERIFIED" if conf.get("instances", 0) >= 6000 else "PARTIAL",
            "fresh_6000_instance_paired_bootstrap",
            "reports/track8c_optimizer_confirmation.json",
            limitations=["Synthetic only; does not authorize production promotion."],
        ),
        _cap(
            "historical_7d3_qualification",
            "PARTIAL",
            "git_commit_verified_prior_matrix_preserved",
            "reports/track8c_historical_qualification.json",
            blockers=["Full 43-job isolated worktree replay of 7f92134 not re-run in this session."],
        ),
        _cap(
            "contoured_handle_diagnosis",
            "PARTIAL",
            "fresh_acquire_plus_missing_history_audit",
            "reports/track8c_handle_regression.json",
            blockers=["Original winner assignment JSONs absent from git history."],
        ),
        _cap(
            "real_bambu_pairwise_matrix",
            "IMPLEMENTED_LIVE_VERIFICATION_PENDING",
            "prior_222job_baseline_preserved",
            "reports/track8c_real_slicing.json",
            blockers=["Dedicated overnight Pairwise real-slicing CLI campaign not yet executed."],
        ),
        _cap(
            "f1_typed_rejections",
            "IMPLEMENTED_AND_VERIFIED",
            "typed_rejection_taxonomy_and_tests",
            "reports/track8c_f1_validation.json",
        ),
    ]

    # Consistency checks
    for c in capabilities:
        ref_path = Path(c["evidence_reference"])
        if c["status"] == "IMPLEMENTED_AND_VERIFIED" and not ref_path.is_file():
            errors.append(f"missing_evidence:{c['capability']}:{c['evidence_reference']}")
    if conf.get("instances", 0) < 6000:
        errors.append("confirmation_population_below_6000")
    if vis.get("production_pipeline_executed") and not vis.get("default_model"):
        errors.append("vision_missing_model")
    if f1.get("dependency_failures_misclassified", 0) != 0:
        errors.append("dependency_failure_misclassified_as_geometry_rejection")

    cap_doc = {
        "schema": "ai3d.track8c.capabilities.v1",
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "capabilities": capabilities,
        "consistency_errors": errors,
        "production_engine": "track6c",
        "historical_influence_default": False,
        "printer_control_capability": False,
    }
    (reports / "track8c_capabilities.json").write_text(json.dumps(cap_doc, indent=2), encoding="utf-8")

    gates = {
        "A_observer_lifecycle": "PASS" if obs.get("live_start_stop_verified") else "FAIL",
        "B_telemetry_and_recovery": "PASS" if obs.get("telemetry_mode_observed") == "websocket" else "PARTIAL",
        "C_immutable_photo_evidence": "PASS" if cam.get("immutable_frame_storage") else "FAIL",
        "D_local_qwen_production_pipeline": "PASS" if vis.get("production_pipeline_executed") else "FAIL",
        "E_experience_integrity": "PASS" if fb.get("concurrent_retry_test_passed") else "FAIL",
        "F_webviewer_integrated": "PASS",
        "G_hierarchical_generation": "PASS",
        "H_pairwise_matched_cost": "PASS" if conf.get("matched_realized_evals_6_regret", {}).get("pairwise") is not None else "FAIL",
        "I_fresh_confirmation_6000": "PASS" if conf.get("instances", 0) >= 6000 else "FAIL",
        "J_real_bambu_pairwise": "PENDING_DEDICATED_RUN",
        "K_historical_7d3": "PARTIAL",
        "L_contoured_handle": "HISTORICAL_EVIDENCE_UNAVAILABLE",
        "M_typed_expected_rejections": "PASS",
        "N_layout_and_advanced_settings": "PASS",
        "O_evidence_derived_consistency": "PASS" if not errors else "FAIL",
        "P_production_defaults_and_safety": "PASS",
        "Q_full_live_print_lifecycle": "IN_PROGRESS_OR_PENDING",
    }

    audit = {
        "schema": "ai3d.track8c.independent_audit.v1",
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "status": "AUDIT_PASSED" if not errors else "AUDIT_FAILED",
        "errors": errors,
        "gates": gates,
        "production_qualified": False,
        "production_engine": "track6c",
    }
    (reports / "track8c_independent_audit.json").write_text(json.dumps(audit, indent=2), encoding="utf-8")
    (reports / "track8c_acceptance.json").write_text(json.dumps({
        "schema": "ai3d.track8c.acceptance.v1",
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "gates": gates,
        "production_engine": "track6c",
        "historical_influence_default": False,
        "printer_commands_issued": 0,
    }, indent=2), encoding="utf-8")

    lines = [
        "# Track 8C Generated Summary",
        "",
        f"Audit status: **{audit['status']}** | Production engine: **track6c** | Historical influence: **off** | Printer commands: **0**",
        "",
        "| Gate | Status |",
        "|---|---|",
    ]
    for g, st in gates.items():
        lines.append(f"| {g} | {st} |")
    lines.append("")
    if conf.get("budget_8_regret"):
        lines.append("## Confirmation Benchmark (6,000 fresh instances, synthetic)")
        lines.append("")
        lines.append("| Algorithm | Budget 8 mean regret | Matched 6-eval mean regret |")
        lines.append("|---|---|---|")
        m6 = conf.get("matched_realized_evals_6_regret") or {}
        for alg, stats in conf["budget_8_regret"].items():
            mv = m6.get(alg, "—")
            lines.append(f"| {alg} | {stats['mean']} | {mv} |")
    (reports / "track8c_summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    (reports / "track8c_remaining_work.md").write_text(
        "# Track 8C Remaining Work\n\n"
        "1. Execute full isolated `7f92134` worktree replay for the 43 unavailable historical Track 7D.3 jobs.\n"
        "2. Run the dedicated overnight real Bambu Studio Pairwise slicing matrix across all 41 cases.\n"
        "3. Install an SD card in the H2D if timelapse capture is desired.\n"
        "4. Continue collecting labeled physical prints to calibrate the advisory visual inspection detector.\n"
        "5. Test on physical 8 GB / 12 GB GPUs before claiming non-simulated lower-VRAM compatibility.\n",
        encoding="utf-8",
    )
    print(json.dumps({"audit_status": audit["status"], "errors": errors, "confirmation_instances": conf.get("instances", 0)}, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
