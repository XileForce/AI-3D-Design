"""Independent inspection of a sliced Bambu Studio 3MF.

This reader reopens the archive from disk. It does not trust a JSON receipt
written by the evaluator.
"""
from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_settings(archive: zipfile.ZipFile) -> dict[str, str]:
    found: dict[str, str] = {}
    names = {name.lower(): name for name in archive.namelist()}
    for key in ("metadata/process_overrides.json", "metadata/project_settings.config"):
        actual = names.get(key)
        if not actual:
            continue
        raw = archive.read(actual).decode("utf-8", errors="replace")
        if key.endswith(".json") or raw.lstrip().startswith("{"):
            try:
                data = json.loads(raw)
                if isinstance(data, dict):
                    found.update({str(name): str(value) for name, value in data.items()})
                    continue
            except json.JSONDecodeError:
                pass
        for line in raw.splitlines():
            if "=" not in line:
                continue
            name, value = line.split("=", 1)
            found[name.strip()] = value.strip()
    return found


def inspect_sliced_3mf(path: Path) -> dict[str, Any]:
    target = Path(path)
    if not target.is_file():
        return {"ok": False, "reason": "missing_artifact", "path": str(target)}
    if target.suffix.lower() != ".3mf":
        return {"ok": False, "reason": "not_3mf", "path": str(target)}
    digest = sha256_file(target)
    try:
        with zipfile.ZipFile(target) as archive:
            names = archive.namelist()
            gcode_files = [name for name in names if name.lower().endswith(".gcode")]
            if not gcode_files:
                return {"ok": False, "reason": "missing_gcode", "path": str(target), "sha256": digest}
            settings = _read_settings(archive)
            prediction_s = None
            filament_g = None
            support_used = None
            slice_name = next((name for name in names if name.lower().endswith("slice_info.config")), None)
            if slice_name:
                root = ET.fromstring(archive.read(slice_name))
                predictions = []
                weights = []
                supports = []
                for plate in root.iter():
                    meta = {child.attrib.get("key"): child.attrib.get("value") for child in list(plate) if child.attrib.get("key")}
                    if "prediction" in meta:
                        predictions.append(float(meta["prediction"]))
                    if "weight" in meta:
                        weights.append(float(meta["weight"]))
                    if "support_used" in meta:
                        supports.append(str(meta["support_used"]).lower() == "true")
                if predictions:
                    prediction_s = sum(predictions)
                if weights:
                    filament_g = round(sum(weights), 3)
                if supports:
                    support_used = any(supports)
            extrusion = False
            layers = 0
            for gcode_name in gcode_files:
                text = archive.read(gcode_name).decode("utf-8", errors="replace")
                if "G1" in text and "E" in text:
                    extrusion = True
                layers += text.count("; CHANGE_LAYER")
            filament_id = settings.get("filament_settings_id") or settings.get("filament_ids") or ""
            ok = prediction_s is not None and filament_g is not None and extrusion
            return {
                "ok": ok,
                "reason": None if ok else "missing_duration_or_filament_or_toolpath",
                "path": str(target),
                "sha256": digest,
                "duration_s": prediction_s,
                "filament_g": filament_g,
                "support_used": support_used,
                "layer_count": layers,
                "gcode_files": gcode_files,
                "filament_settings_id": filament_id,
                "layer_height": settings.get("layer_height"),
                "wall_loops": settings.get("wall_loops"),
                "sparse_infill_density": settings.get("sparse_infill_density"),
                "enable_support": settings.get("enable_support"),
                "ironing_type": settings.get("ironing_type"),
                "brim_type": settings.get("brim_type"),
                "printer_model": settings.get("printer_model"),
                "embedded": {
                    key: settings.get(key)
                    for key in (
                        "layer_height", "wall_loops", "sparse_infill_density",
                        "filament_settings_id", "enable_support", "ironing_type", "brim_type",
                    )
                },
            }
    except (OSError, zipfile.BadZipFile, ET.ParseError, ValueError) as exc:
        return {"ok": False, "reason": f"{type(exc).__name__}: {exc}", "path": str(target), "sha256": digest}
