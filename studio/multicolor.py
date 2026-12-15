"""Multicolor and multi-material 3MF assignment foundation + bounded artistic color segmentation PoC."""

from __future__ import annotations

import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

import numpy as np
import trimesh


@dataclass
class ComponentAssignment:
    name: str
    mesh: trimesh.Trimesh
    material: str = "pla"
    color_hex: str = "#C8C2B8"
    slot: int = 1  # 1-based Bambu AMS / extruder slot


def _normalize_hex(color_hex: str) -> str:
    c = color_hex.strip().upper()
    if not c.startswith("#"):
        c = "#" + c
    if len(c) == 7:
        return c + "FF"
    if len(c) == 9:
        return c
    return "#C8C2B8FF"


def write_assigned_3mf(assignments: list[ComponentAssignment], destination: Path) -> dict[str, Any]:
    """Write a multi-object 3MF with explicit <basematerials> color/material slot assignments."""
    if not assignments:
        raise ValueError("At least one ComponentAssignment is required.")

    # Build deduplicated material/color palette ordered by slot.
    palette: list[tuple[int, str, str]] = []
    slot_to_pindex: dict[tuple[int, str, str], int] = {}
    for item in assignments:
        norm_hex = _normalize_hex(item.color_hex)
        key = (int(item.slot), item.material.lower(), norm_hex)
        if key not in slot_to_pindex:
            slot_to_pindex[key] = len(palette)
            palette.append(key)

    base_mats_xml = "\n".join(
        f'      <base name="{escape(mat)} (slot {slot})" displaycolor="{col}"/>'
        for slot, mat, col in palette
    )

    objects_xml: list[str] = []
    build_items: list[str] = []
    summary_rows: list[dict[str, Any]] = []
    for idx, item in enumerate(assignments, start=1):
        norm_hex = _normalize_hex(item.color_hex)
        key = (int(item.slot), item.material.lower(), norm_hex)
        pindex = slot_to_pindex[key]
        verts = np.asarray(item.mesh.vertices, dtype=float)
        faces = np.asarray(item.mesh.faces, dtype=int)
        v_xml = "\n".join(f'          <vertex x="{v[0]:.5f}" y="{v[1]:.5f}" z="{v[2]:.5f}"/>' for v in verts)
        t_xml = "\n".join(f'          <triangle v1="{f[0]}" v2="{f[1]}" v3="{f[2]}" pid="1" p1="{pindex}"/>' for f in faces)
        objects_xml.append(
            f'    <object id="{idx + 1}" name="{escape(item.name)}" pid="1" pindex="{pindex}" type="model">\n'
            f"      <mesh>\n        <vertices>\n{v_xml}\n        </vertices>\n"
            f"        <triangles>\n{t_xml}\n        </triangles>\n      </mesh>\n    </object>"
        )
        build_items.append(f'    <item objectid="{idx + 1}"/>')
        summary_rows.append(
            {
                "object_id": idx + 1,
                "name": item.name,
                "material": item.material.lower(),
                "color_hex": norm_hex[:7],
                "slot": int(item.slot),
                "pindex": pindex,
                "faces": int(len(faces)),
            }
        )

    model_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n'
        "  <resources>\n"
        '    <basematerials id="1">\n'
        f"{base_mats_xml}\n"
        "    </basematerials>\n"
        + "\n".join(objects_xml)
        + "\n  </resources>\n"
        + "  <build>\n"
        + "\n".join(build_items)
        + "\n  </build>\n</model>\n"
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

    return {"threemf": str(destination), "object_count": len(summary_rows), "palette_size": len(palette), "assignments": summary_rows}


def inspect_3mf_assignments(threemf_path: Path) -> dict[str, Any]:
    """Read back and verify 3MF object names, basematerials, and slot/color assignments."""
    if not threemf_path.is_file():
        raise FileNotFoundError(f"3MF not found: {threemf_path}")
    with zipfile.ZipFile(threemf_path) as zf:
        raw = zf.read("3D/3dmodel.model")
    root = ET.fromstring(raw)
    ns = {"m": "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"}
    bases = [
        {"name": b.attrib.get("name"), "displaycolor": b.attrib.get("displaycolor")}
        for b in root.findall(".//m:basematerials/m:base", ns)
    ]
    objects = [
        {
            "id": o.attrib.get("id"),
            "name": o.attrib.get("name"),
            "pid": o.attrib.get("pid"),
            "pindex": o.attrib.get("pindex"),
        }
        for o in root.findall(".//m:resources/m:object", ns)
    ]
    return {"basematerials": bases, "objects": objects}


def segment_mesh_by_vertex_colors(
    mesh: trimesh.Trimesh,
    *,
    max_colors: int = 4,
    material: str = "pla",
) -> dict[str, Any]:
    """PoC artistic color segmentation: quantize face/vertex colors into a small printable palette.

    Note: A textured GLB is not automatically a multicolor printable model; this PoC
    clusters existing vertex/face colors into discrete regions and reports purge impact.
    """
    max_c = max(1, min(4, int(max_colors)))
    if mesh.visual is not None and hasattr(mesh.visual, "face_colors") and len(mesh.visual.face_colors) == len(mesh.faces):
        fcols = np.asarray(mesh.visual.face_colors[:, :3], dtype=np.float32)
    elif mesh.visual is not None and hasattr(mesh.visual, "vertex_colors") and len(mesh.visual.vertex_colors) == len(mesh.vertices):
        vcols = np.asarray(mesh.visual.vertex_colors[:, :3], dtype=np.float32)
        fcols = vcols[mesh.faces].mean(axis=1)
    else:
        return {
            "segmented": False,
            "reason": "Mesh has no vertex or face colors to segment; single-color assignment recommended.",
            "assignments": [ComponentAssignment(name="body", mesh=mesh, material=material, color_hex="#C8C2B8", slot=1)],
        }

    # Simple deterministic k-means (few iterations) in RGB space
    rng = np.random.default_rng(0)
    unique_cols = np.unique(np.round(fcols / 16.0) * 16.0, axis=0)
    k = min(max_c, len(unique_cols))
    if k <= 1:
        rgb = np.median(fcols, axis=0).astype(int)
        hex_c = f"#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}"
        return {
            "segmented": False,
            "reason": "Uniform color detected; 1 material slot is sufficient.",
            "assignments": [ComponentAssignment(name="region_1", mesh=mesh, material=material, color_hex=hex_c, slot=1)],
        }

    idx_init = rng.choice(len(unique_cols), size=k, replace=False)
    centroids = unique_cols[idx_init].copy()
    labels = np.zeros(len(fcols), dtype=int)
    for _ in range(8):
        dists = np.linalg.norm(fcols[:, None, :] - centroids[None, :, :], axis=2)
        labels = np.argmin(dists, axis=1)
        for ci in range(k):
            mask = labels == ci
            if np.any(mask):
                centroids[ci] = fcols[mask].mean(axis=0)

    assignments: list[ComponentAssignment] = []
    for ci in range(k):
        mask = labels == ci
        if not np.any(mask):
            continue
        sub = mesh.submesh([np.where(mask)[0]], append=True)
        rgb = np.clip(np.round(centroids[ci]), 0, 255).astype(int)
        hex_c = f"#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}"
        assignments.append(
            ComponentAssignment(
                name=f"color_region_{ci + 1}",
                mesh=sub,
                material=material,
                color_hex=hex_c,
                slot=len(assignments) + 1,
            )
        )

    z_height = float(mesh.extents[2])
    est_layers = max(1, int(z_height / 0.20))
    est_tool_changes = est_layers * max(0, len(assignments) - 1)
    return {
        "segmented": len(assignments) > 1,
        "palette_count": len(assignments),
        "assignments": assignments,
        "estimated_tool_changes": est_tool_changes,
        "purge_note": f"Estimated up to {est_tool_changes} layer-level color swaps across {len(assignments)} slots; consider dual-nozzle or simplified palette to minimize purge waste.",
    }
