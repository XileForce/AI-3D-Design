"""Track 8A identity, diagnosis, storage, and photograph tests."""

from __future__ import annotations

import base64
import io
import sqlite3
import time
from pathlib import Path

import pytest
from PIL import Image

from studio.experience.diagnostics import diagnose
from studio.experience.feedback import extract_feedback
from studio.experience.guidance import capture_guidance
from studio.experience.identity import resolve_identity
from studio.experience.measurements import analyze_joint, evaluate_dimension, relative_error
from studio.experience.schema import ExperienceError, ExperienceStorageError
from studio.experience.service import (
    PRINT_COMMANDS_ISSUED,
    add_annotation,
    compare_attempts,
    ingest_photo,
    record_feedback,
    relevant_experience,
)
from studio.experience.store import ExperienceStore, apply_migrations
from studio.experience.vision import InspectionRequest, LocalVisionAdapter, assign_splits, separate_ground_truth
from studio.physical_outcomes import create_outcome_from_slice_report

ROOT = Path(__file__).resolve().parents[1] / "studio" / "experience"


def _store(tmp_path: Path, profile: str = "production") -> ExperienceStore:
    return ExperienceStore(tmp_path / "experience", profile=profile)


def _png(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _candidate(revision: str, sliced: str | None, **extra):
    manufacturing = extra.pop("manufacturing", {
        "settings": [{"name": "layer_height_mm", "value": 0.2, "provenance": "EMBEDDED_SETTING"}],
        "applied_settings_verified": True,
    })
    row = {
        "project_id": extra.pop("project_id", "saturn"),
        "design_revision_id": revision,
        "manufacturing_revision_id": f"mfg-{revision}",
        "geometry_sha256": extra.pop("geometry_sha256", "geo-1"),
        "sliced_artifact_sha256": sliced,
        "configuration_fingerprint": f"cfg-{revision}",
        "quality_contract_fingerprint": f"qc-{revision}",
        "is_current": extra.pop("is_current", False),
        "artifact_present": extra.pop("artifact_present", bool(sliced)),
        "material_variant": extra.pop("material_variant", None),
        "published_at": extra.pop("published_at", None),
        "manufacturing": manufacturing,
    }
    row.update(extra)
    return row


def test_clearance_uses_diametral_difference_and_does_not_set_global_compensation():
    joint = analyze_joint(nominal_peg_mm=4.0, nominal_socket_mm=4.3, measured_peg_mm=4.08, measured_socket_mm=4.11, fit_class="TOO_TIGHT", intended_behavior="slip_fit")
    assert joint["intended_diametral_clearance_mm"] == pytest.approx(0.30)
    assert joint["observed_diametral_clearance_mm"] == pytest.approx(0.03)
    assert joint["diametral_clearance_deviation_mm"] == pytest.approx(-0.27)
    assert joint["intended_radial_clearance_mm"] == pytest.approx(0.15)
    assert joint["primary_contributor"] == "both"
    assert joint["global_compensation_recommended"] is False


def test_relative_error_and_instrument_uncertainty():
    assert relative_error(1.0, 0.0) is None
    assert evaluate_dimension({"nominal_mm": 4.0, "measured_mm": 4.02, "measurement_uncertainty_mm": 0.05})["confirmed_deviation"] is False
    large = evaluate_dimension({"nominal_mm": 4.0, "measured_mm": 4.08, "measurement_uncertainty_mm": 0.01})
    assert large["confirmed_deviation"] is True


def test_revision_matching_never_assumes_the_current_publication(tmp_path: Path):
    store = _store(tmp_path)
    old = _candidate("rev-1", "slice-old")
    current = _candidate("rev-9", "slice-new", is_current=True, geometry_sha256="geo-9")
    saved = record_feedback(store, candidates=[old, current], identity={"project_id": "saturn"}, rating="good", text="It printed.")
    assert saved["identity"]["level"] == "AMBIGUOUS_MATCH"
    assert saved["inherited_manufacturing"] is False
    assert store.bundle(saved["attempt_id"])["print"]["design_revision_id"] is None
    exact = record_feedback(store, candidates=[old, current], identity={"project_id": "saturn", "sliced_artifact_sha256": "slice-old"}, rating="acceptable", text="Earlier rocket.")
    assert exact["identity"]["level"] == "EXACT_MATCH"
    assert store.bundle(exact["attempt_id"])["print"]["design_revision_id"] == "rev-1"
    conflict = resolve_identity([old, current], {"project_id": "saturn", "sliced_artifact_sha256": "slice-old", "design_revision_id": "rev-9", "explicit_revision": True})
    assert conflict["level"] == "AMBIGUOUS_MATCH"
    assert conflict["inherit_manufacturing"] is False


def test_geometry_material_attempts_and_duplicate_feedback(tmp_path: Path):
    pla = _candidate("rev-a", "slice-a", material_variant="PLA Basic")
    petg = _candidate("rev-b", "slice-b", material_variant="Generic PETG")
    assert resolve_identity([pla, petg], {"geometry_sha256": "geo-1"})["level"] == "AMBIGUOUS_MATCH"
    chosen = resolve_identity([pla, petg], {"geometry_sha256": "geo-1", "material_variant": "Generic PETG"})
    assert chosen["matches"][0]["design_revision_id"] == "rev-b"
    store = _store(tmp_path)
    first = record_feedback(store, candidates=[pla], identity={"project_id": "saturn", "sliced_artifact_sha256": "slice-a"}, rating="good", text="First try")
    second = record_feedback(store, candidates=[pla], identity={"project_id": "saturn", "sliced_artifact_sha256": "slice-a"}, rating="poor", text="Second try")
    assert store.bundle(first["attempt_id"])["print"]["attempt_number"] == 1
    assert store.bundle(second["attempt_id"])["print"]["attempt_number"] == 2
    separate = record_feedback(store, candidates=[pla], identity={"project_id": "saturn", "sliced_artifact_sha256": "slice-a"}, rating="good", text="First try")
    assert separate["duplicate"] is False
    assert separate["physical_print_id"] != first["physical_print_id"]


def test_missing_file_timestamp_and_third_party_identity():
    missing = resolve_identity([_candidate("rev-old", None, artifact_present=False)], {"design_revision_id": "rev-old", "explicit_revision": True})
    assert missing["level"] == "STRONG_MATCH"
    assert "missing_original_artifact" in missing["uncertainty"]
    ambiguous = resolve_identity(
        [_candidate("rev-1", "a", published_at=1000), _candidate("rev-2", "b", published_at=2000)],
        {"printed_at": 1500, "timestamp_window_s": 1000},
    )
    assert ambiguous["level"] == "AMBIGUOUS_MATCH"
    assert ambiguous["inherit_manufacturing"] is False
    third = resolve_identity([], {"source": "imported_third_party", "sliced_artifact_sha256": "foreign"})
    assert third["level"] == "UNRESOLVED"


def test_manual_override_and_unknown_fields(tmp_path: Path):
    store = _store(tmp_path)
    saved = record_feedback(
        store,
        candidates=[_candidate("rev-1", "slice-old")],
        identity={"project_id": "saturn", "sliced_artifact_sha256": "slice-old"},
        rating="excellent",
        text="I changed the fan in Bambu Studio.",
        overrides=[{"name": "fan_speed", "value": 70}],
    )
    settings = store.bundle(saved["attempt_id"])["settings"]
    assert any(item["provenance"] == "EMBEDDED_SETTING" for item in settings)
    assert any(item["provenance"] == "USER_REPORTED_OVERRIDE" for item in settings)
    assert store.bundle(saved["attempt_id"])["material_family"] is None
    assert saved["guidance"] == []
    assert capture_guidance(rating="good") == []


def test_conversational_note_does_not_become_a_measurement(tmp_path: Path):
    text = "It printed really well overall. The stand fits perfectly, but the mounting peg is slightly too tight."
    extracted = extract_feedback(text)
    assert extracted["measurements"] == []
    assert extracted["confirmed"] is False
    classes = [item["fit_class"] for item in extracted["observations"]]
    assert "SLIGHTLY_TIGHT" in classes and "DESIRED_FIT" in classes
    store = _store(tmp_path)
    saved = record_feedback(store, candidates=[], identity={"project_id": "stand"}, text=text)
    assert store.bundle(saved["attempt_id"])["measurements"] == []
    assert saved["diagnosis"]["confirmed_causes"] == []


def test_engine_bell_droop_and_tight_peg_stay_advisory(tmp_path: Path):
    manufacturing = {
        "settings": [
            {"name": "supports", "value": "none", "provenance": "TOOLPATH_CONFIRMED_SETTING"},
            {"name": "support_extrusion_segments", "value": 0, "provenance": "TOOLPATH_CONFIRMED_SETTING"},
        ],
        "geometry_warnings": ["shallow_overhang"],
        "applied_settings_verified": True,
    }
    store = _store(tmp_path)
    droop = record_feedback(
        store,
        candidates=[_candidate("rev-bell", "slice-bell", manufacturing=manufacturing)],
        identity={"project_id": "saturn", "design_revision_id": "rev-bell", "explicit_revision": True},
        rating="poor",
        text="The engine bells drooped underneath.",
        material={"material_family": "PETG", "variant": "Generic PETG"},
        defects=[{"code": "overhang_droop", "severity": "FUNCTIONALLY_DEGRADED", "wording": "bells drooped"}],
    )
    assert droop["diagnosis"]["confirmed_causes"] == []
    assert droop["diagnosis"]["automatic_calibration_change"] is False
    actions = [action for item in droop["diagnosis"]["hypotheses"] for action in item["candidate_corrective_actions"]]
    assert actions and all(action["automatic"] is False for action in actions)
    assert any(item["confidence_class"] == "SUPPORTED" for item in droop["diagnosis"]["hypotheses"])
    peg = record_feedback(
        store,
        candidates=[_candidate("rev-peg", "slice-peg")],
        identity={"project_id": "saturn", "sliced_artifact_sha256": "slice-peg"},
        rating="good",
        text="The mounting peg is too tight.",
        fit_class="TOO_TIGHT",
        measurements=[
            {"feature_id": "peg", "measurement_type": "shaft_diameter", "nominal_mm": 4.0, "measured_mm": 4.08},
            {"feature_id": "socket", "measurement_type": "hole_diameter", "nominal_mm": 4.3, "measured_mm": 4.11},
        ],
    )
    assert "global" in peg["diagnosis"]["presentation"]["summary"].lower()
    assert peg["diagnosis"]["hypotheses"][0]["candidate_corrective_actions"][0]["global_xy_compensation"] is False


def test_ironing_comparison_keeps_confounding_changes(tmp_path: Path):
    store = _store(tmp_path)
    plain = _candidate("rev-plain", "slice-plain", project_id="panel", manufacturing={"settings": [
        {"name": "ironing_type", "value": "no ironing", "provenance": "EMBEDDED_SETTING"},
        {"name": "speed", "value": 100, "provenance": "EMBEDDED_SETTING"},
    ]})
    ironed = _candidate("rev-iron", "slice-iron", project_id="panel", manufacturing={"settings": [
        {"name": "ironing_type", "value": "top", "provenance": "EMBEDDED_SETTING"},
        {"name": "speed", "value": 60, "provenance": "EMBEDDED_SETTING"},
    ]})
    first = record_feedback(store, candidates=[plain], identity={"sliced_artifact_sha256": "slice-plain", "project_id": "panel"}, rating="poor", text="Rough top", defects=[{"code": "rough_top", "severity": "COSMETIC_SIGNIFICANT"}])
    second = record_feedback(store, candidates=[ironed], identity={"sliced_artifact_sha256": "slice-iron", "project_id": "panel"}, rating="good", text="Smoother")
    comparison = compare_attempts(store, first["attempt_id"], second["attempt_id"])
    assert comparison["classification"] == "IMPROVED"
    assert "speed" in comparison["confounding_changes"]
    assert comparison["causal_certainty"] is False
    assert comparison["single_cause_assigned"] is None
    rough = diagnose({"defects": [{"code": "rough_top"}], "settings": [{"name": "ironing_type", "value": "no ironing"}]})
    summaries = " ".join(action["summary"] for item in rough["hypotheses"] for action in item["candidate_corrective_actions"])
    assert "not the default" in summaries


def test_history_slicer_and_synthetic_boundaries(tmp_path: Path):
    store = _store(tmp_path)
    record_feedback(store, candidates=[_candidate("a", "a")], identity={"project_id": "a", "sliced_artifact_sha256": "a"}, rating="failed", text="warp", material={"material_family": "ABS"}, printer={"printer_profile": "Other"}, defects=[{"code": "warping", "severity": "PRINT_FAILED"}])
    advice = relevant_experience(store, {"question": "dimensional", "material_family": "PETG", "printer_profile": "Bambu Lab H2D", "defect_code": "peg_tight"})
    assert advice["included_attempts"] == 0
    assert advice["recommendation"] is None
    assert advice["automatic_override"] is False
    noted = store.note_slicer_checkpoint({"verified": True, "sliced_3mf_sha256": "abc"})
    summary = store.learning_summary()
    assert noted["physical_outcome_created"] is False
    assert summary["physical_successes"] == 0
    assert summary["slicer_checkpoints_counted_as_success"] == 0
    with pytest.raises(ExperienceError):
        record_feedback(store, candidates=[], identity={"project_id": "x"}, rating="good", text="fake", synthetic=True)


def test_photographs_annotations_and_checksums(tmp_path: Path):
    store = _store(tmp_path)
    saved = record_feedback(store, candidates=[], identity={"project_id": "photo"}, rating="acceptable", text="See photo")
    image = Image.new("RGB", (80, 80), "white")
    for x in range(0, 80, 2):
        for y in range(80):
            image.putpixel((x, y), (0, 0, 0))
    data = _png(image)
    photo = ingest_photo(store, saved["attempt_id"], data, filename="../../windows/system.ini")
    assert photo["transmitted_externally"] is False
    assert photo["original_unchanged"] is True
    assert photo["quality"]["defects_implied"] is False
    relative = store.one("SELECT relative_path FROM photographic_evidence WHERE photo_id = ?", (photo["photo_id"],))["relative_path"]
    assert ".." not in Path(relative).parts
    assert ingest_photo(store, saved["attempt_id"], data, filename="same.png")["duplicate"] is True
    with pytest.raises(ExperienceError):
        ingest_photo(store, saved["attempt_id"], b"MZ" + b"\x00" * 32, filename="evil.exe")
    dark = ingest_photo(store, saved["attempt_id"], _png(Image.new("RGB", (20, 20), "black")), filename="dark.png")
    assert dark["quality"]["defects_implied"] is False
    assert "low_resolution" in dark["quality"]["limitations"]
    turned = Image.new("RGB", (40, 20), "red")
    exif = Image.Exif()
    exif[274] = 6
    buffer = io.BytesIO()
    turned.save(buffer, format="JPEG", exif=exif)
    original = buffer.getvalue()
    oriented = ingest_photo(store, saved["attempt_id"], original, filename="turned.jpg")
    assert (oriented["file_width"], oriented["file_height"], oriented["width"], oriented["height"]) == (40, 20, 20, 40)
    marked = add_annotation(store, oriented["photo_id"], {"kind": "rect", "x": 2, "y": 3, "width": 4, "height": 5, "display_width": 10, "display_height": 20, "defect_code": "rough_top", "severity": "COSMETIC_MINOR"})
    assert marked["stored_geometry"]["x"] == 2
    assert marked["display_geometry"]["x"] == pytest.approx(1.0)
    path = store.safe_attachment(relative)
    path.write_bytes(b"broken")
    assert store.verify_photo(photo["photo_id"])["intact"] is False


def test_export_rollback_migration_and_deletion(tmp_path: Path):
    store = _store(tmp_path)
    saved = record_feedback(store, candidates=[], identity={"project_id": "keep"}, rating="good", text="keep me")
    photo = ingest_photo(store, saved["attempt_id"], _png(Image.new("RGB", (32, 32), "blue")), filename="blue.png")
    document = store.export_document(include_attachments=True)
    other = ExperienceStore(tmp_path / "imported", profile="production")
    assert other.import_document(document)["imported_rows"] > 0
    assert other.verify_photo(photo["photo_id"])["intact"] is True
    broken = store.export_document(include_attachments=True)
    broken["tables"]["photographic_evidence"][0]["bytes_base64"] = base64.b64encode(b"nope").decode("ascii")
    rejected = ExperienceStore(tmp_path / "rejected", profile="production")
    with pytest.raises(ExperienceError):
        rejected.import_document(broken)
    assert rejected.one("SELECT COUNT(*) AS n FROM photographic_evidence")["n"] == 0
    with pytest.raises(sqlite3.IntegrityError):
        other.import_document(document)

    def probe(conn):
        store.insert(conn, "evidence_records", {"evidence_id": "ev-rollback-0001", "evidence_type": "USER_REPORTED_OUTCOME", "attempt_id": None, "payload_json": "{}", "counts_as_physical_success": 0, "created_at": 1})

    before = store.one("SELECT COUNT(*) AS n FROM evidence_records")["n"]
    with pytest.raises(RuntimeError):
        store.run_rollback_probe(probe)
    assert store.one("SELECT COUNT(*) AS n FROM evidence_records")["n"] == before
    version_one = tmp_path / "v1" / "experience.sqlite"
    version_one.parent.mkdir()
    conn = sqlite3.connect(version_one)
    apply_migrations(conn, 1)
    conn.execute("INSERT INTO learning_recommendations (recommendation_id, text, evidence_class, strength, statistics_json, automatic_override, created_at, synthetic) VALUES ('lr-kept-000001', 'kept', 'USER_REPORTED_OUTCOME', 'NONE', '{}', 0, 1, 0)")
    conn.commit()
    conn.close()
    migrated = ExperienceStore(version_one.parent, profile="production")
    row = migrated.one("SELECT * FROM learning_recommendations WHERE recommendation_id = 'lr-kept-000001'")
    assert row["text"] == "kept" and row["advisory_only"] == 1
    removed = store.delete_print(saved["physical_print_id"])
    assert removed["deleted"] is True
    assert store.bundle(saved["attempt_id"]) is None


def test_corrupt_records_conflicts_repeats_and_vision(tmp_path: Path):
    broken = tmp_path / "bad" / "experience.sqlite"
    broken.parent.mkdir()
    broken.write_bytes(b"this is not a database")
    with pytest.raises(ExperienceStorageError):
        ExperienceStore(broken.parent)
    assert broken.read_bytes() == b"this is not a database"
    store = _store(tmp_path / "settings")
    saved = record_feedback(store, candidates=[_candidate("rev-1", "slice-1")], identity={"project_id": "saturn", "sliced_artifact_sha256": "slice-1"}, rating="good", text="settings")
    store.corrupt_settings_for_test(store.bundle(saved["attempt_id"])["print"]["manufacturing_snapshot_id"])
    assert store.bundle(saved["attempt_id"])["settings"] == []
    conflict = record_feedback(store, candidates=[], identity={"project_id": "conflict"}, rating="poor", text="strings", defects=[
        {"code": "stringing", "severity": "COSMETIC_MINOR", "wording": "a little"},
        {"code": "stringing", "severity": "PRINT_FAILED", "wording": "failed"},
    ])
    severities = {row["severity"] for row in store.bundle(conflict["attempt_id"])["defects"] if row["defect_code"] == "stringing"}
    assert {"COSMETIC_MINOR", "PRINT_FAILED"} <= severities
    record_feedback(
        store,
        candidates=[_candidate("rev-h", "slice-h")],
        identity={"project_id": "holes", "sliced_artifact_sha256": "slice-h"},
        rating="acceptable",
        text="measured",
        material={"material_family": "PETG", "variant": "Generic PETG"},
        printer={"printer_profile": "Bambu Lab H2D", "diameter_mm": 0.4},
        measurements=[{"feature_id": "hole", "nominal_mm": 4.0, "measured_mm": 3.9} for _ in range(10)],
    )
    advice = relevant_experience(store, {"question": "dimensional", "material_family": "PETG", "material_variant": "Generic PETG", "printer_profile": "Bambu Lab H2D", "nozzle_mm": 0.4})
    assert advice["included_attempts"] == 1
    assert "not enough separate designs" in advice["recommendation"]
    inspected = LocalVisionAdapter().inspect(InspectionRequest(image_ids=["local-1"]))
    assert inspected.autonomous_diagnosis is False and inspected.model_provenance["downloaded"] is False
    rows = [
        {"physical_print_id": "p1", "geometry_family": "rocket", "sha256": "a", "ground_truth": [{"code": "warping"}]},
        {"physical_print_id": "p1", "geometry_family": "rocket", "sha256": "b", "ground_truth": [{"code": "warping"}]},
    ]
    splits = assign_splits(rows, validation_fraction=1.0)
    rocket = [row for row in splits["train"] + splits["validation"] if row["geometry_family"] == "rocket"]
    assert len({row["split"] for row in rocket}) == 1
    assert separate_ground_truth(rows[0], {"code": "predicted"})["ground_truth"] == [{"code": "warping"}]
    outcome = create_outcome_from_slice_report({"project": "demo", "sliced_3mf_sha256": "abc", "quality_contract_fingerprint": "qc", "stats": {}, "configuration": {}}, print_completed=None)
    assert outcome.quality_contract_fingerprint == "qc" and outcome.material_brand is None and outcome.evidence_state == "UNKNOWN"
    for path in ROOT.glob("*.py"):
        if path.name == "http.py":
            continue
        text = path.read_text(encoding="utf-8")
        for name in ("studio.slicer", "studio.optimizer", "studio.bambu", "studio.manufacturing", "studio.planner"):
            assert name not in text
    assert PRINT_COMMANDS_ISSUED == 0


def test_bulk_registration_uses_an_index(tmp_path: Path):
    store = ExperienceStore(tmp_path / "perf", profile="evaluation")
    started = time.perf_counter()
    store.bulk_synthetic(100, geometries=10)
    assert time.perf_counter() - started < 5
    query = "SELECT physical_print_id FROM physical_prints WHERE project_id = ?"
    plan = " ".join(str(row.get("detail") or row) for row in store.explain(query, ("synthetic-0",)))
    assert "idx_prints" in plan or "SEARCH" in plan.upper()
    assert relevant_experience(store, {"question": "generic", "material_family": "PETG"})["included_attempts"] == 0
