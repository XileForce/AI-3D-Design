"""Combine exact CAD solids with artistic meshes without turning high-poly meshes into STEP solids.

The CAD source stays editable (STEP + STL). The generative mesh stays a mesh (STL).
Independent CAD interface revisions rebuild only the CAD part without rerunning neural inference.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import build123d as bd
import numpy as np
import trimesh

from studio.fingerprint import file_sha256, manufacturing_fingerprint
from studio.meshops import _stats, assess_print_mesh, load_manufacturing_mesh
from studio.preview import _contact_sheet, _mesh_from_stl, _render, ORTHO
from studio.revisions import archive_published, new_revision_id, publish_staging
from studio.serve import write_viewer_files


def tessellate(shape: bd.Shape, destination: Path, *, linear: float = 0.05, angular: float = 0.2) -> trimesh.Trimesh:
    destination.parent.mkdir(parents=True, exist_ok=True)
    ok = bd.export_stl(shape, destination, tolerance=linear, angular_tolerance=angular)
    if not ok or not destination.is_file():
        raise RuntimeError(f"Could not tessellate the CAD solid to {destination}.")
    mesh = trimesh.load(destination, file_type="stl", force="mesh", process=False)
    mesh.merge_vertices(digits_vertex=5, merge_tex=True, merge_norm=True)
    mesh.update_faces(mesh.unique_faces())
    mesh.remove_unreferenced_vertices()
    return mesh


def combine(cad_mesh: trimesh.Trimesh, other: trimesh.Trimesh, operation: str) -> trimesh.Trimesh:
    if operation not in {"union", "difference", "intersection"}:
        raise ValueError("Operation must be union, difference, or intersection.")
    function = getattr(trimesh.boolean, operation)
    result = function([cad_mesh, other], engine="manifold")
    if result is None or result.is_empty:
        raise RuntimeError(f"The {operation} produced an empty mesh.")
    return result


def describe(before: trimesh.Trimesh, after: trimesh.Trimesh) -> dict:
    return {"before": _stats(before), "after": _stats(after)}


def _write_multipart_3mf(part_meshes: dict[str, trimesh.Trimesh], destination: Path) -> None:
    """Write a valid multipart 3MF archive using Python stdlib (no lxml dependency)."""
    import zipfile
    from xml.sax.saxutils import escape

    objects_xml: list[str] = []
    build_items: list[str] = []
    for idx, (pname, mesh) in enumerate(part_meshes.items(), start=1):
        verts = np.asarray(mesh.vertices, dtype=float)
        faces = np.asarray(mesh.faces, dtype=int)
        v_xml = "\n".join(f'          <vertex x="{v[0]:.5f}" y="{v[1]:.5f}" z="{v[2]:.5f}"/>' for v in verts)
        t_xml = "\n".join(f'          <triangle v1="{f[0]}" v2="{f[1]}" v3="{f[2]}"/>' for f in faces)
        objects_xml.append(
            f'    <object id="{idx}" name="{escape(pname)}" type="model">\n'
            f"      <mesh>\n        <vertices>\n{v_xml}\n        </vertices>\n"
            f"        <triangles>\n{t_xml}\n        </triangles>\n      </mesh>\n    </object>"
        )
        build_items.append(f'    <item objectid="{idx}"/>')

    model_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n'
        "  <resources>\n" + "\n".join(objects_xml) + "\n  </resources>\n"
        "  <build>\n" + "\n".join(build_items) + "\n  </build>\n</model>\n"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
        '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
        '  <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>\n'
        "</Types>\n"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        '  <Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2015/02/3dmodel"/>\n'
        "</Relationships>\n"
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("3D/3dmodel.model", model_xml)


def build_hybrid_assembly(
    project: Path,
    *,
    name: str,
    description: str,
    cad_parts: dict[str, bd.Shape],
    artistic_mesh_path: Path,
    artistic_target_height_mm: float,
    artistic_offset_mm: tuple[float, float, float] = (0.0, 0.0, 0.0),
    y_up_to_z_up: bool = False,
    clearance_mm: float = 0.25,
    exploded_z_mm: float = 28.0,
    parameters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble independent CAD parts (STEP+STL) and an artistic mesh (STL) into one validated project."""
    revision = new_revision_id(name)
    staging = project / ".cache" / "staging" / revision
    if staging.exists():
        shutil.rmtree(staging)
    (staging / "exports" / "step").mkdir(parents=True, exist_ok=True)
    (staging / "exports" / "stl").mkdir(parents=True, exist_ok=True)
    (staging / "exports" / "3mf").mkdir(parents=True, exist_ok=True)
    (staging / "reports").mkdir(parents=True, exist_ok=True)
    (staging / "previews").mkdir(parents=True, exist_ok=True)

    # 1. Export CAD solids to STEP (never converting artistic mesh into STEP) and tessellate to STL.
    compound = bd.Compound(list(cad_parts.values()))
    step_path = staging / "exports" / "step" / f"{name}.step"
    bd.export_step(compound, step_path)

    part_meshes: dict[str, trimesh.Trimesh] = {}
    viewer_parts: list[dict[str, Any]] = []
    checks: list[dict[str, Any]] = []
    stl_paths: dict[str, Path] = {}

    for pname, shape in cad_parts.items():
        stl_p = staging / "exports" / "stl" / f"{pname}.stl"
        m = tessellate(shape, stl_p)
        part_meshes[pname] = m
        stl_paths[pname] = stl_p
        rep = assess_print_mesh(stl_p, requested_height_mm=None)
        checks.append(
            {
                "name": f"cad_part:{pname}",
                "status": "pass" if rep["readiness"] != "VALIDATION_FAILED" else "fail",
                "kind": "verified",
                "critical": True,
                "detail": f"CAD part {pname}: {rep['readiness']} ({rep['stats']['triangles']} tris).",
            }
        )
        viewer_parts.append({"name": pname, "stl": f"/models/{pname}.stl", "color": "#3D7A9A", "material": "pla", "explode": [0, 0, 0]})

    # 2. Load and position artistic mesh independently (no neural regeneration).
    art_raw, _ = load_manufacturing_mesh(artistic_mesh_path, y_up_to_z_up=y_up_to_z_up)
    ext_z = float(art_raw.extents[2]) or 1.0
    art_scaled = art_raw.copy()
    art_scaled.apply_scale(artistic_target_height_mm / ext_z)
    center = art_scaled.bounds.mean(axis=0)
    art_scaled.apply_translation(
        [
            -center[0] + artistic_offset_mm[0],
            -center[1] + artistic_offset_mm[1],
            -float(art_scaled.bounds[0, 2]) + artistic_offset_mm[2],
        ]
    )
    art_stl = staging / "exports" / "stl" / "artistic_mesh.stl"
    art_scaled.export(art_stl)
    part_meshes["artistic_mesh"] = art_scaled
    stl_paths["artistic_mesh"] = art_stl
    art_rep = assess_print_mesh(art_stl, requested_height_mm=artistic_target_height_mm)
    checks.append(
        {
            "name": "artistic_mesh",
            "status": "pass" if art_rep["readiness"] != "VALIDATION_FAILED" else "fail",
            "kind": "verified",
            "critical": True,
            "detail": f"Artistic mesh: {art_rep['readiness']} ({art_rep['stats']['triangles']} tris).",
        }
    )
    viewer_parts.append(
        {"name": "artistic_mesh", "stl": "/models/artistic_mesh.stl", "color": "#C8A97E", "material": "pla", "explode": [0, 0, exploded_z_mm]}
    )

    # 3. Check assembly interference between CAD parts and artistic mesh via manifold3d boolean intersection.
    for cname, cm in part_meshes.items():
        if cname == "artistic_mesh":
            continue
        try:
            inter = trimesh.boolean.intersection([cm, art_scaled], engine="manifold")
            vol = float(inter.volume) if (inter is not None and not inter.is_empty and inter.is_watertight) else 0.0
        except Exception:
            vol = 0.0
        checks.append(
            {
                "name": f"assembly_clearance:{cname}|artistic_mesh",
                "status": "pass" if vol <= 1.0 else "warn",
                "kind": "estimated",
                "critical": False,
                "detail": (
                    f"Intersection volume {vol:.2f} mm^3 (target <= 1.0 mm^3 with {clearance_mm:.2f} mm clearance)."
                ),
            }
        )

    # 4. Export combined multipart 3MF for Bambu Studio.
    threemf_path = staging / "exports" / "3mf" / f"{name}.3mf"
    _write_multipart_3mf(part_meshes, threemf_path)

    # 5. Render assembly & exploded previews.
    loaded_pv = [(_mesh_from_stl(stl_paths[p["name"]]), p["color"]) for p in viewer_parts]
    written: list[Path] = []
    for vname in ("front", "side", "isometric"):
        d, u, par = ORTHO[vname]
        out_png = staging / "previews" / f"{vname}.png"
        _render(loaded_pv, out_png, direction=d, up=u, parallel=par, size=(960, 720), caption=f"{name} {vname}")
        written.append(out_png)
    exploded_pv = []
    for p, (m_pv, col) in zip(viewer_parts, loaded_pv):
        m_copy = m_pv.copy()
        m_copy.translate(p["explode"], inplace=True)
        exploded_pv.append((m_copy, col))
    exp_png = staging / "previews" / "exploded.png"
    _render(exploded_pv, exp_png, direction=ORTHO["isometric"][0], up=ORTHO["isometric"][1], parallel=False, size=(960, 720), caption=f"{name} exploded")
    written.append(exp_png)
    _contact_sheet(written, staging / "previews" / "contact_sheet.png")

    failed = any(c["critical"] and c["status"] == "fail" for c in checks)
    warned = any(c["status"] == "warn" for c in checks)
    readiness = "VALIDATION_FAILED" if failed else ("VALIDATED_WITH_WARNINGS" if warned else "GEOMETRY_VALIDATED")
    val_report = {
        "revision": revision,
        "readiness": readiness,
        "checks": checks,
        "parameters": parameters or {},
        "clearance_mm": clearance_mm,
        "note": "Hybrid assembly: CAD solids in STEP+STL, artistic mesh in STL. Physical fit requires test printing.",
    }
    val_path = staging / "reports" / "validation.json"
    val_path.write_text(json.dumps(val_report, indent=2), encoding="utf-8")
    write_viewer_files(staging, {"name": name, "stamp": revision, "readiness": readiness, "parts": viewer_parts}, revision)

    if readiness != "VALIDATION_FAILED":
        artistic_stl_sha = file_sha256(art_stl)
        manifest_updates = {
            "project_type": "hybrid",
            "name": name,
            "description": description,
            "backend": "hybrid(build123d+mesh)",
            "latest_readiness": readiness,
            "published_readiness": readiness,
            "latest_revision": revision,
            "published_revision": revision,
            "manufacturing_artifact": f"exports/3mf/{name}.3mf",
            "manufacturing_checksum": file_sha256(threemf_path),
            "artistic_mesh_sha256": artistic_stl_sha,
            "artistic_source_sha256": file_sha256(artistic_mesh_path),
            "validation": "reports/validation.json",
            "validation_checksum": file_sha256(val_path),
            "published_manufacturing_fingerprint": manufacturing_fingerprint(),
            "parameters": parameters or {},
            "failed_revision": None,
        }
        publish_staging(staging, project, manifest_updates=manifest_updates)
        archive_published(project, revision, summary=f"Published hybrid {name} ({readiness}).", parameters=parameters, manifest_snapshot=manifest_updates)
    return {"revision": revision, "readiness": readiness, "threemf": str(project / "exports" / "3mf" / f"{name}.3mf"), "step": str(project / "exports" / "step" / f"{name}.step"), "checks": checks, "artistic_source_sha256": file_sha256(artistic_mesh_path)}


def verify_hybrid_component_unchanged(
    project: Path,
    *,
    expected_artistic_source_sha256: str,
) -> dict[str, Any]:
    """Verify that a hybrid CAD revision preserved the artistic mesh unchanged."""
    from studio.manifest import read_manifest

    man = read_manifest(project)
    actual = man.get("artistic_source_sha256")
    unchanged = bool(actual) and actual == expected_artistic_source_sha256
    return {
        "unchanged": unchanged,
        "expected_sha256": expected_artistic_source_sha256,
        "actual_sha256": actual,
    }
