"""Regression tests for Track 6A Phase A: critic qualification & unqualified safeguards."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from PIL import Image
import trimesh

from studio.candidates import (
    manual_visual_approval_matches,
    publication_block_reason,
    publish_candidate,
    select_best_candidate,
    visual_requirement_state,
)
from studio.critic import (
    VISION_PROMPT_VERSION,
    assess_critic_qualification,
    compare_candidates_visually,
    is_critic_qualified,
)
from studio.fingerprint import file_sha256
from studio.intent import DesignRequest


def _box(path: Path, extents: tuple[float, float, float] = (40.0, 40.0, 40.0)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    trimesh.creation.box(extents=extents).export(path)
    return path


def _candidate(cid: str, stl: Path, *, visual_review: dict | None = None, req_sha: str | None = None, fidelity: str = "NO_MEANINGFUL_DAMAGE") -> dict:
    rec = {
        "candidate_id": cid,
        "model": "trellis2",
        "seed": 1,
        "quality": "balanced",
        "height_mm": 40.0,
        "dimension_axis": "height",
        "stl": str(stl),
        "stl_sha256": file_sha256(stl),
        "eligible": True,
        "readiness": "GEOMETRY_VALIDATED",
        "design_fidelity_status": fidelity,
        "checks": [],
        "stats": {"components": 1},
        "reference_fidelity": {"observed_view_silhouette_iou": 0.85, "aspect_agreement": 0.95},
    }
    if req_sha:
        rec["requirements_sha256"] = req_sha
    if visual_review is not None:
        rec["visual_review"] = visual_review
    return rec


def test_critic_qualification_bound_to_digest_prompt_and_render_config() -> None:
    # Baseline qwen3.5:9b from Track 6 is explicitly unqualified.
    q_baseline = assess_critic_qualification(
        "qwen3.5:9b",
        model_digest="56671c2ab9385f9c",
        prompt_version="track6-critic-v3",
        render_config_sha256="cfg-1",
    )
    assert q_baseline["qualified"] is False
    assert q_baseline["advisory_only"] is True

    # Explicit passing benchmark qualifies that exact configuration.
    q_pass = assess_critic_qualification(
        "qwen3-vl:8b-instruct",
        model_digest="abc123",
        prompt_version=VISION_PROMPT_VERSION,
        render_config_sha256="cfg-1",
        benchmark_results={"major_defect_recall": 0.85, "false_positive_rate": 0.05, "evaluation_coverage": 1.0},
    )
    assert q_pass["qualified"] is True
    assert q_pass["advisory_only"] is False

    # Unknown / unbenchmarked digest or prompt fails closed as unqualified.
    q_unknown = assess_critic_qualification(
        "qwen3-vl:8b-instruct",
        model_digest="different-digest",
        prompt_version=VISION_PROMPT_VERSION,
        render_config_sha256="cfg-1",
    )
    assert q_unknown["qualified"] is False
    assert q_unknown["advisory_only"] is True
    assert is_critic_qualified({"critic_qualification": q_unknown}) is False
    assert is_critic_qualified({"available": True, "review_status": "consistent"}) is False


def test_unqualified_critic_cannot_authorize_reject_or_pick_winner(tmp_path: Path) -> None:
    stl_a = _box(tmp_path / "a.stl")
    stl_b = _box(tmp_path / "b.stl", extents=(40.0, 39.0, 40.0))

    unqual = {"qualified": False, "status": "unqualified", "advisory_only": True}

    # Candidate A has better deterministic fidelity, but unqualified critic falsely flags a mandatory failure.
    cand_a = _candidate(
        "cand_a",
        stl_a,
        fidelity="NO_MEANINGFUL_DAMAGE",
        visual_review={
            "available": True,
            "review_status": "improvement_recommended",
            "severity": "major",
            "mandatory_requirements_failed": ["wheel_count"],
            "confirmed_findings": [{"feature": "wheel", "defect_type": "missing", "severity": "major"}],
            "requirements_sha256": "req-1",
            "critic_qualification": unqual,
        },
    )
    # Candidate B has worse fidelity, but unqualified critic falsely says consistent & blinded winner.
    cand_b = _candidate(
        "cand_b",
        stl_b,
        fidelity="MINOR_ACCEPTABLE_CHANGES",
        visual_review={
            "available": True,
            "review_status": "consistent",
            "severity": "none",
            "mandatory_requirements_failed": [],
            "confirmed_findings": [],
            "requirements_sha256": "req-1",
            "critic_qualification": unqual,
        },
    )
    cand_b["blinded_comparison_winner"] = True

    assert visual_requirement_state(cand_a) == "advisory_unqualified"
    assert visual_requirement_state(cand_b) == "advisory_unqualified"

    # Unqualified critic cannot authorize publication for cand_b.
    pub_sel = select_best_candidate([cand_a, cand_b], purpose="publication")
    assert pub_sel["selected"] is None
    assert pub_sel["automatic_acceptance"] is False
    assert publication_block_reason(cand_b) is not None

    # Unqualified critic cannot reject cand_a or let cand_b win in exploration ranking.
    exp_sel = select_best_candidate([cand_a, cand_b], purpose="exploration")
    assert exp_sel["selected"] == "cand_a"
    assert exp_sel["automatic_acceptance"] is False


def test_unqualified_compare_candidates_does_not_return_authoritative_winner(tmp_path: Path) -> None:
    stl_a = _box(tmp_path / "a.stl")
    stl_b = _box(tmp_path / "b.stl")
    cand_a = _candidate("cand_a", stl_a)
    cand_b = _candidate("cand_b", stl_b)

    fake_avail = type("Avail", (), {"available": True, "model_id": "qwen3.5:9b", "model_version": "56671c2ab9385f9c", "reason": "ok"})()
    with (
        patch("studio.critic.discover_vision_backend", return_value=fake_avail),
        patch("studio.critic.invoke_vision_json", side_effect=[
            {"data": {"preferred": "candidate_1"}, "model_identity": "qwen3.5:9b"},
            {"data": {"preferred": "candidate_2"}, "model_identity": "qwen3.5:9b"},
        ]),
    ):
        cmp_res = compare_candidates_visually(
            cand_a,
            cand_b,
            criteria={"domain": "vehicle", "mandatory": []},
            eval_root=tmp_path / "eval",
            seed=42,
            require_gpu=False,
        )
    assert cmp_res["available"] is True
    assert cmp_res["advisory_only"] is True
    assert cmp_res["winner_candidate_id"] is None
    assert cmp_res["advisory_winner_candidate_id"] in {"cand_a", "cand_b"}


def test_manual_approval_binds_geometry_and_requirements_checksums(tmp_path: Path) -> None:
    proj = tmp_path / "projects" / "camaro-manual"
    stl = _box(proj / "candidates" / "c1" / "candidate.stl")
    sha = file_sha256(stl)
    rec = _candidate(
        "c1",
        stl,
        req_sha="req-abc",
        visual_review={
            "available": True,
            "review_status": "improvement_recommended",
            "severity": "major",
            "mandatory_requirements_failed": ["wheel_count"],
            "requirements_sha256": "req-abc",
            "critic_qualification": {"qualified": False, "status": "unqualified", "advisory_only": True},
        },
    )
    (proj / "candidates" / "c1" / "candidate.json").write_text(json.dumps(rec), encoding="utf-8")

    # Mismatched requirements checksum must be rejected.
    try:
        publish_candidate(proj, "c1", manual_visual_sha=sha, manual_requirements_sha="req-other")
        raise AssertionError("Mismatched requirements checksum was allowed")
    except PermissionError as exc:
        assert "requirements" in str(exc).lower()

    # Matching geometry + requirements checksum publishes cleanly even though unqualified critic flagged a defect.
    pub = publish_candidate(proj, "c1", manual_visual_sha=sha, manual_requirements_sha="req-abc")
    assert pub["published"] is True

    # Changing requirements_sha256 invalidates prior approval.
    stored = json.loads((proj / "candidates" / "c1" / "candidate.json").read_text(encoding="utf-8"))
    assert manual_visual_approval_matches(stored) is True
    stored["requirements_sha256"] = "req-new"
    assert manual_visual_approval_matches(stored) is False


def test_standard_mode_keeps_valid_geometry_available_when_critic_unqualified(tmp_path: Path) -> None:
    from studio.orchestrator import execute_design_request

    proj = tmp_path / "projects" / "unqual-std"
    staged = _box(proj / "staged" / "mesh.stl", extents=(143.38, 56.31, 40.0))
    sha = file_sha256(staged)
    (proj / "project.json").write_text(
        json.dumps({"project_type": "generative", "name": "unqual-std", "published_revision": "rev0"}),
        encoding="utf-8",
    )
    ref = tmp_path / "ref.png"
    Image.new("RGB", (16, 16), (10, 10, 10)).save(ref)
    req = DesignRequest(project_name="unqual-std", description="Recreate this 1967 Camaro", quality_mode="standard", references=[str(ref)], size_mm=40)

    unqual_review = {
        "available": True,
        "review_status": "consistent",
        "severity": "none",
        "confirmed_findings": [],
        "suspected_findings": [],
        "mandatory_requirements_failed": [],
        "requirements_sha256": "req-std-1",
        "geometry_sha256": sha,
        "critic_qualification": {"qualified": False, "status": "unqualified", "advisory_only": True},
        "advisory_only": True,
    }
    with (
        patch("studio.orchestrator.resolve_project", return_value=proj),
        patch("studio.orchestrator._exists", return_value=True),
        patch("studio.vision.prepare_gpu_for_comfy", return_value={}),
        patch("studio.orchestrator.generate_from_image", return_value={"mesh": {"staged": True, "print_stl": str(staged), "staging_dir": str(proj / "staged"), "manifest_fields": {}}}),
        patch("studio.critic.evaluate_candidate_visually", return_value=unqual_review),
        patch("studio.orchestrator._publish_staged_mesh", side_effect=AssertionError("unqualified critic must not auto-publish")),
    ):
        res = execute_design_request(req)
    assert res["status"] == "manual_review_required"
    assert res["published"] is False
    pending = json.loads((proj / "reports" / "manual_review_pending.json").read_text(encoding="utf-8"))
    assert pending["geometry_sha256"] == sha
    assert pending["requirements_sha256"] == "req-std-1"
    assert pending["advisory_only"] is True
