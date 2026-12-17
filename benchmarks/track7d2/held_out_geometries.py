"""Eight genuinely new independent held-out geometry families for Track 7D.2 qualification."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import numpy as np
import trimesh


def _concat(parts: list[trimesh.Trimesh]) -> trimesh.Trimesh:
    mesh = trimesh.util.concatenate(parts)
    mesh.merge_vertices()
    # Translate so Z_min = 0 and centered in X/Y
    bounds = mesh.bounds
    shift = np.array([-(bounds[0][0] + bounds[1][0]) / 2.0, -(bounds[0][1] + bounds[1][1]) / 2.0, -bounds[0][2]])
    mesh.apply_translation(shift)
    return mesh


def build_decorative_nameplate_stepped() -> trimesh.Trimesh:
    """Stepped multi-height decorative nameplate with exposed flat surfaces."""
    base = trimesh.creation.box(extents=(110.0, 42.0, 4.0))
    base.apply_translation((0.0, 0.0, 2.0))
    border_l = trimesh.creation.box(extents=(6.0, 42.0, 6.5))
    border_l.apply_translation((-52.0, 0.0, 3.25))
    border_r = trimesh.creation.box(extents=(6.0, 42.0, 6.5))
    border_r.apply_translation((52.0, 0.0, 3.25))
    plaque = trimesh.creation.box(extents=(84.0, 24.0, 6.0))
    plaque.apply_translation((0.0, 0.0, 3.0))
    bar1 = trimesh.creation.box(extents=(56.0, 5.0, 8.0))
    bar1.apply_translation((0.0, 5.0, 4.0))
    bar2 = trimesh.creation.box(extents=(40.0, 4.0, 8.0))
    bar2.apply_translation((0.0, -5.0, 4.0))
    return _concat([base, border_l, border_r, plaque, bar1, bar2])


def build_precision_sliding_cover() -> trimesh.Trimesh:
    """Grooved precision sliding cover with side rails."""
    plate = trimesh.creation.box(extents=(76.0, 48.0, 3.2))
    plate.apply_translation((0.0, 0.0, 1.6))
    rail_a = trimesh.creation.box(extents=(76.0, 4.0, 7.2))
    rail_a.apply_translation((0.0, 22.0, 3.6))
    rail_b = trimesh.creation.box(extents=(76.0, 4.0, 7.2))
    rail_b.apply_translation((0.0, -22.0, 3.6))
    stop = trimesh.creation.box(extents=(4.0, 48.0, 7.2))
    stop.apply_translation((-36.0, 0.0, 3.6))
    grip = trimesh.creation.box(extents=(10.0, 24.0, 5.0))
    grip.apply_translation((28.0, 0.0, 2.5))
    return _concat([plate, rail_a, rail_b, stop, grip])


def build_ribbed_motor_mount() -> trimesh.Trimesh:
    """Structural ribbed motor mounting plate."""
    plate = trimesh.creation.box(extents=(68.0, 68.0, 5.0))
    plate.apply_translation((0.0, 0.0, 2.5))
    boss = trimesh.creation.cylinder(radius=16.0, height=12.0, sections=32)
    boss.apply_translation((0.0, 0.0, 6.0))
    rib_x = trimesh.creation.box(extents=(64.0, 4.0, 11.0))
    rib_x.apply_translation((0.0, 0.0, 5.5))
    rib_y = trimesh.creation.box(extents=(4.0, 64.0, 11.0))
    rib_y.apply_translation((0.0, 0.0, 5.5))
    pads = []
    for sx in (-25.0, 25.0):
        for sy in (-25.0, 25.0):
            pad = trimesh.creation.cylinder(radius=6.0, height=8.0, sections=20)
            pad.apply_translation((sx, sy, 4.0))
            pads.append(pad)
    return _concat([plate, boss, rib_x, rib_y, *pads])


def build_recessed_instrument_bezel() -> trimesh.Trimesh:
    """Recessed instrument bezel with stepped outer frame."""
    w, d, h = 86.0, 58.0, 12.0
    t = 7.0
    front = trimesh.creation.box(extents=(w, t, h))
    front.apply_translation((0.0, -(d - t) / 2.0, h / 2.0))
    back = trimesh.creation.box(extents=(w, t, h))
    back.apply_translation((0.0, (d - t) / 2.0, h / 2.0))
    left = trimesh.creation.box(extents=(t, d - 2 * t, h))
    left.apply_translation((-(w - t) / 2.0, 0.0, h / 2.0))
    right = trimesh.creation.box(extents=(t, d - 2 * t, h))
    right.apply_translation(((w - t) / 2.0, 0.0, h / 2.0))
    floor = trimesh.creation.box(extents=(w, d, 3.0))
    floor.apply_translation((0.0, 0.0, 1.5))
    return _concat([front, back, left, right, floor])


def build_curved_aero_fairing() -> trimesh.Trimesh:
    """Streamlined curved aerodynamic fairing (also used for PLA Aero verification)."""
    cyl = trimesh.creation.cylinder(radius=18.0, height=72.0, sections=36)
    cyl.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2.0, [0, 1, 0]))
    cyl.apply_scale([1.0, 0.65, 0.55])
    # Flatten bottom onto build plate
    verts = cyl.vertices.copy()
    verts[:, 2] = np.maximum(verts[:, 2], -4.0)
    fairing = trimesh.Trimesh(vertices=verts, faces=cyl.faces, process=True)
    return _concat([fairing])


def build_lightweight_rib_enclosure() -> trimesh.Trimesh:
    """Thin-wall ribbed storage enclosure."""
    w, d, h = 72.0, 48.0, 26.0
    t = 2.0
    floor = trimesh.creation.box(extents=(w, d, 2.4))
    floor.apply_translation((0.0, 0.0, 1.2))
    w1 = trimesh.creation.box(extents=(w, t, h))
    w1.apply_translation((0.0, -(d - t) / 2.0, h / 2.0))
    w2 = trimesh.creation.box(extents=(w, t, h))
    w2.apply_translation((0.0, (d - t) / 2.0, h / 2.0))
    w3 = trimesh.creation.box(extents=(t, d - 2 * t, h))
    w3.apply_translation((-(w - t) / 2.0, 0.0, h / 2.0))
    w4 = trimesh.creation.box(extents=(t, d - 2 * t, h))
    w4.apply_translation(((w - t) / 2.0, 0.0, h / 2.0))
    divider = trimesh.creation.box(extents=(1.8, d - 2 * t, h - 4.0))
    divider.apply_translation((0.0, 0.0, (h - 4.0) / 2.0))
    return _concat([floor, w1, w2, w3, w4, divider])


def build_hinged_retaining_clip() -> trimesh.Trimesh:
    """Compact batch-produced retaining clip."""
    base = trimesh.creation.box(extents=(34.0, 16.0, 4.0))
    base.apply_translation((0.0, 0.0, 2.0))
    arm_l = trimesh.creation.box(extents=(4.0, 16.0, 16.0))
    arm_l.apply_translation((-15.0, 0.0, 8.0))
    arm_r = trimesh.creation.box(extents=(4.0, 16.0, 16.0))
    arm_r.apply_translation((15.0, 0.0, 8.0))
    nub_l = trimesh.creation.box(extents=(6.0, 16.0, 3.0))
    nub_l.apply_translation((-13.0, 0.0, 14.5))
    nub_r = trimesh.creation.box(extents=(6.0, 16.0, 3.0))
    nub_r.apply_translation((13.0, 0.0, 14.5))
    return _concat([base, arm_l, arm_r, nub_l, nub_r])


def build_architectural_facade_tile() -> trimesh.Trimesh:
    """Detailed architectural facade tile with multiple fragmented flat top islands."""
    base = trimesh.creation.box(extents=(76.0, 76.0, 4.0))
    base.apply_translation((0.0, 0.0, 2.0))
    parts = [base]
    for ix in (-24.0, -8.0, 8.0, 24.0):
        pilaster = trimesh.creation.box(extents=(5.0, 68.0, 8.5))
        pilaster.apply_translation((ix, 0.0, 4.25))
        parts.append(pilaster)
    for iy in (-22.0, 0.0, 22.0):
        cornice = trimesh.creation.box(extents=(68.0, 5.0, 7.0))
        cornice.apply_translation((0.0, iy, 3.5))
        parts.append(cornice)
    return _concat(parts)


HELD_OUT_SPECS: list[dict[str, Any]] = [
    {
        "id": "ho_decorative_nameplate_stepped",
        "family": "decorative_nameplate",
        "builder": build_decorative_nameplate_stepped,
        "description": "decorative nameplate with stepped flat surfaces and crisp lettering",
        "objective": "balanced",
        "support_policy": "automatic",
        "materials": ["pla", "petg"],
    },
    {
        "id": "ho_precision_sliding_cover",
        "family": "sliding_cover",
        "builder": build_precision_sliding_cover,
        "description": "precision sliding cover with dimensional mating rails",
        "objective": "precision",
        "support_policy": "strict_support_free",
        "materials": ["pla", "petg"],
    },
    {
        "id": "ho_ribbed_motor_mount",
        "family": "motor_mount",
        "builder": build_ribbed_motor_mount,
        "description": "structural ribbed motor mounting plate under mechanical load",
        "objective": "strength",
        "support_policy": "strict_support_free",
        "materials": ["pla", "petg"],
    },
    {
        "id": "ho_recessed_instrument_bezel",
        "family": "instrument_bezel",
        "builder": build_recessed_instrument_bezel,
        "description": "recessed instrument bezel with smooth visible top frame",
        "objective": "balanced",
        "support_policy": "automatic",
        "materials": ["pla", "petg"],
    },
    {
        "id": "ho_curved_aero_fairing",
        "family": "aero_fairing",
        "builder": build_curved_aero_fairing,
        "description": "lightweight curved aerodynamic fairing for RC aircraft",
        "objective": "balanced",
        "support_policy": "automatic",
        "materials": ["pla", "petg"],
    },
    {
        "id": "ho_lightweight_rib_enclosure",
        "family": "rib_enclosure",
        "builder": build_lightweight_rib_enclosure,
        "description": "thin-wall ribbed storage enclosure with internal divider",
        "objective": "balanced",
        "support_policy": "strict_support_free",
        "materials": ["pla", "petg"],
    },
    {
        "id": "ho_hinged_retaining_clip",
        "family": "retaining_clip",
        "builder": build_hinged_retaining_clip,
        "description": "batch-produced retaining clip for repeatable assembly fit",
        "objective": "balanced",
        "support_policy": "strict_support_free",
        "materials": ["pla", "petg"],
    },
    {
        "id": "ho_architectural_facade_tile",
        "family": "architectural_facade",
        "builder": build_architectural_facade_tile,
        "description": "detailed architectural facade relief tile",
        "objective": "balanced",
        "support_policy": "automatic",
        "materials": ["pla", "petg"],
    },
]


def export_held_out_manifest(out_dir: Path) -> list[dict[str, Any]]:
    """Generate and freeze all 8 held-out STL fixtures with SHA256 fingerprints."""
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest: list[dict[str, Any]] = []
    for spec in HELD_OUT_SPECS:
        mesh = spec["builder"]()
        stl_path = out_dir / f"{spec['id']}.stl"
        mesh.export(stl_path)
        sha = hashlib.sha256(stl_path.read_bytes()).hexdigest()
        manifest.append({
            "id": spec["id"],
            "family": spec["family"],
            "stl_path": str(stl_path),
            "geometry_sha256": sha,
            "triangle_count": int(len(mesh.faces)),
            "extents_mm": [round(float(x), 2) for x in mesh.extents],
            "watertight": bool(mesh.is_watertight),
            "description": spec["description"],
            "objective": spec["objective"],
            "support_policy": spec["support_policy"],
            "materials": list(spec["materials"]),
        })
    return manifest
