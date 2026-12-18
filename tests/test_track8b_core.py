"""Lightweight Track 8B and Track 7E.2B checks. No slicer campaign and no model load."""

from __future__ import annotations

import io
import json
import os
from pathlib import Path

import pytest
from PIL import Image

from benchmarks.track7e1.problems import FAMILIES
from benchmarks.track7e2.population import audit_checkpoint, execution_account
from benchmarks.track7e2.replay import PROTOCOL
from studio.experience.identity import resolve_identity
from studio.experience.service import record_feedback
from studio.experience.store import ExperienceStore
from studio.inspection.hardware import memory_band
from studio.inspection.service import inspect_image
from studio.intent import DesignBrief
from studio.observation.association import associate_job
from studio.observation.lifecycle import reduce_state
from studio.observation.retention import housekeeping
from studio.optimizer.compiler import compile_configuration
from studio.optimizer.generator import generate_hierarchical_candidates
from studio.optimizer.regret import decompose_regret


def test_brim_override_replaces_the_planned_process_row():
    from studio.manufacturing import _sync_process_rows

    conf = {
        "supports": False, "wall_loops": 2, "layer_height_mm": 0.2, "infill_density_pct": 10,
        "brim_type": "outer_only",
        "process_settings": [{"key": "brim_type", "value": "auto_brim", "status": "supported"}],
    }
    _sync_process_rows(conf)
    assert conf["process_settings"][0]["value"] == "outer_only"


def test_print_status_maps_without_treating_progress_as_success():
    from studio.observation.home_assistant import map_print_status

    assert map_print_status("running", online="on") == "PRINTING"
    assert map_print_status("idle", online="on") == "IDLE"
    assert map_print_status("finish", online="on") == "COMPLETED"
    assert map_print_status("idle", online="off") == "DISCONNECTED"
    assert map_print_status("running", error="on") == "FAILED"


def test_snapshot_refuses_a_camera_that_is_not_the_h2d(monkeypatch):
    from studio.observation.camera import capture_h2d_snapshot

    monkeypatch.setattr(
        "studio.observation.camera.load_credentials",
        lambda: {"home_assistant": {"base_url": "http://127.0.0.1:8123", "token": "present", "camera_entity_id": "camera.living_room"}},
    )
    result = capture_h2d_snapshot()
    assert result["saved"] is False
    assert result["reason"] == "camera_is_not_the_h2d"


def test_limited_population_cannot_pass_qualification(tmp_path: Path):
    protocol = json.loads(PROTOCOL.read_text(encoding="utf-8"))
    account = execution_account(protocol, split="development", families=list(FAMILIES), requested_limit=2)
    assert account["designation"] == "pilot"
    assert account["qualification_eligible"] is False
    manifest = {
        "split": "development",
        "seeds": account["requested_seeds"],
        "families": list(FAMILIES),
        "population": {**account, "designation": "complete"},
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    audit = audit_checkpoint(tmp_path, protocol, list(FAMILIES))
    assert audit["qualification"] == "QUALIFICATION_INCOMPLETE"
    assert "reduced_population_labeled_complete" in audit["problems"]


def test_geometry_does_not_inherit_settings_and_checksum_does_not_fall_through():
    candidate = {
        "project_id": "saturn", "design_revision_id": "rev-1", "geometry_sha256": "geo",
        "sliced_artifact_sha256": "slice-a", "manufacturing": {"settings": [{"name": "layer_height_mm"}]},
    }
    geometry = resolve_identity([candidate], {"geometry_sha256": "geo"})
    assert geometry["confidence"] == "GEOMETRY_ONLY"
    assert geometry["inherit_manufacturing"] is False
    conflict = resolve_identity([candidate], {"sliced_artifact_sha256": "missing", "geometry_sha256": "geo"})
    assert conflict["confidence"] == "CONFLICT"
    assert conflict["matches"] == []


def test_submission_retry_is_idempotent_and_another_occurrence_is_not(tmp_path: Path):
    store = ExperienceStore(tmp_path / "experience", profile="production")
    first = record_feedback(store, candidates=[], identity={"project_id": "saturn", "submission_id": "sub-1", "occurrence_id": "occ-1"}, rating="good", text="same words")
    retry = record_feedback(store, candidates=[], identity={"project_id": "saturn", "submission_id": "sub-1", "occurrence_id": "occ-1"}, rating="good", text="same words")
    other = record_feedback(store, candidates=[], identity={"project_id": "saturn", "submission_id": "sub-2", "occurrence_id": "occ-2"}, rating="good", text="same words")
    assert retry["duplicate"] is True and retry["physical_print_id"] == first["physical_print_id"]
    assert other["duplicate"] is False and other["physical_print_id"] != first["physical_print_id"]


def test_lifecycle_and_association_do_not_invent_success():
    printing = reduce_state("PRINTING", {"state": "PRINTING", "progress": 100}, now=10)
    assert printing["state"] == "PRINTING" and printing["confirmed_physical_success"] is False
    lost = reduce_state("PRINTING", {"kind": "disconnect"}, now=11)
    assert lost["state"] == "DISCONNECTED"
    prepared = [
        {"sliced_artifact_sha256": "aaa", "file_name": "part.3mf"},
        {"sliced_artifact_sha256": "bbb", "file_name": "part.3mf"},
    ]
    assert associate_job(prepared, {"sliced_artifact_sha256": "aaa"})["confidence"] == "EXACT_ARTIFACT"
    assert associate_job(prepared, {"file_name": "part.3mf"})["inherit_manufacturing"] is False


def test_regret_and_generator_and_retention(tmp_path: Path, monkeypatch):
    parts = decompose_regret(best_domain=100, best_generated=110, best_evaluated=120, selected=125)
    assert parts["total_regret"] == pytest.approx(25)
    config = compile_configuration({
        "material": "pla", "nozzle_mm": 0.4, "layer_height_mm": 0.20, "wall_loops": 4,
        "top_shell_layers": 5, "bottom_shell_layers": 4, "infill_density_pct": 20,
        "infill_pattern": "gyroid", "seam_position": "aligned", "brim_type": "auto_brim",
        "support_strategy": "none", "supports": False, "support_policy": "strict_support_free",
        "objective": "fastest", "locked_structural": None,
        "advanced_settings": {"overrides": {"ironing_type": "no ironing", "wall_generator": "classic"}},
        "process_settings": [],
    }, {"family": "baseline", "name": "baseline"})
    generated = generate_hierarchical_candidates(
        config, DesignBrief(description="bracket"),
        {"inferred": {"extents_mm": [40, 40, 20], "top_horizontal_area_mm2": 0, "triangle_count": 12}},
        capacity=8,
    )
    assert len(generated["proposals"]) <= 8
    assert all(row["applied"] is False and not row.get("supports") for row in generated["proposals"])
    (tmp_path / "confirmed-part.jpg").write_bytes(b"keep")
    old = tmp_path / "temp.jpg"
    old.write_bytes(b"old")
    os.utime(old, (1, 1))
    assert "temp.jpg" in housekeeping(tmp_path, now=10_000_000)["removed"]
    assert (tmp_path / "confirmed-part.jpg").is_file()
    monkeypatch.setenv("AI3D_GAMING", "1")
    image = Image.new("RGB", (80, 80), "white")
    for x in range(0, 80, 2):
        for y in range(80):
            image.putpixel((x, y), (0, 0, 0))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    report = inspect_image(buffer.getvalue())
    assert report["model_provenance"]["executed"] is False
    assert report["confirmed_physical_success"] is False
    assert memory_band(16000) == "workstation"
