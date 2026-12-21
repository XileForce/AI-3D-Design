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


def _finite_positive(value: Any) -> bool:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    return number == number and number > 0 and number != float("inf")


def gcode_has_positive_extrusion(text: str) -> dict[str, Any]:
    """Count actual positive extrusion moves. Comments are not toolpaths."""
    e_absolute = True
    position = 0.0
    extrusion_moves = 0
    retractions = 0
    layers = 0
    for raw in text.splitlines():
        stripped = raw.strip()
        if stripped.startswith(";") and "CHANGE_LAYER" in stripped.upper().replace(" ", "_"):
            layers += 1
        line = raw.partition(";")[0].strip()
        if not line:
            continue
        op = line.split(None, 1)[0].upper()
        if op == "M82":
            e_absolute = True
            continue
        if op == "M83":
            e_absolute = False
            continue
        if op not in {"G0", "G1"}:
            if op == "G92" and "E" in line.upper():
                fields = {part[0].upper(): part[1:] for part in line.split()[1:] if part}
                try:
                    position = float(fields.get("E", position))
                except ValueError:
                    return {"ok": False, "reason": "malformed_g92", "extrusion_moves": extrusion_moves}
            continue
        fields = {}
        for part in line.split()[1:]:
            if part and part[0].upper() in "XYZEF":
                fields[part[0].upper()] = part[1:]
        if "E" not in fields:
            continue
        try:
            e_val = float(fields["E"])
        except ValueError:
            return {"ok": False, "reason": "malformed_e", "extrusion_moves": extrusion_moves}
        if e_val != e_val or e_val in {float("inf"), float("-inf")}:
            return {"ok": False, "reason": "nonfinite_e", "extrusion_moves": extrusion_moves}
        delta = e_val - position if e_absolute else e_val
        if e_absolute:
            position = e_val
        else:
            position += e_val
        moving = any(axis in fields for axis in "XY")
        if delta > 1e-7 and moving:
            extrusion_moves += 1
        elif delta < -1e-7:
            retractions += 1
    return {
        "ok": extrusion_moves > 0,
        "reason": None if extrusion_moves > 0 else "no_positive_extrusion",
        "extrusion_moves": extrusion_moves,
        "retractions": retractions,
        "layers": layers,
    }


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
            if prediction_s is not None and not _finite_positive(prediction_s):
                return {"ok": False, "reason": "nonfinite_or_negative_duration", "path": str(target), "sha256": digest}
            if filament_g is not None and not _finite_positive(filament_g):
                return {"ok": False, "reason": "nonfinite_or_negative_filament", "path": str(target), "sha256": digest}
            extrusion_moves = 0
            layers = 0
            retractions = 0
            for gcode_name in gcode_files:
                text = archive.read(gcode_name).decode("utf-8", errors="replace")
                parsed = gcode_has_positive_extrusion(text)
                if parsed.get("reason") in {"malformed_g92", "malformed_e", "nonfinite_e"}:
                    return {"ok": False, "reason": parsed["reason"], "path": str(target), "sha256": digest}
                extrusion_moves += int(parsed.get("extrusion_moves") or 0)
                retractions += int(parsed.get("retractions") or 0)
                layers += int(parsed.get("layers") or 0)
            filament_id = settings.get("filament_settings_id") or settings.get("filament_ids") or ""
            if not settings.get("layer_height") or not filament_id:
                return {
                    "ok": False,
                    "reason": "missing_profile_or_filament",
                    "path": str(target),
                    "sha256": digest,
                    "filament_settings_id": filament_id,
                }
            ok = prediction_s is not None and filament_g is not None and extrusion_moves > 0
            return {
                "ok": ok,
                "reason": None if ok else "missing_duration_or_filament_or_toolpath",
                "extrusion_moves": extrusion_moves,
                "retractions": retractions,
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
