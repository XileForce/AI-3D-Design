"""Publication safety and mesh repair. These tests do not call a GPU."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import trimesh

from studio.comfy_client import ComfyError, _LocalRedirect
from studio.meshops import import_and_prepare
from studio.repair import repair_progressive
from studio.revisions import publish_staging, recover_publication


def _project(tmp_path: Path) -> Path:
    project = tmp_path / "mesh-job"
    project.mkdir()
    (project / "project.json").write_text(json.dumps({"project_type": "mesh", "name": "mesh-job"}), encoding="utf-8")
    return project


def _box_stl(path: Path, size: float = 10) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    trimesh.creation.box(extents=(size, size, size)).export(path)


def test_failed_mesh_publish_keeps_the_previous_stl(tmp_path: Path):
    from studio.fingerprint import file_sha256

    project = _project(tmp_path)
    good = tmp_path / "good.stl"
    _box_stl(good, 12)
    first = import_and_prepare(good, project, height_mm=30)
    assert first["published"] is True
    published = project / "exports" / "stl" / "mesh.stl"
    digest = file_sha256(published)
    manifest = json.loads((project / "project.json").read_text(encoding="utf-8"))
    published_revision = manifest["published_revision"]

    broken = tmp_path / "broken.stl"
    soup = trimesh.Trimesh(vertices=[[0, 0, 0], [1, 0, 0], [0, 1, 0]], faces=[[0, 1, 2]], process=False)
    soup.export(broken)
    second = import_and_prepare(broken, project, height_mm=30)
    assert second["published"] is False
    assert file_sha256(published) == digest
    again = json.loads((project / "project.json").read_text(encoding="utf-8"))
    assert again["published_revision"] == published_revision
    assert again["latest_readiness"] == "VALIDATION_FAILED"
    assert again["published_readiness"] in {"GEOMETRY_VALIDATED", "VALIDATED_WITH_WARNINGS"}
    assert (project / "archive" / "failed").is_dir()


def test_publish_rollback_leaves_untouched_directories(tmp_path: Path):
    project = tmp_path / "cad"
    for name in ("exports", "reports", "previews"):
        folder = project / name
        folder.mkdir(parents=True)
        (folder / "marker.txt").write_text(name, encoding="utf-8")
    staging = tmp_path / "staging"
    (staging / "exports").mkdir(parents=True)
    (staging / "exports" / "marker.txt").write_text("new", encoding="utf-8")
    try:
        publish_staging(staging, project, fail_after="replaced:exports")
    except RuntimeError:
        pass
    else:
        raise AssertionError("The injected failure did not fire.")
    assert (project / "exports" / "marker.txt").read_text(encoding="utf-8") == "exports"
    assert (project / "reports" / "marker.txt").read_text(encoding="utf-8") == "reports"
    assert (project / "previews" / "marker.txt").read_text(encoding="utf-8") == "previews"


def test_publish_rollback_restores_a_replaced_directory(tmp_path: Path):
    project = tmp_path / "cad"
    for name in ("exports", "reports", "previews"):
        folder = project / name
        folder.mkdir(parents=True)
        (folder / "marker.txt").write_text("old-" + name, encoding="utf-8")
    staging = tmp_path / "staging"
    for name in ("exports", "reports"):
        folder = staging / name
        folder.mkdir(parents=True)
        (folder / "marker.txt").write_text("new-" + name, encoding="utf-8")
    try:
        publish_staging(staging, project, fail_after="replaced:reports")
    except RuntimeError:
        pass
    else:
        raise AssertionError("The injected failure did not fire.")
    assert (project / "exports" / "marker.txt").read_text(encoding="utf-8") == "old-exports"
    assert (project / "reports" / "marker.txt").read_text(encoding="utf-8") == "old-reports"
    assert (project / "previews" / "marker.txt").read_text(encoding="utf-8") == "old-previews"


def test_interrupted_publication_can_be_recovered(tmp_path: Path):
    project = tmp_path / "cad"
    (project / "exports").mkdir(parents=True)
    (project / "exports" / "marker.txt").write_text("original", encoding="utf-8")
    backup = project / ".cache" / "publish_backup" / "exports"
    backup.parent.mkdir(parents=True)
    (project / "exports").rename(backup)
    (project / "exports").mkdir()
    (project / "exports" / "marker.txt").write_text("partial", encoding="utf-8")
    journal = project / ".cache" / "publish_journal.json"
    journal.write_text(
        json.dumps(
            [
                {"action": "backed_up", "name": "exports"},
                {"action": "replaced", "name": "exports"},
            ]
        ),
        encoding="utf-8",
    )
    assert recover_publication(project) is True
    assert (project / "exports" / "marker.txt").read_text(encoding="utf-8") == "original"
    assert not journal.exists()


def test_missing_triangle_is_closed_and_a_valid_box_is_left_alone():
    solid = trimesh.creation.box(extents=(8, 8, 8))
    kept, clean = repair_progressive(solid)
    assert clean["outcome"] == "REPAIR_NOT_REQUIRED"
    assert len(kept.faces) == len(solid.faces)

    broken = solid.copy()
    broken.faces = broken.faces[1:]
    repaired, report = repair_progressive(broken)
    assert report["outcome"] != "REPAIR_FAILED"
    assert repaired.is_watertight
    assert abs(float(repaired.volume)) > 100


def test_redirect_to_a_public_host_is_refused():
    handler = _LocalRedirect()
    try:
        handler.redirect_request(None, None, 302, "Found", {}, "http://example.com/prompt")
    except ComfyError:
        return
    raise AssertionError("A redirect off localhost was accepted.")


def test_output_names_cannot_leave_the_output_folder():
    from studio.comfy_client import ComfyClient

    client = ComfyClient()
    try:
        client.download_output({"filename": "..\\secret.glb", "type": "output"}, Path("ignored.glb"))
    except ComfyError:
        return
    raise AssertionError("A path outside the output name was accepted.")
