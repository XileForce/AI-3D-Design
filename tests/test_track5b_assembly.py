"""Multipart assembly intelligence: independent modules, larger-than-bed fits, and component revisions."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import trimesh

from studio.fingerprint import file_sha256
from studio.hybrid import build_hybrid_assembly, verify_hybrid_component_unchanged
from studio.pipeline import build_project


def _write_multipart_project(project: Path, *, span_offset_x: float = 0.0, lid_height: float = 10.0) -> None:
    comp_dir = project / "src" / "components"
    comp_dir.mkdir(parents=True, exist_ok=True)
    (comp_dir / "base.py").write_text(
        """
import build123d as bd
from studio.design import Component

def make_base():
    shape = bd.Box(180, 80, 12, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    return Component(
        name="base_plate",
        component_id="comp-base",
        shape=shape,
        material="petg",
        color="#2C4C6E",
        source_module="src/components/base.py",
        print_orientation="Flat bottom on PEI plate.",
    )
""",
        encoding="utf-8",
    )
    (comp_dir / "arm.py").write_text(
        f"""
import build123d as bd
from studio.design import Component

def make_arm(offset_x: float):
    shape = bd.Pos(offset_x, 0, 12) * bd.Box(180, 40, {lid_height}, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    return Component(
        name="upper_arm",
        component_id="comp-arm",
        shape=shape,
        material="pla",
        color="#D9822B",
        source_module="src/components/arm.py",
        print_rotation_deg=(0.0, 90.0, 0.0),
        print_orientation="Rotate 90 deg about Y so the long face sits on the plate.",
    )
""",
        encoding="utf-8",
    )
    (project / "src" / "design.py").write_text(
        f"""
from pathlib import Path
from studio.assembly import load_component_module
from studio.design import Design, Parameters

WARNINGS = []
params = Parameters(offset_x={span_offset_x})

def build(p: Parameters) -> Design:
    project = Path(__file__).resolve().parents[1]
    base_mod = load_component_module(project, "src/components/base.py")
    arm_mod = load_component_module(project, "src/components/arm.py")
    base = base_mod.make_base()
    arm = arm_mod.make_arm(p.offset_x)
    return Design(
        name={project.name!r},
        description="Multipart assembly with independent component modules.",
        parts=[base, arm],
        exploded_mm={{"base_plate": (0, 0, 0), "upper_arm": (0, 0, 25)}},
        intentional_contacts=[("base_plate", "upper_arm")],
        assembly_instructions=["Place upper_arm onto base_plate.", "Fasten through the alignment rail."],
    )
""",
        encoding="utf-8",
    )


def test_multipart_larger_than_bed_passes_when_each_part_fits(tmp_path: Path) -> None:
    project = tmp_path / "big-asm"
    # Base is X in [-90, 90], arm at offset_x=270 has X in [180, 360] -> assembled X span = 450 mm (> 350 mm H2D max).
    # Each part independently fits within 300 x 320 x 320 mm!
    _write_multipart_project(project, span_offset_x=270.0)
    res = build_project(project, quality="draft", force=True)
    assert res["result"] == "pass"
    val = json.loads((project / "reports" / "validation.json").read_text(encoding="utf-8"))
    asm_check = next(c for c in val["checks"] if c["name"] == "assembly_fit")
    assert asm_check["status"] == "pass"
    assert "independently printable" in asm_check["detail"]
    assert val["assembled_dimensions_mm"][0] == pytest.approx(450.0, abs=0.5)
    assert val["printable_dimensions_mm"]["base_plate"][0] == pytest.approx(180.0, abs=0.5)
    # upper_arm rotated 90 deg about Y swaps X (180) and Z (10)
    assert val["printable_dimensions_mm"]["upper_arm"][0] == pytest.approx(10.0, abs=0.5)
    assert val["printable_dimensions_mm"]["upper_arm"][2] == pytest.approx(180.0, abs=0.5)

    # Print-oriented STL and assembly package exported; Bambu assignment explicitly unverified
    assert (project / "exports" / "stl" / "upper_arm_print.stl").is_file()
    assert (project / "previews" / "exploded.png").is_file()
    asm_json = json.loads((project / "exports" / "assembly.json").read_text(encoding="utf-8"))
    assert asm_json["bambu_assignment_verified"] is False
    assert (project / "reports" / "assembly_instructions.md").is_file()
    dims_md = (project / "reports" / "dimensions.md").read_text(encoding="utf-8")
    assert "## Assembled dimensions" in dims_md
    assert "## Per-component printable dimensions" in dims_md


def test_component_level_revision_keeps_unchanged_component_revision(tmp_path: Path) -> None:
    project = tmp_path / "comp-rev"
    _write_multipart_project(project, span_offset_x=0.0, lid_height=10.0)
    first = build_project(project, quality="draft", force=True)
    assert first["result"] == "pass"
    revs_1 = first["component_revisions"]
    assert revs_1["comp-base"]["component_revision"].endswith(":comp-base")
    assert revs_1["comp-arm"]["component_revision"].endswith(":comp-arm")

    # Modify only arm.py; base.py is untouched.
    _write_multipart_project(project, span_offset_x=0.0, lid_height=16.0)
    second = build_project(project, quality="draft", force=False)
    assert second["result"] == "pass"
    assert second["cached"] is False
    revs_2 = second["component_revisions"]
    assert revs_2["comp-base"]["component_revision"] == revs_1["comp-base"]["component_revision"]
    assert revs_2["comp-arm"]["component_revision"] != revs_1["comp-arm"]["component_revision"]


def test_hybrid_cad_revision_preserves_artistic_mesh_hash(tmp_path: Path) -> None:
    import build123d as bd

    project = tmp_path / "hybrid-keep"
    art_stl = tmp_path / "dragon.stl"
    mesh = trimesh.creation.icosphere(subdivisions=2, radius=15.0)
    mesh.export(art_stl)
    expected_sha = file_sha256(art_stl)

    base1 = bd.Box(60, 60, 6, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    res1 = build_hybrid_assembly(
        project,
        name="dragon_stand",
        description="Dragon on CAD base",
        cad_parts={"base": base1},
        artistic_mesh_path=art_stl,
        artistic_target_height_mm=30.0,
        artistic_offset_mm=(0.0, 0.0, 6.25),
    )
    assert res1["readiness"] != "VALIDATION_FAILED"

    # Unrelated CAD revision (wider base) must preserve exact artistic_source_sha256
    base2 = bd.Box(80, 80, 6, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    res2 = build_hybrid_assembly(
        project,
        name="dragon_stand",
        description="Dragon on wider CAD base",
        cad_parts={"base": base2},
        artistic_mesh_path=art_stl,
        artistic_target_height_mm=30.0,
        artistic_offset_mm=(0.0, 0.0, 6.25),
    )
    assert res2["readiness"] != "VALIDATION_FAILED"
    check = verify_hybrid_component_unchanged(project, expected_artistic_source_sha256=expected_sha)
    assert check["unchanged"] is True
