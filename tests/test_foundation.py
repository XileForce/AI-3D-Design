"""Fast checks for readiness, cache safety, meshes, and local-only services."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import trimesh

from studio.comfy_client import ComfyError, _loopback
from studio.fingerprint import checksums_match, source_fingerprint
from studio.generate import build_geometry_prompt
from studio.hybrid import combine, tessellate
from studio.meshops import repair_mesh, scale_to_height
from studio.orient import compare_orientations
from studio.prompts import reference_prompt
from studio.readiness import classify_checks, meaning
from studio.revisions import new_revision_id, restore_revision
from studio.serve import _is_inside


def test_readiness_meanings_do_not_claim_strength():
    for state in (
        "GEOMETRY_VALIDATED",
        "VALIDATED_WITH_WARNINGS",
        "SLICE_VERIFIED",
        "PHYSICALLY_TESTED",
    ):
        text = meaning(state).lower()
        assert "guarantee" in text or "does not prove" in text or "not a physical" in text or "only what they entered" in text


def test_skipped_critical_check_is_not_a_pass():
    assert classify_checks([{"status": "skipped", "critical": True}]) == "VALIDATION_FAILED"
    assert classify_checks([{"status": "pass"}, {"status": "warn"}]) == "VALIDATED_WITH_WARNINGS"
    assert classify_checks([{"status": "pass"}, {"status": "info"}]) == "GEOMETRY_VALIDATED"


def test_revision_ids_do_not_collide():
    assert new_revision_id("abc") != new_revision_id("abc")


def test_comfy_client_refuses_public_hosts():
    try:
        _loopback("http://example.com:8188")
    except ComfyError:
        return
    raise AssertionError("A public ComfyUI address was accepted.")


def test_geometry_prompt_stays_on_local_nodes():
    prompt = build_geometry_prompt(
        model="trellis2",
        image_name="reference.png",
        seed=3,
        quality="draft",
        generation_id="test-id",
    )
    names = {node["class_type"] for node in prompt.values()}
    assert "Pixal3DConditioning" not in names
    assert "Trellis2Conditioning" in names
    assert not any("Meshy" in name or "Api" in name for name in names)
    assert prompt["16"]["inputs"]["filename_prefix"] == "studio/test-id"


def test_reference_prompt_asks_for_a_clean_object():
    text = reference_prompt("a short thick horned creature", style="clay").lower()
    assert "no text" in text
    assert "horned creature" in text


def test_repair_keeps_separate_bodies_and_drops_duplicate_faces():
    left = trimesh.creation.box(extents=(10, 10, 10))
    right = trimesh.creation.box(extents=(4, 4, 4))
    right.apply_translation([30, 0, 0])
    combined = trimesh.util.concatenate([left, right])
    combined.faces = np.vstack([combined.faces, combined.faces[:1]])
    repaired, report = repair_mesh(combined, fill_small_holes=False)
    assert len(repaired.split(only_watertight=False)) == 2
    assert any("duplicate" in action.lower() for action in report["actions"])


def test_scale_changes_height_without_a_new_inference_step():
    mesh = trimesh.creation.box(extents=(10, 20, 5))
    scaled = scale_to_height(mesh, 180)
    assert abs(float(scaled.extents[2]) - 180) < 0.01
    assert abs(float(scaled.bounds[0, 2])) < 1e-6


def test_orientation_report_lists_tradeoffs():
    mesh = trimesh.creation.box(extents=(80, 20, 10))
    rows = compare_orientations(mesh)
    assert len(rows) == 6
    assert all(row["kind"] == "estimated" for row in rows)


def test_hybrid_boolean_keeps_a_solid(tmp_path: Path):
    import build123d as bd

    solid = bd.Pos(0, 0, 5) * bd.Box(20, 20, 10)
    cad_mesh = tessellate(solid, tmp_path / "cad.stl", linear=0.1, angular=0.3)
    bump = trimesh.creation.icosphere(radius=6)
    bump.apply_translation([0, 0, 10])
    merged = combine(cad_mesh, bump, "union")
    assert merged.is_watertight
    assert abs(float(merged.volume)) > abs(float(cad_mesh.volume))


def test_viewer_rejects_paths_outside_the_project(tmp_path: Path):
    root = tmp_path / "exports" / "stl"
    root.mkdir(parents=True)
    inside = root / "part.stl"
    inside.write_bytes(b"solid")
    outside = tmp_path / "secret.stl"
    outside.write_bytes(b"nope")
    assert _is_inside(inside, root)
    assert not _is_inside(outside, root)
    assert not _is_inside(root / ".." / "secret.stl", root)


def test_failed_build_does_not_replace_a_good_export(tmp_path: Path):
    from studio.fingerprint import file_sha256
    from studio.pipeline import build_project

    project = tmp_path / "box"
    _write_box(project, 12)
    first = build_project(str(project), quality="draft")
    assert first["result"] == "pass"
    stl = project / "exports" / "stl" / "box.stl"
    digest = file_sha256(stl)
    _write_box(project, 12, expected=(1, 1, 1))
    second = build_project(str(project), quality="draft")
    assert second["result"] == "fail"
    assert file_sha256(stl) == digest
    assert (project / "archive" / "failed").is_dir()
    manifest = json.loads((project / "project.json").read_text(encoding="utf-8"))
    assert manifest["stale"] is True
    assert manifest["published_readiness"] in {"GEOMETRY_VALIDATED", "VALIDATED_WITH_WARNINGS"}


def test_corrupt_checksum_is_not_reused(tmp_path: Path):
    from studio.pipeline import build_project

    project = tmp_path / "box"
    _write_box(project, 8)
    build_project(str(project), quality="draft")
    cache_path = project / ".cache" / "build.json"
    cache = json.loads(cache_path.read_text(encoding="utf-8"))
    cache["checksums"][next(iter(cache["checksums"]))] = "0" * 64
    cache_path.write_text(json.dumps(cache), encoding="utf-8")
    assert not checksums_match(project, cache["checksums"])
    again = build_project(str(project), quality="draft")
    assert again["cached"] is False
    assert again["result"] == "pass"


def test_restore_puts_the_previous_source_back(tmp_path: Path):
    from studio.pipeline import build_project

    project = tmp_path / "box"
    _write_box(project, 9)
    first = build_project(str(project), quality="draft")
    _write_box(project, 14)
    second = build_project(str(project), quality="draft")
    assert second["result"] == "pass"
    restore_revision(project, first["revision"])
    text = (project / "src" / "design.py").read_text(encoding="utf-8")
    assert "size=9" in text
    assert source_fingerprint(project)


def test_open_blocks_a_failed_project_without_launching(tmp_path: Path):
    from studio.bambu import open_project
    from studio.pipeline import build_project

    project = tmp_path / "box"
    _write_box(project, 10)
    build_project(str(project), quality="draft")
    _write_box(project, 10, expected=(1, 1, 1))
    build_project(str(project), quality="draft")
    try:
        open_project(project, diagnostic=False)
    except PermissionError:
        return
    raise AssertionError("A failed design was allowed to open.")


def _write_box(project: Path, size: float, expected: tuple[float, float, float] | None = None) -> None:
    if expected is None:
        expected = (size, size, size)
    source = project / "src"
    source.mkdir(parents=True, exist_ok=True)
    ex, ey, ez = expected
    (source / "design.py").write_text(
        "\n".join(
            [
                "from build123d import Box, Pos",
                "from studio.design import Component, Design, Parameters",
                "WARNINGS = []",
                f"params = Parameters(size={size})",
                "def build(p):",
                "    shape = Pos(0, 0, p.size / 2) * Box(p.size, p.size, p.size)",
                "    return Design(",
                '        name="box",',
                "        parts=[Component(",
                '            name="box",',
                "            shape=shape,",
                '            material="pla",',
                '            color="#888888",',
                f"            expected_size_mm=({ex}, {ey}, {ez}),",
                "            min_wall_mm=p.size,",
                "        )],",
                '        description="box",',
                "    )",
                "",
            ]
        ),
        encoding="utf-8",
    )
