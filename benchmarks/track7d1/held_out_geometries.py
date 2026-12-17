"""New Track 7D.1 held-out meshes. These are not the Track 7D held-out families."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import trimesh

from studio.slicer import file_sha256


def _ground(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    mesh = mesh.copy()
    mesh.apply_translation((0.0, 0.0, -float(mesh.bounds[0][2])))
    return mesh


def _union(parts: list[trimesh.Trimesh]) -> trimesh.Trimesh:
    return _ground(trimesh.boolean.union(parts, engine="manifold"))


def _diff(base: trimesh.Trimesh, cutters: list[trimesh.Trimesh]) -> trimesh.Trimesh:
    return _ground(trimesh.boolean.difference([base, *cutters], engine="manifold"))


def _hinged_enclosure() -> trimesh.Trimesh:
    body = trimesh.creation.box(extents=(70.0, 46.0, 24.0))
    cavity = trimesh.creation.box(extents=(62.0, 38.0, 18.0)).apply_translation((0.0, 0.0, 4.0))
    barrel = trimesh.creation.cylinder(radius=3.0, height=46.0, sections=24).apply_transform(
        trimesh.transformations.rotation_matrix(np.pi / 2.0, [1, 0, 0])
    ).apply_translation((-32.0, 0.0, 22.0))
    return _union([_diff(body, [cavity]), barrel])


def _label_plate() -> trimesh.Trimesh:
    plate = trimesh.creation.box(extents=(90.0, 36.0, 4.0))
    recess = trimesh.creation.box(extents=(70.0, 16.0, 1.2)).apply_translation((0.0, 0.0, 2.2))
    return _diff(plate, [recess])


def _fan_duct() -> trimesh.Trimesh:
    outer = trimesh.creation.cylinder(radius=18.0, height=28.0, sections=32)
    inner = trimesh.creation.cylinder(radius=14.0, height=30.0, sections=32)
    foot = trimesh.creation.box(extents=(36.0, 8.0, 4.0)).apply_translation((0.0, 0.0, -12.0))
    return _union([_diff(outer, [inner]), foot])


def _countersunk_adapter() -> trimesh.Trimesh:
    plate = trimesh.creation.box(extents=(60.0, 30.0, 6.0))
    cutters = []
    for x in (-18.0, 18.0):
        cutters.append(trimesh.creation.cylinder(radius=2.2, height=10.0, sections=20).apply_translation((x, 0.0, 0.0)))
        cutters.append(trimesh.creation.cone(radius=5.0, height=3.0, sections=20).apply_translation((x, 0.0, 2.2)))
    return _diff(plate, cutters)


def _honeycomb_organizer() -> trimesh.Trimesh:
    tray = trimesh.creation.box(extents=(80.0, 50.0, 18.0))
    cavity = trimesh.creation.box(extents=(74.0, 44.0, 14.0)).apply_translation((0.0, 0.0, 3.0))
    shell = _diff(tray, [cavity])
    posts = []
    for x in (-22.0, 0.0, 22.0):
        for y in (-12.0, 12.0):
            posts.append(trimesh.creation.cylinder(radius=4.0, height=12.0, sections=6).apply_translation((x, y, 4.0)))
    return _union([shell, *posts])


def _knurled_knob() -> trimesh.Trimesh:
    core = trimesh.creation.cylinder(radius=12.0, height=16.0, sections=32)
    ridges = []
    for index in range(12):
        angle = index * np.pi / 6.0
        ridge = trimesh.creation.box(extents=(2.0, 6.0, 14.0)).apply_translation((15.0, 0.0, 0.0))
        ridge.apply_transform(trimesh.transformations.rotation_matrix(angle, [0, 0, 1]))
        ridges.append(ridge)
    bore = trimesh.creation.cylinder(radius=3.0, height=20.0, sections=16)
    return _diff(_union([core, *ridges]), [bore])


def _tool_rack() -> trimesh.Trimesh:
    bar = trimesh.creation.box(extents=(110.0, 22.0, 16.0))
    holes = [
        trimesh.creation.cylinder(radius=4.0, height=20.0, sections=20).apply_translation((x, 0.0, 4.0))
        for x in (-40.0, -13.0, 14.0, 40.0)
    ]
    return _diff(bar, holes)


def _sloped_cradle() -> trimesh.Trimesh:
    base = trimesh.creation.box(extents=(70.0, 40.0, 6.0))
    wedge = trimesh.creation.box(extents=(50.0, 28.0, 16.0)).apply_translation((0.0, 0.0, 8.0))
    cheek_l = trimesh.creation.box(extents=(70.0, 3.0, 18.0)).apply_translation((0.0, -18.0, 8.0))
    cheek_r = trimesh.creation.box(extents=(70.0, 3.0, 18.0)).apply_translation((0.0, 18.0, 8.0))
    return _union([base, wedge, cheek_l, cheek_r])


def _relief_panel() -> trimesh.Trimesh:
    panel = trimesh.creation.box(extents=(80.0, 55.0, 3.0))
    bars = []
    for index, y in enumerate((-16.0, 0.0, 16.0)):
        bars.append(trimesh.creation.box(extents=(50.0 - index * 8.0, 4.0, 2.5)).apply_translation((0.0, y, 2.2)))
    return _union([panel, *bars])


def _lampshade() -> trimesh.Trimesh:
    outer = trimesh.creation.cylinder(radius=28.0, height=36.0, sections=40)
    inner = trimesh.creation.cylinder(radius=25.0, height=40.0, sections=40)
    return _diff(outer, [inner])


def _modular_connector() -> trimesh.Trimesh:
    body = trimesh.creation.box(extents=(36.0, 18.0, 14.0))
    tongue = trimesh.creation.box(extents=(12.0, 8.0, 6.0)).apply_translation((22.0, 0.0, 0.0))
    socket = trimesh.creation.box(extents=(10.0, 9.0, 7.0)).apply_translation((-16.0, 0.0, 0.0))
    return _diff(_union([body, tongue]), [socket])


def _tapered_spacer() -> trimesh.Trimesh:
    cone = trimesh.creation.cone(radius=16.0, height=22.0, sections=32)
    bore = trimesh.creation.cylinder(radius=4.0, height=26.0, sections=20)
    return _diff(cone, [bore])


def _builders() -> dict[str, Any]:
    return {
        "hinged_instrument_enclosure": _hinged_enclosure,
        "recessed_label_plate": _label_plate,
        "curved_fan_duct": _fan_duct,
        "countersunk_mounting_adapter": _countersunk_adapter,
        "honeycomb_storage_organizer": _honeycomb_organizer,
        "knurled_adjustment_knob": _knurled_knob,
        "socket_tool_rack": _tool_rack,
        "sloped_electronics_cradle": _sloped_cradle,
        "decorative_relief_panel": _relief_panel,
        "hollow_curved_lampshade": _lampshade,
        "multipart_modular_connector": _modular_connector,
        "tapered_mechanical_spacer": _tapered_spacer,
    }


def build_track7d1_held_out(root: Path) -> list[dict[str, Any]]:
    root.mkdir(parents=True, exist_ok=True)
    rows = []
    for name, builder in _builders().items():
        mesh = builder()
        path = root / f"{name}.stl"
        mesh.export(path)
        rows.append({
            "name": name,
            "path": str(path),
            "triangle_count": int(len(mesh.faces)),
            "extents_mm": [round(float(v), 3) for v in (mesh.extents)],
            "watertight": bool(mesh.is_watertight),
            "sha256": file_sha256(path),
        })
    return rows
