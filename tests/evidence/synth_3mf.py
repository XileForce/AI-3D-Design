"""Synthetic sliced 3MF fixtures for portable CI. Not live slicer evidence."""
from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path


def write_synth_3mf(
    path: Path,
    *,
    filament: str,
    grams: float,
    duration_s: float,
    ironing: str = "no ironing",
    brim: str = "no_brim",
    support: bool = False,
    layer_height: str = "0.20",
) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    gcode = "\n".join([
        "; CHANGE_LAYER",
        "M83",
        "G1 X10 Y10 E0.40",
        "G1 X20 Y10 E0.40",
        "",
    ])
    settings = "\n".join([
        f"filament_settings_id = {filament}",
        f"layer_height = {layer_height}",
        "wall_loops = 3",
        "sparse_infill_density = 15%",
        f"ironing_type = {ironing}",
        f"brim_type = {brim}",
        f"enable_support = {'1' if support else '0'}",
        "printer_model = Bambu Lab H2D",
        "",
    ])
    slice_info = (
        '<?xml version="1.0"?>\n<config>\n  <plate>\n'
        f'    <metadata key="prediction" value="{duration_s}"/>\n'
        f'    <metadata key="weight" value="{grams}"/>\n'
        f'    <metadata key="support_used" value="{"true" if support else "false"}"/>\n'
        "  </plate>\n</config>\n"
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("Metadata/plate_1.gcode", gcode)
        archive.writestr("Metadata/project_settings.config", settings)
        archive.writestr("Metadata/slice_info.config", slice_info)
    return hashlib.sha256(path.read_bytes()).hexdigest()
