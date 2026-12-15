"""Threads and clearance holes.

Clearance diameters are workspace starting values for vertical holes printed
with a 0.4 mm nozzle. They are larger than a machined ISO clearance hole
because FDM holes print small. Put the chosen diameter in the design
parameters and confirm it with a test print. These numbers are not a measured
fit on your filament.
"""

from __future__ import annotations

from typing import Any

# Diameter in millimeters for a vertical printed hole.
_VERTICAL_CLEARANCE_MM = {
    3.0: {"close": 3.4, "normal": 3.6, "loose": 3.8},
    4.0: {"close": 4.5, "normal": 4.8, "loose": 5.2},
    5.0: {"close": 5.5, "normal": 5.8, "loose": 6.4},
    6.0: {"close": 6.6, "normal": 7.0, "loose": 7.4},
}


def clearance_hole_diameter(nominal_mm: float, fit: str = "normal") -> float:
    if fit not in {"close", "normal", "loose"}:
        raise ValueError("fit must be close, normal, or loose.")
    table = _VERTICAL_CLEARANCE_MM.get(float(nominal_mm))
    if table is None:
        known = ", ".join(str(int(size)) for size in _VERTICAL_CLEARANCE_MM)
        raise KeyError(f"No starting clearance for M{nominal_mm:g}. Known sizes: M{known}.")
    return table[fit]


def external_iso_thread(
    major_diameter: float,
    pitch: float,
    length: float,
    *,
    simple: bool = False,
) -> Any:
    """Printable external ISO thread: a core fused with the helical teeth.

    bd_warehouse's IsoThread is the set of thread ridges, with a small overlap
    so they can fuse to a core. `simple=True` returns only that ridge compound
    and is for a fast draft, not for export.
    """
    import build123d as bd
    from bd_warehouse.thread import IsoThread

    thread = IsoThread(
        major_diameter=major_diameter,
        pitch=pitch,
        length=length,
        external=True,
        end_finishes=("square", "chamfer"),
        interference=0.2,
        simple=simple,
    )
    if simple:
        return thread
    core = bd.Pos(0, 0, length / 2) * bd.Cylinder(thread.min_radius, length)
    return core + thread
