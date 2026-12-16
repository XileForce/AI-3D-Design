from __future__ import annotations

import shutil
from pathlib import Path

from studio.comfy_client import handoff_smoke_prompt
from studio.critic import _parse_confidence
from studio.manufacturing import verify_design_features
from studio.multiview import build_multiview_geometry_prompt


def test_multiview_geometry_prompt_includes_native_repair_and_upsample() -> None:
    view_images = {
        "front": "camaro_front.png",
        "left": "camaro_left.png",
        "back": "camaro_back.png",
        "right": "camaro_right.png",
    }
    balanced = build_multiview_geometry_prompt(
        view_images=view_images,
        seed=42,
        quality="balanced",
        generation_id="mv_test_balanced",
    )
    balanced_types = {node["class_type"] for node in balanced.values()}
    assert "Pixal3DMultiViewConditioning" in balanced_types
    assert "ImageCropToMask" in balanced_types
    assert "RemeshMesh" in balanced_types
    assert "DecimateMesh" in balanced_types
    assert "MeshSmoothNormals" in balanced_types
    assert "Trellis2UpsampleStage" not in balanced_types

    final = build_multiview_geometry_prompt(
        view_images=view_images,
        seed=42,
        quality="final",
        generation_id="mv_test_final",
    )
    final_types = {node["class_type"] for node in final.values()}
    assert "Trellis2UpsampleStage" in final_types
    assert "RemeshMesh" in final_types


def test_verify_design_features_rejects_import_only_and_accepts_real_geometry(tmp_path: Path) -> None:
    fake_proj = tmp_path / "fake_gusset_proj"
    (fake_proj / "src").mkdir(parents=True)
    (fake_proj / "src" / "design.py").write_text(
        """
from build123d import Box
from components.library import structural_gusset  # structural_gusset

def build():
    # structural_gusset()
    part = Box(20, 20, 10)
    return {"parts": [{"name": "box", "shape": part}]}
""",
        encoding="utf-8",
    )
    res_fake = verify_design_features(fake_proj, {"required_feature_functions": ["structural_gusset"]})
    assert res_fake["ok"] is False
    assert "structural_gusset" in res_fake["missing"]

    sample_src = Path("projects/samples/mounting_bracket")
    if sample_src.exists():
        real_proj = tmp_path / "real_bracket"
        shutil.copytree(sample_src / "src", real_proj / "src")
        res_real = verify_design_features(real_proj, {"required_feature_functions": ["structural_gusset"]})
        assert res_real["ok"] is True
        assert res_real["method"] == "geometric_and_ast_verified"
        assert "structural_gusset" in res_real["present"]


def test_parse_confidence_handles_strings_and_numbers() -> None:
    assert _parse_confidence("high") == 0.85
    assert _parse_confidence("medium") == 0.65
    assert _parse_confidence("low") == 0.35
    assert _parse_confidence(0.92) == 0.92
    assert _parse_confidence(None, default=0.75) == 0.75


def test_handoff_smoke_prompt_uses_preview_image() -> None:
    prompt = handoff_smoke_prompt()
    class_types = {node["class_type"] for node in prompt.values()}
    assert "EmptyImage" in class_types
    assert "PreviewImage" in class_types
