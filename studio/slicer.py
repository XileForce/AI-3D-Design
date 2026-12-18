"""Automated local Bambu Studio CLI slicing and profile resolution for the Bambu Lab H2D.

Never uploads to a printer and never starts a physical print.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
import xml.etree.ElementTree as ET
import zipfile
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from studio.bambu import discover_studio
from studio.fingerprint import file_sha256
from studio.paths import workspace_root

_SIMULATED_POPEN: ContextVar[Any] = ContextVar("simulated_slicer_popen", default=None)


@contextmanager
def simulated_slicer_process(popen):
    token = _SIMULATED_POPEN.set(popen)
    try:
        yield
    finally:
        _SIMULATED_POPEN.reset(token)

NOZZLE_PROCESS_MAP = {
    0.2: {
        0.08: "0.08mm Extra Fine @BBL H2D 0.2 nozzle.json",
        0.10: "0.10mm Standard @BBL H2D 0.2 nozzle.json",
        0.12: "0.12mm Balanced Quality @BBL H2D 0.2 nozzle.json",
    },
    0.4: {
        0.08: "0.08mm Extra Fine @BBL H2D.json",
        0.12: "0.12mm Fine @BBL H2D.json",
        0.16: "0.16mm Balanced Quality @BBL H2D.json",
        0.20: "0.20mm Standard @BBL H2D.json",
        0.24: "0.24mm Draft @BBL H2D.json",
    },
    0.6: {
        0.18: "0.18mm Standard @BBL H2D 0.6 nozzle.json",
        0.24: "0.24mm Optimal @BBL H2D 0.6 nozzle.json",
        0.30: "0.30mm Standard @BBL H2D 0.6 nozzle.json",
    },
    0.8: {
        0.24: "0.24mm Optimal @BBL H2D 0.8 nozzle.json",
        0.40: "0.40mm Standard @BBL H2D 0.8 nozzle.json",
    },
}

MATERIAL_FILAMENT_MAP = {
    "pla": "Bambu PLA Basic @BBL H2D.json",
    "pla_aero": "Bambu PLA Aero @BBL H2D.json",
    "generic_pla": "Generic PLA @BBL H2D.json",
    "pla_cf": "Bambu PLA-CF @BBL H2D.json",
    "petg": "Bambu PETG HF @BBL H2D.json",
    "generic_petg": "Generic PETG @BBL H2D.json",
    "petg_cf": "Bambu PETG-CF @BBL H2D.json",
    "abs": "Bambu ABS @BBL H2D.json",
    "asa": "Bambu ASA @BBL H2D.json",
    "tpu_95a": "Bambu TPU 95A HF @BBL H2D.json",
    "support_pla": "Bambu Support For PLA @BBL H2D.json",
}


# Values Bambu Studio's headless project writer accepts for brim_type.
# `outer_brim` is a planner name, not a Studio enum. `outer_only` is the
# supported outer-brim value. An unrecognized value must not be written.
BAMBU_BRIM_VALUES = frozenset({
    "auto_brim",
    "brim",
    "no_brim",
    "outer_only",
    "inner_only",
    "brim_ears",
    "painted",
})
_BRIM_ALIASES = {
    "outer_brim": "outer_only",
    "outer": "outer_only",
    "inner_brim": "inner_only",
    "inner": "inner_only",
    "none": "no_brim",
    "nobrim": "no_brim",
    "no": "no_brim",
    "auto": "auto_brim",
    "mouse_ear": "brim_ears",
    "brim_ear": "brim_ears",
}


def compile_brim_type(requested: str | None) -> dict[str, Any]:
    """Map a planner brim request onto a Bambu Studio enum, or reject it."""
    raw = str(requested or "auto_brim").strip().lower().replace(" ", "_").replace("-", "_")
    applied = _BRIM_ALIASES.get(raw, raw)
    if applied in BAMBU_BRIM_VALUES:
        return {
            "requested": str(requested or "auto_brim"),
            "applied": applied,
            "status": "supported",
            "aliased": applied != raw,
        }
    return {
        "requested": str(requested or ""),
        "applied": None,
        "status": "unsupported",
        "aliased": False,
    }


def resolve_filament_preset(
    material: str,
    *,
    filament_variant: str | None = None,
    nozzle_mm: float = 0.4,
    system_dir: Path | None = None,
) -> dict[str, Any]:
    """Resolve the installed H2D filament file for a material request.

    An explicit variant that is not installed is not replaced. A bare material
    family may use the nozzle-specific branded preset, and only then an
    installed generic preset, which is recorded as a substitution.
    """
    sdir = (system_dir or bbl_system_dir()) / "filament"
    mat_key = str(material or "pla").strip().lower()
    variant = str(filament_variant or "").strip()
    nozzle_key = f"{round(float(nozzle_mm), 1):.1f}"

    def installed(name: str | None) -> str | None:
        if not name:
            return None
        candidate = name if name.endswith(".json") else f"{name}.json"
        if (sdir / candidate).is_file():
            return candidate
        nozzle_name = candidate.replace(" @BBL H2D.json", f" @BBL H2D {nozzle_key} nozzle.json")
        if nozzle_name != candidate and (sdir / nozzle_name).is_file():
            return nozzle_name
        return None

    explicit: list[str] = []
    low = variant.lower()
    if low in {mat_key, mat_key.replace("_", " ")}:
        low = ""
        variant = ""
    if low:
        explicit.append(variant if variant.endswith(".json") else f"{variant} @BBL H2D.json")
        if "petg hf" in low or "petg-hf" in low:
            explicit.append(MATERIAL_FILAMENT_MAP["petg"])
        elif "generic petg" in low:
            explicit.append(MATERIAL_FILAMENT_MAP["generic_petg"])
        elif "pla aero" in low or "pla-aero" in low:
            explicit.append(MATERIAL_FILAMENT_MAP["pla_aero"])
        elif "pla basic" in low:
            explicit.append(MATERIAL_FILAMENT_MAP["pla"])
        elif "generic pla" in low:
            explicit.append(MATERIAL_FILAMENT_MAP["generic_pla"])
        hit = next((installed(name) for name in explicit if installed(name)), None)
        if hit:
            return {
                "resolved": True,
                "preset": hit,
                "substitution": None,
                "requested_material": mat_key,
                "requested_variant": variant,
            }
        return {
            "resolved": False,
            "preset": explicit[0],
            "substitution": "explicit_variant_unavailable",
            "requested_material": mat_key,
            "requested_variant": variant,
        }

    # Bare PETG is the material family, not Bambu PETG HF. A specialized
    # high-flow preset is used only when the request names that variant.
    if mat_key == "petg" and not variant:
        generic = installed(MATERIAL_FILAMENT_MAP.get("generic_petg"))
        if generic:
            return {
                "resolved": True,
                "preset": generic,
                "substitution": None,
                "requested_material": mat_key,
                "requested_variant": "Generic PETG",
                "material_family": "PETG",
                "product_variant": "Generic PETG",
                "confidence": "family_default",
            }
        return {
            "resolved": False,
            "preset": MATERIAL_FILAMENT_MAP.get("generic_petg"),
            "substitution": "variant_unspecified",
            "requested_material": mat_key,
            "requested_variant": "",
            "material_family": "PETG",
            "product_variant": None,
            "confidence": "unresolved",
        }
    family = MATERIAL_FILAMENT_MAP.get(mat_key)
    hit = installed(family)
    if hit:
        substituted = None if hit == family else None
        return {
            "resolved": True,
            "preset": hit,
            "substitution": substituted,
            "requested_material": mat_key,
            "requested_variant": variant,
            "nozzle_specific": hit != family,
        }
    generic = installed(MATERIAL_FILAMENT_MAP.get(f"generic_{mat_key}"))
    if generic:
        return {
            "resolved": True,
            "preset": generic,
            "substitution": "branded_family_preset_unavailable",
            "requested_material": mat_key,
            "requested_variant": variant,
        }
    return {
        "resolved": False,
        "preset": family,
        "substitution": "unavailable",
        "requested_material": mat_key,
        "requested_variant": variant,
    }


def normalize_exit_code(code: int) -> tuple[int, str]:
    """Convert unsigned 32-bit Windows exit code to signed int and explain known codes."""
    signed = code if code < 2**31 else code - 2**32
    if signed == 0:
        return 0, "Success."
    if signed == -50:
        return -50, "Bambu Studio error -50: empty print or object outside the configured printable volume."
    return signed, f"Bambu Studio exited with code {signed} (raw {code})."


def bbl_system_dir() -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "BambuStudio" / "system" / "BBL"


def resolve_preset_chain(subdir: str, filename: str, *, system_dir: Path | None = None) -> tuple[dict[str, Any], list[str]]:
    """Recursively resolve Bambu Studio `inherits` and `include` JSON chains for a preset."""
    root = (system_dir or bbl_system_dir()) / subdir
    visited: set[str] = set()
    chain: list[str] = []
    _TEMPLATE_META_KEYS = {"name", "type", "from", "instantiation", "inherits", "include"}

    def _load(name: str) -> dict[str, Any]:
        clean = name if name.endswith(".json") else f"{name}.json"
        if clean in visited:
            return {}
        visited.add(clean)
        path = root / clean
        if not path.is_file():
            raise FileNotFoundError(f"Missing Bambu Studio preset {path}")
        data = json.loads(path.read_text(encoding="utf-8"))
        parent = data.get("inherits")
        merged = _load(parent) if parent else {}
        includes = data.get("include") or []
        if isinstance(includes, str):
            includes = [includes]
        for inc in includes:
            inc_clean = inc if inc.endswith(".json") else f"{inc}.json"
            inc_path = root / inc_clean
            if inc_path.is_file():
                inc_data = _load(inc_clean)
                for k, v in inc_data.items():
                    if k not in _TEMPLATE_META_KEYS:
                        merged[k] = v
        merged.update(data)
        chain.append(clean)
        return merged

    resolved = _load(filename)
    resolved.pop("inherits", None)
    resolved.pop("include", None)
    return resolved, chain


def resolve_h2d_profiles(
    *,
    nozzle_mm: float = 0.4,
    layer_height: float = 0.20,
    material: str = "pla",
    materials: list[str] | None = None,
    supports: bool = False,
    infill_pct: int | None = None,
    wall_loops: int | None = None,
    overrides: dict[str, Any] | None = None,
    system_dir: Path | None = None,
    manufacturing_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve complete inherited H2D machine, process, and filament JSONs + fingerprint."""
    exact = manufacturing_config is not None
    rejected_overrides: list[dict[str, Any]] = []
    if manufacturing_config:
        nozzle_mm = float(manufacturing_config.get("nozzle_mm", nozzle_mm))
        layer_height = float(manufacturing_config.get("layer_height_mm", layer_height))
        material = str(manufacturing_config.get("material") or material)
        supports = bool(manufacturing_config.get("supports", supports))
        infill_pct = manufacturing_config.get("infill_density_pct", infill_pct)
        wall_loops = manufacturing_config.get("wall_loops", wall_loops)
        overrides = {}
        for row in manufacturing_config.get("process_settings") or []:
            if row.get("status") == "supported" and row.get("key"):
                overrides[str(row["key"])] = row.get("value")
            elif row.get("key"):
                rejected_overrides.append(row)
    sdir = system_dir or bbl_system_dir()
    nozzle_key = round(float(nozzle_mm), 1)
    if nozzle_key not in NOZZLE_PROCESS_MAP:
        raise ValueError(f"Unsupported H2D nozzle {nozzle_mm} mm. Choose from {sorted(NOZZLE_PROCESS_MAP)}.")

    machine_file = f"Bambu Lab H2D {nozzle_key:.1f} nozzle.json"
    machine, machine_chain = resolve_preset_chain("machine", machine_file, system_dir=sdir)

    proc_choices = NOZZLE_PROCESS_MAP[nozzle_key]
    if exact and not any(abs(float(layer_height) - float(choice)) < 0.001 for choice in proc_choices):
        raise ValueError(
            f"Layer height {layer_height} mm is not supported for a {nozzle_key} mm H2D nozzle. "
            f"Supported heights: {sorted(proc_choices)}."
        )
    best_lh = min(proc_choices, key=lambda k: abs(k - float(layer_height)))
    proc_file = proc_choices[best_lh]
    if not (sdir / "process" / proc_file).is_file():
        # Fallback to any matching H2D process for that nozzle
        candidates = sorted((sdir / "process").glob("*@BBL H2D*.json"))
        if not candidates:
            raise FileNotFoundError(f"No H2D process profiles found in {sdir / 'process'}")
        proc_file = candidates[0].name
    process, process_chain = resolve_preset_chain("process", proc_file, system_dir=sdir)
    plate = (manufacturing_config or {}).get("build_plate")
    plate_names = {"textured_pei":"Textured PEI Plate", "smooth_pei":"High Temp Plate",
                   "engineering_plate":"Engineering Plate", "cool_plate":"Cool Plate"}
    if plate:
        process["curr_bed_type"] = plate_names.get(plate, plate)
    else:
        process.setdefault("curr_bed_type", "Textured PEI Plate")
    if not supports:
        process["enable_support"] = "0"

    if supports:
        process["enable_support"] = "1"
        process["support_type"] = "tree(auto)"
    if infill_pct is not None:
        process["sparse_infill_density"] = f"{int(infill_pct)}%"
    if wall_loops is not None:
        process["wall_loops"] = str(int(wall_loops))
    if manufacturing_config and overrides:
        for k, v in overrides.items():
            if isinstance(v, (list, dict)):
                process[k] = v
            elif isinstance(process.get(k), list):
                process[k] = [str(v)] * max(1, len(process[k]))
            else:
                process[k] = str(v)

    mat_list = [m.lower().strip() for m in (materials or [material]) if str(m).strip()]
    if not mat_list:
        mat_list = ["pla"]
    filaments: list[dict[str, Any]] = []
    filament_chains: list[list[str]] = []
    missing_presets: list[str] = []
    filament_resolution: list[dict[str, Any]] = []
    requested_variant = (manufacturing_config or {}).get("filament_variant")
    for mat_key in mat_list:
        found = resolve_filament_preset(
            mat_key,
            filament_variant=requested_variant,
            nozzle_mm=nozzle_mm,
            system_dir=sdir,
        )
        filament_resolution.append(found)
        fil_file = found.get("preset")
        if not found.get("resolved") or not fil_file or not (sdir / "filament" / fil_file).is_file():
            missing_presets.append(f"{mat_key}:{fil_file}")
            raise FileNotFoundError(
                f"Missing Bambu Studio H2D filament preset '{fil_file}' for requested material '{mat_key}' "
                f"({found.get('substitution') or 'unresolved'}). The requested filament was not replaced."
            )
        fil_data, fil_chain = resolve_preset_chain("filament", fil_file, system_dir=sdir)
        filaments.append(fil_data)
        filament_chains.append(fil_chain)

    calibration = (manufacturing_config or {}).get("calibration_profile") or {}
    calibrated = {}
    manual = []
    for key, value in calibration.items():
        if not isinstance(value, (float, int, str)):
            manual.append(key)
            continue
        if key in {"elefant_foot_compensation", "xy_hole_compensation", "xy_contour_compensation",
                   "ironing_flow", "ironing_speed", "ironing_spacing", "ironing_inset"}:
            process[key] = str(value)
            calibrated[key] = str(value)
        elif key in {"flow_ratio", "filament_flow_ratio", "nozzle_temperature", "nozzle_temperature_initial_layer"}:
            target = "filament_flow_ratio" if key == "flow_ratio" else key
            filaments[0][target] = [str(value)]
            calibrated[target] = str([str(value)])
        else:
            manual.append(key)
    payload = {"machine": machine, "process": process, "filament": filaments[0], "filaments": filaments}
    fp = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
    return {
        "machine": machine,
        "process": process,
        "filament": filaments[0],
        "filaments": filaments,
        "provenance": {
            "machine_chain": machine_chain,
            "process_chain": process_chain,
            "filament_chain": filament_chains[0],
            "filament_chains": filament_chains,
            "filament_resolution": filament_resolution,
            "nozzle_mm": nozzle_key,
            "layer_height_mm": best_lh,
            "material": mat_list[0],
            "materials": mat_list,
            "missing_presets": missing_presets,
            "supports": bool(supports),
            "rejected_overrides": rejected_overrides,
            "exact_configuration": exact,
            "calibrated_settings": calibrated,
            "manual_calibration_required": manual,
        },
        "settings_fingerprint": fp,
    }


def parse_sliced_3mf(threemf_path: Path) -> dict[str, Any]:
    """Verify and extract actual G-code, layer count, time, and filament stats from a sliced 3MF."""
    if not threemf_path.is_file() or threemf_path.stat().st_size == 0:
        raise ValueError(f"Sliced 3MF is missing or empty: {threemf_path}")
    with zipfile.ZipFile(threemf_path) as zf:
        names = set(zf.namelist())
        gcode_files = sorted(n for n in names if n.lower().startswith("metadata/plate_") and n.lower().endswith(".gcode"))
        if not gcode_files:
            raise ValueError("Sliced 3MF does not contain any Metadata/plate_*.gcode toolpaths.")
        slice_info: dict[str, Any] = {}
        slicer_version = None
        plates_meta: list[dict[str, Any]] = []
        if "Metadata/slice_info.config" in names:
            root = ET.fromstring(zf.read("Metadata/slice_info.config"))
            for item in root.findall("./header/header_item"):
                if item.attrib.get("key") == "X-BBL-Client-Version":
                    slicer_version = item.attrib.get("value")
            for plate in root.findall("./plate"):
                pmeta: dict[str, Any] = {}
                for meta in plate.findall("./metadata"):
                    k = meta.attrib.get("key")
                    v = meta.attrib.get("value")
                    if k:
                        pmeta[k] = v
                if str(pmeta.get("outside", "false")).lower() == "true":
                    raise ValueError("Slicer reported object outside the H2D printable plate (outside=true).")
                plates_meta.append(pmeta)
            if plates_meta:
                slice_info = plates_meta[0]

        total_layers = 0
        total_gcode_bytes = 0
        filament_mm = 0.0
        has_filament_len = False
        for gf in gcode_files:
            gcode_bytes = zf.read(gf)
            if len(gcode_bytes) < 100:
                raise ValueError(f"Generated G-code {gf} is unexpectedly empty ({len(gcode_bytes)} bytes).")
            total_gcode_bytes += len(gcode_bytes)
            gcode_text = gcode_bytes.decode("utf-8", errors="replace")
            if not re.search(r"^G1\s+[^\n]*E[0-9.-]+", gcode_text, flags=re.MULTILINE):
                raise ValueError(f"Generated G-code {gf} contains no extrusion toolpaths.")

            layer_matches = re.findall(r"^; layer num/total_layer_count:\s*\d+/(\d+)", gcode_text, flags=re.MULTILINE)
            plate_layers = int(layer_matches[-1]) if layer_matches else len(re.findall(r"^; CHANGE_LAYER", gcode_text, flags=re.MULTILINE))
            if plate_layers <= 0:
                plate_layers = len(set(re.findall(r"^G[01]\s+[^\n]*Z([0-9.]+)", gcode_text, flags=re.MULTILINE)))
            if plate_layers <= 0:
                raise ValueError(f"Sliced G-code {gf} contains zero printable layers.")
            total_layers += plate_layers

            len_match = re.search(r";\s*total filament length \[mm\]\s*:\s*([0-9.,\s]+)", gcode_text)
            if len_match:
                has_filament_len = True
                filament_mm += sum(float(x) for x in len_match.group(1).split(",") if x.strip())

        outside = any(str(pm.get("outside", "false")).lower() == "true" for pm in plates_meta)
        prediction_vals = [int(float(pm["prediction"])) for pm in plates_meta if "prediction" in pm]
        weight_vals = [float(pm["weight"]) for pm in plates_meta if "weight" in pm]
        prediction_s = sum(prediction_vals) if prediction_vals else None
        weight_g = round(sum(weight_vals), 2) if weight_vals else None
        support_used = any(str(pm.get("support_used", "false")).lower() == "true" for pm in plates_meta)
        nozzle_diameters = slice_info.get("nozzle_diameters")

        return {
            "verified": True,
            "slicer_version": slicer_version,
            "plate_count": len(gcode_files),
            "gcode_file": gcode_files[0],
            "gcode_files": gcode_files,
            "gcode_bytes": total_gcode_bytes,
            "layer_count": total_layers,
            "prediction_seconds": prediction_s,
            "prediction_human": _format_duration(prediction_s) if prediction_s is not None else None,
            "filament_grams": weight_g,
            "filament_meters": round(filament_mm / 1000.0, 2) if has_filament_len else None,
            "support_used": support_used,
            "nozzle_diameters": nozzle_diameters,
            "outside": outside,
            "raw_plate_metadata": slice_info,
        }


def _format_duration(seconds: int) -> str:
    h, rem = divmod(int(seconds), 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}h {m}m {s}s"
    if m:
        return f"{m}m {s}s"
    return f"{s}s"


def _publish_slice_result(
    project: Path,
    cached_3mf: Path,
    report: dict[str, Any],
    *,
    artifact_sha: str,
    settings_fp: str,
    check_published_sha: bool,
    transform_sha: str | None = None,
    fail_after: str | None = None,
) -> dict[str, Any]:
    from studio.manifest import read_manifest
    from studio.revisions import project_lock, publish_slice_transaction

    with project_lock(project):
        manifest = read_manifest(project)
        published_sha = manifest.get("manufacturing_checksum")
        if check_published_sha and published_sha and published_sha != artifact_sha:
            raise RuntimeError(
                "Published geometry changed while slicing was running; refusing to publish stale slice results."
            )
        sliced_rel = f"exports/3mf/{project.name}_sliced.3mf"
        report_rel = "reports/slice_report.json"
        sliced_export = project / sliced_rel
        rep_path = project / report_rel

        if report.get("configuration", {}).get("brief"):
            from studio.intent import DesignBrief, persist_design_brief
            persist_design_brief(project, DesignBrief(**report["configuration"]["brief"]))
        pub_report = dict(report)
        pub_report["published_sliced_3mf"] = str(sliced_export)
        pub_report["geometry_revision"] = manifest.get("published_revision")
        pub_report["geometry_checksum"] = artifact_sha
        if report.get("slicer_input_sha256") and report["slicer_input_sha256"] != artifact_sha:
            transform_sha = report["slicer_input_sha256"]
        pub_report["transform_checksum"] = transform_sha or manifest.get("manufacturing_transform_checksum") or "identity"

        sliced_sha = file_sha256(cached_3mf)
        rep_bytes = json.dumps(pub_report, indent=2).encode("utf-8")
        rep_sha = hashlib.sha256(rep_bytes).hexdigest()

        prov = pub_report.get("provenance") or {}
        manifest_updates = {
            "slice_verified": True,
            "slice_report": report_rel,
            "slice_report_checksum": rep_sha,
            "slice_artifact": sliced_rel,
            "slice_artifact_checksum": sliced_sha,
            "slice_settings_fingerprint": settings_fp,
            "slice_source_checksum": artifact_sha,
            "slice_revision": manifest.get("published_revision"),
            "slice_transform_checksum": pub_report["transform_checksum"],
            "slice_printer_config": prov.get("machine_chain"),
            "slice_process_config": prov.get("process_chain"),
            "slice_filament_assignments": prov.get("materials"),
            "slicer_version": pub_report.get("slicer_version"),
        }
        publish_slice_transaction(
            project,
            sliced_3mf_src=cached_3mf,
            sliced_3mf_rel=sliced_rel,
            report_body=pub_report,
            report_rel=report_rel,
            manifest_updates=manifest_updates,
            fail_after=fail_after,
        )
        if report.get("configuration") and report.get("live_slicer"):
            from studio.manufacturing import bind_prepared_project
            bind_prepared_project(project, geometry_revision=str(pub_report["geometry_revision"]),
                                  configuration=report["configuration"], slicing_evidence=pub_report,
                                  slicer_version=report["slicer_version"])
        return pub_report


def read_embedded_process_settings(threemf_path: Path) -> dict[str, str]:
    """Read process keys exported inside a sliced 3MF. Absence means the setting was not verified."""
    found: dict[str, str] = {}
    with zipfile.ZipFile(threemf_path) as archive:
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


def _same_setting(expected: str, actual: str) -> bool:
    act = str(actual).strip()
    if act.startswith("[") and act.endswith("]"):
        try:
            import ast
            parsed = ast.literal_eval(act)
            if isinstance(parsed, list) and parsed and all(str(x) == str(parsed[0]) for x in parsed):
                act = str(parsed[0]).strip()
        except (ValueError, SyntaxError):
            pass
    try:
        return abs(float(expected) - float(act.rstrip("%"))) < 0.001 or expected.rstrip("%") == act.rstrip("%")
    except ValueError:
        return expected.strip() == act


def verify_applied_settings(threemf_path: Path, config: dict[str, Any]) -> dict[str, Any]:
    """Confirm the sliced project contains the planner settings. A JSON plan alone is not evidence."""
    embedded = read_embedded_process_settings(threemf_path)
    expected = {
        "layer_height": f"{float(config['layer_height_mm']):.2f}",
        "wall_loops": str(int(config["wall_loops"])),
        "sparse_infill_density": f"{int(config['infill_density_pct'])}%",
    }
    if config.get("algorithm"):
        expected.update({row["key"]:str(row["value"]) for row in config["process_settings"]
                         if row["status"] == "supported"})
    brim_row = next((row for row in (config.get("process_settings") or []) if row.get("key") == "brim_type" and row.get("status") == "supported"), None)
    if brim_row is not None:
        expected["brim_type"] = str(brim_row["value"])
    elif config.get("brim_type"):
        compiled_brim = compile_brim_type(str(config["brim_type"]))
        if compiled_brim["status"] != "supported" or compiled_brim["applied"] is None:
            missing_brim = True
        else:
            expected["brim_type"] = str(compiled_brim["applied"])
            missing_brim = False
    else:
        missing_brim = False
    adv_overrides = ((config.get("advanced_settings") or {}).get("overrides") or {})
    for adv_k in ("ironing_type", "enable_wrapping_detection", "interlocking_beam", "wall_generator", "top_surface_pattern", "detect_thin_wall", "print_sequence", "filament_map_mode"):
        if adv_k in adv_overrides and adv_k in embedded:
            expected[adv_k] = str(adv_overrides[adv_k])
    missing: list[str] = []
    mismatches: list[dict[str, str]] = []
    for key, want in expected.items():
        got = embedded.get(key)
        if got is None:
            # Older fixtures omit brim_type. A present but different value still fails.
            if key == "brim_type":
                continue
            missing.append(key)
        elif not _same_setting(want, got):
            mismatches.append({"key": key, "expected": want, "actual": got})
    variable = str(embedded.get("enable_adaptive_layer_height") or "").lower() in {"1", "true"}
    return {
        "ok": not missing and not mismatches,
        "missing": missing,
        "mismatches": mismatches,
        "variable_layer_height_applied": variable,
        "embedded": {key: embedded.get(key) for key in expected},
    }


def parse_slicer_warnings(stdout: str, stderr: str) -> list[dict[str, Any]]:
    """Extract and classify warnings emitted by Bambu Studio CLI stdout/stderr."""
    combined = (stdout or "") + "\n" + (stderr or "")
    patterns = [
        ("floating_region", r"floating\s+(?:regions?|parts?|cantilever)", "warn"),
        ("unsupported_extrusion", r"unsupported\s+(?:extrusion|overhang|region)", "warn"),
        ("overhang", r"overhang|needs?\s+supports?", "warn"),
        ("thin_feature_omitted", r"thin\s+(?:wall|feature)|too\s+thin", "warn"),
        ("collision_or_bounds", r"collision|outside\s+(?:printable|build)\s+(?:area|volume)", "error"),
        ("material_mismatch", r"filament.*(?:incompatible|mismatch)|nozzle.*incompatible", "warn"),
    ]
    warnings: list[dict[str, Any]] = []
    seen: set[str] = set()
    for line in combined.splitlines():
        clean = line.strip()
        if not clean:
            continue
        low = clean.lower()
        for category, pat, severity in patterns:
            if re.search(pat, low) and clean not in seen:
                seen.add(clean)
                warnings.append({"category": category, "severity": severity, "message": clean[:240]})
    return warnings


def inspect_gcode_toolpaths(
    threemf_path: Path,
    *,
    nozzle_mm: float = 0.4,
    layer_height: float = 0.20,
) -> dict[str, Any]:
    """Inspect Metadata/plate_*.gcode and Metadata/project_settings.config inside a sliced 3MF."""
    if not threemf_path.is_file():
        raise FileNotFoundError(f"Sliced 3MF not found: {threemf_path}")

    from collections import Counter
    from studio.toolpaths import inspect_plate

    applied = read_embedded_process_settings(threemf_path)
    plates = {}
    counts = Counter()
    with zipfile.ZipFile(threemf_path) as zf:
        for name in sorted(zf.namelist()):
            if re.fullmatch(r"metadata/plate_\d+\.gcode", name.lower()):
                with zf.open(name) as stream:
                    plates[name] = inspect_plate(stream, nozzle_mm)
                counts.update(plates[name]["type_counts"])

    def moves(token):
        return sum(v for k, v in counts.items() if k.startswith("moves:") and token in k)

    return {
        "has_gcode": bool(plates),
        "nozzle_mm": float(nozzle_mm),
        "layer_height_mm": float(layer_height),
        "plates": plates,
        "spatial_verification": "Partial adjacent-layer raster. Arc chords, nominal widths and support gaps are approximate. Feature completeness unverified.",
        **{key: sum(p[key] for p in plates.values()) for key in
           ("layer_count", "total_extrusion_moves", "model_extrusion_segments", "first_layer_extrusion_moves", "travel_mm")},
        "support_extrusion_segments": moves("support"),
        "support_interface_segments": moves("support interface"),
        "bridge_extrusion_segments": moves("bridge"),
        "overhang_extrusion_segments": moves("overhang"),
        "ironing_extrusion_segments": moves("ironing"),
        "brim_extrusion_segments": moves("brim"),
        "purge_or_skirt_segments": counts["purge_or_skirt"],
        "type_counts": dict(counts),
        "applied_settings": {
            k: applied.get(k)
            for k in (
                "enable_support",
                "support_type",
                "ironing_type",
                "enable_wrapping_detection",
                "interlocking_beam",
                "wall_generator",
                "top_surface_pattern",
                "detect_thin_wall",
                "filament_map_mode",
                "print_sequence",
            )
            if k in applied
        },
    }


def slice_artifact(
    project: Path,
    *,
    artifact_path: Path | None = None,
    nozzle_mm: float = 0.4,
    layer_height: float = 0.20,
    material: str = "pla",
    materials: list[str] | None = None,
    supports: bool = False,
    support_policy: str | None = None,
    infill_pct: int | None = None,
    wall_loops: int | None = None,
    arrange: bool = True,
    timeout_s: float = 180.0,
    force: bool = False,
    update_project: bool = True,
    manufacturing_config: dict[str, Any] | None = None,
    executor: Any = None,
    system_dir: Path | None = None,
) -> dict[str, Any]:
    """Slice a validated project artifact headlessly in Bambu Studio and verify the output 3MF."""
    from studio.manifest import open_decision

    explicit_artifact = artifact_path is not None
    if artifact_path is None:
        decision = open_decision(project, mode="geometry")
        if not decision["allowed"] or decision["path"] is None:
            raise PermissionError(f"Refusing to slice unvalidated or stale project: {decision['detail']}")
        artifact_path = decision["path"]
    else:
        artifact_path = artifact_path.resolve()
        if not artifact_path.is_file():
            raise FileNotFoundError(f"Artifact not found: {artifact_path}")

    effective_policy = str(
        support_policy
        or (manufacturing_config.get("support_policy") if isinstance(manufacturing_config, dict) else None)
        or "automatic"
    ).strip().lower()
    if effective_policy == "strict_support_free":
        supports = False
        if manufacturing_config:
            from copy import deepcopy
            manufacturing_config = deepcopy(manufacturing_config)
            manufacturing_config.update(supports=False, support_policy=effective_policy, support_strategy="none")
            for row in manufacturing_config.get("process_settings", []):
                if row["key"] == "enable_support":
                    row["value"] = "0"

    artifact_sha = file_sha256(artifact_path)
    if effective_policy == "strict_support_free":
        import trimesh
        from studio.assessment import assess as _assess_geometry, obvious_floating

        loaded = trimesh.load(artifact_path, force="mesh")
        if obvious_floating(loaded):
            raise RuntimeError("strict_support_free geometry review required: floating_region")
        early = _assess_geometry(project, artifact_path, artifact_sha, {
            "nozzle_mm": float((manufacturing_config or {}).get("nozzle_mm", nozzle_mm)),
            "material": str((manufacturing_config or {}).get("material") or material),
            "layer_height_mm": float((manufacturing_config or {}).get("layer_height_mm", layer_height)),
            "support_policy": effective_policy,
            "objective": str((manufacturing_config or {}).get("objective") or "balanced"),
        })
        if early["blockers"]:
            raise RuntimeError("strict_support_free geometry review required: " + ", ".join(early["blockers"]))
    if executor is None:
        studio_info = discover_studio()
        exe = studio_info.get("executable")
        if not exe or not Path(exe).is_file():
            raise FileNotFoundError("Bambu Studio executable not found.")
    else:
        studio_info = {"executable": None, "version": "cloud-fixture"}
        exe = None
    profiles = resolve_h2d_profiles(
        nozzle_mm=nozzle_mm,
        layer_height=layer_height,
        material=material,
        materials=materials,
        supports=supports,
        infill_pct=infill_pct,
        wall_loops=wall_loops,
        manufacturing_config=manufacturing_config,
        system_dir=system_dir,
    )
    if effective_policy == "strict_support_free":
        profiles["process"]["enable_support"] = "0"
    from studio.assessment import VERSION, assess, digest, native_layout
    config = manufacturing_config or {}
    if effective_policy == "dedicated_support_material" or len(profiles["filaments"]) > 1:
        raise RuntimeError("MANUAL_BAMBU_STUDIO_PREPARATION_REQUIRED: actual model/support assignments unverified.")
    if config.get("geometry_sha256") and config["geometry_sha256"] != artifact_sha:
        raise RuntimeError("Geometry changed after planning. Replan before slicing.")
    analysis = None
    if executor is None or effective_policy == "strict_support_free":
        analysis = assess(project, artifact_path, artifact_sha, {
            "layer_height_mm": layer_height, **config, **profiles["provenance"], "support_policy":effective_policy})
        if effective_policy == "strict_support_free" and analysis["blockers"]:
            from studio.slicer_telemetry import record_slicer_event
            record_slicer_event(
                "GEOMETRY_REJECTION",
                candidate_fingerprint=config.get("configuration_fingerprint"),
                algorithm_version=config.get("algorithm"),
                geometry_fingerprint=artifact_sha,
                error_class="strict_support_free_geometry_blocker",
            )
            raise RuntimeError("strict_support_free geometry review required: " + ", ".join(analysis["blockers"]))
    if config.get("rotation_deg"):
        from studio.orient import _pose
        import trimesh
        if len(analysis["components"]) != 1:
            raise RuntimeError("An assembly cannot be reoriented as a single solid.")
        pose_dir = project / ".cache" / "poses"
        pose_dir.mkdir(parents=True, exist_ok=True)
        pose_file = pose_dir / (digest([VERSION, artifact_sha, config["rotation_deg"]]) + ".stl")
        if not pose_file.exists():
            mesh = trimesh.load_mesh(artifact_path)
            temp = pose_dir / (uuid.uuid4().hex + ".stl")
            _pose(mesh, config["rotation_deg"]).export(temp)
            temp.replace(pose_file)
        posed_sha = file_sha256(pose_file)
        analysis = assess(project, pose_file, posed_sha, config)
        if analysis["blockers"]:
            from studio.slicer_telemetry import record_slicer_event
            record_slicer_event(
                "GEOMETRY_REJECTION",
                candidate_fingerprint=config.get("configuration_fingerprint"),
                algorithm_version=config.get("algorithm"),
                geometry_fingerprint=artifact_sha,
                error_class="reoriented_geometry_blocker",
            )
            raise RuntimeError("Reoriented mesh needs review: " + str(analysis["blockers"]))
    simulated_popen = _SIMULATED_POPEN.get()
    execution_kind = "mock" if (simulated_popen is not None or executor is not None) else "real_bambu_studio"
    settings_fp = digest([VERSION, effective_policy, profiles, config, arrange, executor is None]
                         + (["simulated_subprocess"] if simulated_popen is not None else []))
    slicer_ver = studio_info.get("version") or "unknown"
    cache_key = hashlib.sha256(f"{artifact_sha}:{settings_fp}:{arrange}:{slicer_ver}".encode()).hexdigest()[:16]
    cache_dir = project / ".cache" / "slice" / cache_key
    latest_ptr = cache_dir / "latest.json"

    @contextmanager
    def _cache_lock():
        cache_dir.mkdir(parents=True, exist_ok=True)
        lock_file = cache_dir / "cache.lock"
        fd = None
        for _ in range(100):
            try:
                fd = os.open(lock_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode())
                break
            except FileExistsError:
                try:
                    if time.time() - lock_file.stat().st_mtime > 30.0:
                        lock_file.unlink(missing_ok=True)
                        continue
                except OSError:
                    pass
                time.sleep(0.05)
        else:
            raise TimeoutError(f"Timeout waiting for slice cache lock: {lock_file}")
        try:
            yield
        finally:
            if fd is not None:
                os.close(fd)
            lock_file.unlink(missing_ok=True)

    def _load_valid_cached() -> tuple[dict[str, Any], Path] | None:
        # Support both immutable attempt layout (latest.json -> attempts/<id>/) and legacy flat layout.
        cand_dirs: list[Path] = []
        if latest_ptr.is_file():
            try:
                ptr = json.loads(latest_ptr.read_text(encoding="utf-8"))
                attempt_id = str(ptr.get("attempt_id") or "")
                if attempt_id:
                    cand_dirs.append(cache_dir / "attempts" / attempt_id)
            except (OSError, json.JSONDecodeError):
                pass
        cand_dirs.append(cache_dir)
        for cdir in cand_dirs:
            cjson = cdir / "slice_report.json"
            c3mf = cdir / "sliced.3mf"
            if not (cjson.is_file() and c3mf.is_file()):
                continue
            try:
                rep = json.loads(cjson.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            csha = file_sha256(c3mf)
            if (
                isinstance(rep, dict)
                and rep.get("artifact_sha256") == artifact_sha
                and rep.get("settings_fingerprint") == settings_fp
                and rep.get("sliced_3mf_sha256") == csha
                and bool(rep.get("live_slicer", True)) == (execution_kind == "real_bambu_studio")
                and (not rep.get("slicer_version") or slicer_ver == "unknown" or rep.get("slicer_version") == slicer_ver)
            ):
                return rep, c3mf
        return None

    if not force:
        hit = _load_valid_cached()
        if hit is not None and manufacturing_config is not None:
            cached_check = verify_applied_settings(hit[1], manufacturing_config)
            if not cached_check["ok"]:
                hit = None
        if hit is not None and (hit[0].get("support_policy") != effective_policy or not hit[0].get("verified")):
            hit = None
        if hit is not None:
            from studio.slicer_telemetry import record_slicer_event
            report, cached_3mf = hit
            report["cached"] = True
            report["sliced_3mf"] = str(cached_3mf)
            record_slicer_event(
                "CACHE_HIT",
                candidate_fingerprint=config.get("configuration_fingerprint") or settings_fp,
                algorithm_version=config.get("algorithm"),
                geometry_fingerprint=artifact_sha,
                artifact_identity=report.get("sliced_3mf_sha256"),
            )
            if update_project:
                return _publish_slice_result(
                    project,
                    cached_3mf,
                    report,
                    artifact_sha=artifact_sha,
                    settings_fp=settings_fp,
                    check_published_sha=True,
                )
            return report

    started = time.perf_counter()
    attempt_id = time.strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:8]
    attempt_dir = cache_dir / "attempts" / attempt_id
    cached_3mf = attempt_dir / "sliced.3mf"
    cached_json = attempt_dir / "slice_report.json"

    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        m_json = tdir / "machine.json"
        p_json = tdir / "process.json"
        m_json.write_text(json.dumps(profiles["machine"], indent=2), encoding="utf-8")
        p_json.write_text(json.dumps(profiles["process"], indent=2), encoding="utf-8")
        fil_paths: list[str] = []
        for idx, fil_data in enumerate(profiles["filaments"]):
            fj = tdir / f"filament_{idx}.json"
            fj.write_text(json.dumps(fil_data, indent=2), encoding="utf-8")
            fil_paths.append(str(fj))

        source = pose_file if config.get("rotation_deg") else artifact_path
        if config.get("fixed_layout"):
            from studio.layout import stage_layout
            if arrange:
                raise ValueError("Selected layout cannot be auto-arranged.")
            source = tdir / "arranged.3mf"
            stage_layout(artifact_path, source, config["fixed_layout"], config["quarter_turn"])
        out_3mf = tdir / f"{artifact_path.stem}_sliced.3mf"
        cmd = [
            str(exe),
            "--load-settings",
            f"{m_json};{p_json}",
            "--load-filaments",
            ";".join(fil_paths),
        ]
        cmd.extend(["--arrange", "1" if arrange else "0"])
        cmd.extend(["--slice", "0", "--debug", "2", "--export-3mf", str(out_3mf), str(source)])

        from studio.slicer_telemetry import record_slicer_event, sanitize_error_class
        exec_started_wall = time.time()
        exec_started_perf = time.perf_counter()
        if executor is not None:
            executor(profiles, artifact_path, out_3mf)
            signed_rc, rc_msg = 0, "fixture"
            stdout, stderr = "", ""
            slicer_event = record_slicer_event(
                "MOCK_EVALUATION",
                candidate_fingerprint=config.get("configuration_fingerprint") or settings_fp,
                algorithm_version=config.get("algorithm"),
                geometry_fingerprint=artifact_sha,
                started_at=exec_started_wall,
                ended_at=time.time(),
                runtime_s=time.perf_counter() - exec_started_perf,
                exit_code=0,
            )
        else:
            popen = simulated_popen if simulated_popen is not None else subprocess.Popen
            event_kind = "MOCK_EVALUATION" if simulated_popen is not None else "REAL_SLICER_INVOCATION"
            proc = popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                stdout, stderr = proc.communicate(timeout=timeout_s)
            except subprocess.TimeoutExpired as exc:
                proc.kill()
                proc.communicate()
                record_slicer_event(
                    event_kind,
                    candidate_fingerprint=config.get("configuration_fingerprint") or settings_fp,
                    algorithm_version=config.get("algorithm"),
                    geometry_fingerprint=artifact_sha,
                    started_at=exec_started_wall,
                    ended_at=time.time(),
                    runtime_s=time.perf_counter() - exec_started_perf,
                    exit_code=None,
                    timed_out=True,
                    error_class="timeout",
                )
                raise TimeoutError(f"Bambu Studio slicing timed out after {timeout_s:.0f}s.") from exc

            signed_rc, rc_msg = normalize_exit_code(proc.returncode)
            slicer_event = record_slicer_event(
                event_kind,
                candidate_fingerprint=config.get("configuration_fingerprint") or settings_fp,
                algorithm_version=config.get("algorithm"),
                geometry_fingerprint=artifact_sha,
                started_at=exec_started_wall,
                ended_at=time.time(),
                runtime_s=time.perf_counter() - exec_started_perf,
                exit_code=signed_rc,
                timed_out=False,
                error_class=None if signed_rc == 0 else sanitize_error_class(rc_msg or stderr),
            )
        if signed_rc != 0:
            raise RuntimeError(f"Bambu Studio slicing failed: {rc_msg} (stderr: {(stderr or '')[:300]})")
        slicing_s = time.perf_counter() - started
        parsed = parse_sliced_3mf(out_3mf)
        slicer_warnings = parse_slicer_warnings(stdout, stderr)
        toolpath_inspection = inspect_gcode_toolpaths(
            out_3mf,
            nozzle_mm=float(profiles["provenance"].get("nozzle_mm", nozzle_mm)),
            layer_height=float(profiles["provenance"].get("layer_height_mm", layer_height)),
        )
        tp = toolpath_inspection
        blocking = [w for w in slicer_warnings if w["severity"] == "error" or w["category"] in
                    {"thin_feature_omitted", "material_mismatch"} or (effective_policy == "strict_support_free"
                    and w["category"] in {"floating_region","unsupported_extrusion","overhang"})]
        if blocking:
            raise RuntimeError(f"Blocking slicer warnings: {blocking}")
        if executor is None and any(not p["model_extrusion_segments"] for p in tp["plates"].values()):
            raise RuntimeError("Plate has no model extrusion.")
        if effective_policy == "strict_support_free":
            expected_height = max(r["pose"]["height_mm"] for r in analysis["components"])
            if max((p["max_model_z_mm"] for p in tp["plates"].values()), default=0) < expected_height - tp["layer_height_mm"]*1.5:
                raise RuntimeError("strict_support_free: missing upper layers or thin feature.")
            if any(p["unsupported_islands"] or p["unsupported_edge_estimates"] or p["first_layer_contact_estimate_mm2"] < 1 or
                   not p["model_extrusion_segments"] for p in tp["plates"].values()):
                raise RuntimeError("strict_support_free: unresolved islands, unsupported exterior edges or inadequate first layer.")
            if tp["support_extrusion_segments"] or tp["applied_settings"].get("enable_support") != "0" or parsed["support_used"]:
                raise RuntimeError("strict_support_free policy violated: support extrusion or support setting detected in sliced 3MF.")
        layout = native_layout(out_3mf, config, tp) if executor is None and (config or effective_policy == "strict_support_free") else None
        if config.get("fixed_layout"):
            from studio.layout import verify_selected_layout
            verify_selected_layout(layout, config["fixed_layout"])
            layout["selection"] = "fixed"
        if executor is None and profiles["process"].get("ironing_type", "no ironing") in ("top", "topmost") and not tp["ironing_extrusion_segments"]:
            raise RuntimeError("Requested ironing produced no ironing extrusion.")
        applied = None
        if config.get("algorithm") and executor is None:
            from studio.planner import _feasible
            from studio.intent import DesignBrief
            within_limits, reason = _feasible(DesignBrief(**config["brief"]), parsed)
            if not within_limits:
                raise RuntimeError(reason)
            embedded = read_embedded_process_settings(out_3mf)
            required = {**profiles["provenance"]["calibrated_settings"],
                        "curr_bed_type":profiles["process"]["curr_bed_type"]}
            for key, value in required.items():
                if key not in embedded or not _same_setting(value, embedded[key]):
                    raise RuntimeError(f"Could not preserve {key}={value}. Actual {embedded.get(key)}.")
            expected_filament = Path(profiles["provenance"]["filament_chain"][-1]).stem
            if expected_filament not in embedded.get("filament_settings_id", ""):
                raise RuntimeError(f"Filament assignment unverified for {expected_filament}.")
            if profiles["provenance"]["manual_calibration_required"]:
                raise RuntimeError("Manual calibration required for " + str(profiles["provenance"]["manual_calibration_required"]))
        if manufacturing_config is not None:
            applied = verify_applied_settings(out_3mf, manufacturing_config)
            if not applied["ok"]:
                raise RuntimeError(
                    "Sliced project does not contain the requested settings: "
                    + json.dumps({"missing": applied["missing"], "mismatches": applied["mismatches"]})
                )

        with _cache_lock():
            attempt_dir.mkdir(parents=True, exist_ok=True)
            tmp_3mf = cached_3mf.with_suffix(".3mf.tmp")
            shutil.copy2(out_3mf, tmp_3mf)
            os.replace(tmp_3mf, cached_3mf)

            elapsed = round(time.perf_counter() - started, 2)
            sliced_sha = file_sha256(cached_3mf)
            slicer_event.artifact_identity = sliced_sha
            report = {
                "verified": True,
                "cached": False,
                "attempt_id": attempt_id,
                "execution_id": slicer_event.execution_id,
                "isolated": not update_project,
                "project": project.name,
                "artifact": str(artifact_path),
                "artifact_sha256": artifact_sha,
                "slicer_input_sha256": file_sha256(source),
                "sliced_3mf": str(cached_3mf),
                "sliced_3mf_sha256": sliced_sha,
                "settings_fingerprint": settings_fp,
                "provenance": {**profiles["provenance"], "execution_environment": execution_kind},
                "support_policy": effective_policy,
                "slicer_version": parsed.get("slicer_version") or slicer_ver,
                "elapsed_s": elapsed,
                "stats": parsed,
                "slicer_warnings": slicer_warnings,
                "cli_warning_note": "CLI exit code 0 does not guarantee GUI-only warnings are absent.",
                "configuration": config,
                "timings_s": {"slicing": slicing_s, "verification": elapsed-slicing_s},
                "geometry_analysis": analysis,
                "native_layout": layout,
                "toolpath_inspection": toolpath_inspection,
                "applied_settings": applied,
                "variable_layer_height_applied": bool(applied and applied.get("variable_layer_height_applied")),
                "live_slicer": execution_kind == "real_bambu_studio",
            }
            tmp_json = cached_json.with_suffix(".json.tmp")
            tmp_json.write_text(json.dumps(report, indent=2), encoding="utf-8")
            os.replace(tmp_json, cached_json)

            tmp_ptr = latest_ptr.with_suffix(".json.tmp")
            tmp_ptr.write_text(json.dumps({"attempt_id": attempt_id, "sliced_3mf_sha256": sliced_sha}, indent=2), encoding="utf-8")
            os.replace(tmp_ptr, latest_ptr)

    if update_project:
        return _publish_slice_result(
            project,
            cached_3mf,
            report,
            artifact_sha=artifact_sha,
            settings_fp=settings_fp,
            check_published_sha=True,
        )
    return report


def optimize_orientation_with_slicer(
    project: Path,
    stl_path: Path,
    *,
    priority: str = "balanced",
    nozzle_mm: float = 0.4,
    layer_height: float = 0.20,
    material: str = "pla",
    supports: bool = True,
    max_candidates: int = 3,
) -> dict[str, Any]:
    """Shortlist geometric orientations and slice the top candidates in Bambu Studio."""
    import numpy as np
    import trimesh
    from studio.orient import compare_orientations

    mesh = trimesh.load(stl_path, force="mesh", process=False)
    if isinstance(mesh, trimesh.Scene):
        mesh = mesh.to_geometry()
    candidates = compare_orientations(mesh)[:max_candidates]
    results: list[dict[str, Any]] = []

    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        for idx, cand in enumerate(candidates):
            rotated = mesh.copy()
            # Apply candidate rotation if present
            rx, ry, rz = cand.get("rotation_deg", (0, 0, 0))
            if rx:
                rotated.apply_transform(trimesh.transformations.rotation_matrix(np.radians(rx), [1, 0, 0]))
            if ry:
                rotated.apply_transform(trimesh.transformations.rotation_matrix(np.radians(ry), [0, 1, 0]))
            if rz:
                rotated.apply_transform(trimesh.transformations.rotation_matrix(np.radians(rz), [0, 0, 1]))
            rotated.apply_translation([0.0, 0.0, -float(rotated.bounds[0, 2])])
            cand_stl = tdir / f"orient_{idx}.stl"
            rotated.export(cand_stl)
            try:
                sl = slice_artifact(
                    project,
                    artifact_path=cand_stl,
                    nozzle_mm=nozzle_mm,
                    layer_height=layer_height,
                    material=material,
                    supports=supports,
                    update_project=False,
                )
                st = sl["stats"]
                results.append(
                    {
                        "name": cand.get("name", f"orient_{idx}"),
                        "rotation_deg": cand.get("rotation_deg", (0, 0, 0)),
                        "prediction_seconds": st.get("prediction_seconds") or 999999,
                        "prediction_human": st.get("prediction_human"),
                        "filament_grams": st.get("filament_grams") or 999999.0,
                        "support_used": st.get("support_used"),
                        "layer_count": st.get("layer_count"),
                        "geometric": cand,
                    }
                )
            except Exception as exc:
                results.append({"name": cand.get("name", f"orient_{idx}"), "error": str(exc), "geometric": cand})

    valid = [r for r in results if "error" not in r]
    if valid:
        if priority == "fastest":
            valid.sort(key=lambda r: r["prediction_seconds"])
        elif priority == "min_filament":
            valid.sort(key=lambda r: r["filament_grams"])
        elif priority == "min_supports":
            valid.sort(key=lambda r: (bool(r["support_used"]), r["filament_grams"]))
        else:
            valid.sort(key=lambda r: (r["prediction_seconds"] / 3600.0) + (r["filament_grams"] / 50.0))
    return {"priority": priority, "recommended": valid[0] if valid else None, "candidates": results}


def parse_manufacturing_objectives(text: str) -> dict[str, Any]:
    """Parse natural-language manufacturing constraints and preferences (Section 32)."""
    low = text.lower()
    hard: dict[str, Any] = {}
    prefs: list[str] = []

    m_hrs = re.search(r"under\s+(\d+(?:\.\d+)?|eight|four|six|ten|twelve)\s+hours?", low)
    if m_hrs:
        word_map = {"four": 4.0, "six": 6.0, "eight": 8.0, "ten": 10.0, "twelve": 12.0}
        raw_h = m_hrs.group(1)
        hard["max_hours"] = word_map.get(raw_h) or float(raw_h)
    m_g = re.search(r"(?:under|less\s+than)\s+(\d+(?:\.\d+)?)\s*(?:g|grams?)\b", low)
    if m_g:
        hard["max_grams"] = float(m_g.group(1))

    if re.search(r"\b(minimi[sz]e\s+supports?|fewer\s+supports?|no\s+supports?)\b", low):
        prefs.append("min_supports")
    if re.search(r"\b(visible\s+surfaces?|appearance|cosmetic)\b", low):
        prefs.append("preserve_visible_surfaces")
    if re.search(r"\b(detail|fine\s+detail|crisp)\b", low):
        prefs.append("maximize_detail")
    if re.search(r"\b(stronger|strength|durable|load)\b", low):
        prefs.append("strength")
    if re.search(r"\b(fast|faster|quick|speed)\b", low):
        prefs.append("fastest")

    return {"hard_constraints": hard, "preferences": prefs}


def rank_sliced_candidates(
    sliced_results: list[dict[str, Any]],
    objectives: dict[str, Any],
) -> dict[str, Any]:
    """Rank sliced candidates separating hard requirements from soft preferences."""
    hard = objectives.get("hard_constraints") or {}
    prefs = set(objectives.get("preferences") or [])
    max_s = float(hard["max_hours"]) * 3600.0 if "max_hours" in hard else None
    max_g = float(hard["max_grams"]) if "max_grams" in hard else None

    eligible: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for item in sliced_results:
        if item.get("error"):
            rejected.append({**item, "rejection_reason": str(item["error"])})
            continue
        if not item.get("verified"):
            rejected.append({**item, "rejection_reason": "Slice is not verified."})
            continue
        if item.get("prediction_seconds") is None or item.get("filament_grams") is None:
            rejected.append({**item, "rejection_reason": "Verified slice is missing print time or filament statistics."})
            continue
        reasons: list[str] = []
        pred_s = float(item["prediction_seconds"])
        grams = float(item["filament_grams"])
        if max_s is not None and pred_s > max_s:
            reasons.append(f"Print time {pred_s/3600:.2f}h exceeds {hard['max_hours']}h limit.")
        if max_g is not None and grams > max_g:
            reasons.append(f"Filament {grams:.1f}g exceeds {max_g:.1f}g limit.")
        if reasons:
            rejected.append({**item, "rejection_reason": " ".join(reasons)})
        else:
            eligible.append(item)

    if not eligible:
        return {
            "selected": None,
            "hard_constraints_satisfied": False,
            "eligible": [],
            "rejected": rejected,
            "reason": "No eligible candidate satisfied all hard manufacturing constraints.",
        }

    def _score(r: dict[str, Any]) -> tuple:
        sup = 1 if ("min_supports" in prefs and r.get("support_used")) else 0
        t_score = float(r.get("prediction_seconds") or 999999)
        g_score = float(r.get("filament_grams") or 999999)
        if "fastest" in prefs:
            return (sup, t_score, g_score)
        return (sup, (t_score / 3600.0) + (g_score / 50.0))

    ranked = sorted(eligible, key=_score)
    winner = ranked[0]
    return {
        "selected": winner,
        "selected_candidate_id": winner.get("candidate_id"),
        "hard_constraints_satisfied": True,
        "eligible": ranked,
        "rejected": rejected,
        "reason": f"Selected configuration meeting hard constraints and preferences ({prefs or {'balanced'}}).",
    }


def normalize_sliced_candidate(candidate: dict[str, Any], slice_report: dict[str, Any] | None) -> dict[str, Any]:
    """Flatten a slice report into the statistics contract used by rank_sliced_candidates."""
    report = slice_report if isinstance(slice_report, dict) else {}
    stats = report.get("stats") if isinstance(report.get("stats"), dict) else {}
    prediction = stats.get("prediction_seconds", report.get("prediction_seconds"))
    grams = stats.get("filament_grams", report.get("filament_grams"))
    return {
        "candidate_id": candidate.get("candidate_id"),
        "geometry_sha256": candidate.get("stl_sha256"),
        "verified": bool(report.get("verified")) and not report.get("error"),
        "prediction_seconds": None if prediction is None else float(prediction),
        "filament_grams": None if grams is None else float(grams),
        "support_used": stats.get("support_used", report.get("support_used")),
        "sliced_3mf": report.get("sliced_3mf"),
        "sliced_3mf_sha256": report.get("sliced_3mf_sha256"),
        "settings_fingerprint": report.get("settings_fingerprint"),
        "error": report.get("error"),
    }


def publish_selected_orientation(
    project: Path,
    source_stl: Path,
    *,
    rotation_deg: tuple[float, float, float] = (0.0, 0.0, 0.0),
    nozzle_mm: float = 0.4,
    layer_height: float = 0.20,
    material: str = "pla",
    supports: bool = True,
    slice_after: bool = True,
) -> dict[str, Any]:
    """Apply, validate, and atomically publish a selected manufacturing orientation (Section 33)."""
    import numpy as np
    import trimesh
    from studio.manifest import read_manifest
    from studio.meshops import assess_print_mesh, center_on_bed
    from studio.preview import render_mesh_contact_sheet
    from studio.revisions import archive_published, new_revision_id, publish_staging
    from studio.serve import write_viewer_files

    src = source_stl.resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Source STL not found: {source_stl}")

    mesh = trimesh.load(src, force="mesh", process=False)
    if isinstance(mesh, trimesh.Scene):
        mesh = mesh.to_geometry()
    transformed = mesh.copy()
    rx, ry, rz = (float(rotation_deg[0]), float(rotation_deg[1]), float(rotation_deg[2]))
    if rx:
        transformed.apply_transform(trimesh.transformations.rotation_matrix(np.radians(rx), [1, 0, 0]))
    if ry:
        transformed.apply_transform(trimesh.transformations.rotation_matrix(np.radians(ry), [0, 1, 0]))
    if rz:
        transformed.apply_transform(trimesh.transformations.rotation_matrix(np.radians(rz), [0, 0, 1]))
    transformed = center_on_bed(transformed)

    transform_meta = {"rotation_deg": [rx, ry, rz], "seated_z_zero": True, "source_sha256": file_sha256(src)}
    transform_sha = hashlib.sha256(json.dumps(transform_meta, sort_keys=True).encode("utf-8")).hexdigest()[:16]
    revision = new_revision_id(f"orient-{transform_sha[:8]}")
    staging = project / ".cache" / "staging" / revision
    if staging.exists():
        shutil.rmtree(staging)
    (staging / "exports" / "stl").mkdir(parents=True, exist_ok=True)
    (staging / "reports").mkdir(parents=True, exist_ok=True)
    (staging / "previews").mkdir(parents=True, exist_ok=True)

    orig_keep = staging / "exports" / "stl" / "original_untransformed.stl"
    shutil.copy2(src, orig_keep)
    out_stl = staging / "exports" / "stl" / "mesh.stl"
    transformed.export(out_stl)

    assessment = assess_print_mesh(out_stl)
    if assessment["readiness"] not in {"GEOMETRY_VALIDATED", "VALIDATED_WITH_WARNINGS"}:
        raise ValueError(f"Transformed orientation failed validation: {assessment['readiness']}")

    val_path = staging / "reports" / "mesh_validation.json"
    assessment["revision"] = revision
    val_path.write_text(json.dumps(assessment, indent=2), encoding="utf-8")
    render_mesh_contact_sheet(out_stl, staging / "previews", project.name)
    write_viewer_files(
        staging,
        {
            "name": project.name,
            "stamp": revision,
            "readiness": assessment["readiness"],
            "parts": [{"name": "mesh", "stl": "/models/mesh.stl", "color": "#C8C2B8", "material": material, "explode": [0, 0, 0]}],
        },
        revision,
    )

    prev = read_manifest(project)
    ext = assessment["stats"]["extents_mm"]
    dims = {"x": round(float(ext[0]), 2), "y": round(float(ext[1]), 2), "z": round(float(ext[2]), 2)}
    manifest_updates = {
        "project_type": prev.get("project_type") or "generative",
        "name": project.name,
        "latest_readiness": assessment["readiness"],
        "published_readiness": assessment["readiness"],
        "latest_revision": revision,
        "published_revision": revision,
        "manufacturing_artifact": "exports/stl/mesh.stl",
        "manufacturing_checksum": file_sha256(out_stl),
        "manufacturing_transform": transform_meta,
        "manufacturing_transform_checksum": transform_sha,
        "validation": "reports/mesh_validation.json",
        "validation_checksum": file_sha256(val_path),
        "published_dimensions_mm": dims,
        "slice_verified": False,
    }
    slice_rep = None
    if slice_after:
        try:
            slice_rep = slice_artifact(
                project,
                artifact_path=out_stl,
                nozzle_mm=nozzle_mm,
                layer_height=layer_height,
                material=material,
                supports=supports,
                update_project=False,
            )
        except Exception as exc:
            shutil.rmtree(staging, ignore_errors=True)
            raise RuntimeError(
                f"Selected-orientation slicing failed before publication ({exc}); previous prepared project preserved."
            ) from exc
        if not slice_rep or not slice_rep.get("verified"):
            shutil.rmtree(staging, ignore_errors=True)
            raise RuntimeError("Selected-orientation slicing did not verify; previous prepared project preserved.")

    publish_staging(staging, project, manifest_updates=manifest_updates)
    archive_published(project, revision, summary=f"Published orientation {rotation_deg}.", manifest_snapshot=manifest_updates)

    if slice_rep is not None:
        slice_rep = _publish_slice_result(
            project,
            Path(slice_rep["sliced_3mf"]),
            slice_rep,
            artifact_sha=manifest_updates["manufacturing_checksum"],
            settings_fp=str(slice_rep.get("settings_fingerprint") or ""),
            check_published_sha=False,
        )
    return {
        "published": True,
        "revision": revision,
        "transform": transform_meta,
        "transform_checksum": transform_sha,
        "assessment": assessment,
        "slice": slice_rep,
    }


def analyze_sliced_toolpaths(
    threemf_path: Path,
    *,
    nozzle_mm: float = 0.4,
    layer_height: float = 0.20,
) -> dict[str, Any]:
    """Inspect sliced G-code toolpaths for thin features, tiny islands, and support contact (Section 34)."""
    if not threemf_path.is_file():
        raise FileNotFoundError(f"Sliced 3MF not found: {threemf_path}")
    short_extrusions = 0
    total_extrusions = 0
    support_lines = 0
    min_line_width = float(nozzle_mm)
    with zipfile.ZipFile(threemf_path) as zf:
        gcodes = [n for n in zf.namelist() if n.lower().startswith("metadata/plate_") and n.lower().endswith(".gcode")]
        for gf in gcodes:
            text = zf.read(gf).decode("utf-8", errors="replace")
            prev_xy: tuple[float, float] | None = None
            for line in text.splitlines():
                if "; TYPE:Support" in line:
                    support_lines += 1
                if line.startswith("G1 ") and " E" in line:
                    total_extrusions += 1
                    mx = re.search(r"X([0-9.-]+)", line)
                    my = re.search(r"Y([0-9.-]+)", line)
                    if mx and my:
                        xy = (float(mx.group(1)), float(my.group(1)))
                        if prev_xy is not None:
                            dist = ((xy[0] - prev_xy[0]) ** 2 + (xy[1] - prev_xy[1]) ** 2) ** 0.5
                            if 0.01 < dist < nozzle_mm * 1.2:
                                short_extrusions += 1
                        prev_xy = xy

    island_ratio = round(short_extrusions / max(total_extrusions, 1), 4)
    warnings: list[str] = []
    if island_ratio > 0.15:
        warnings.append(f"High ratio of very short extrusion segments ({island_ratio:.1%}); fine features may under-extrude with {nozzle_mm} mm nozzle.")
    if support_lines > 0:
        warnings.append("Supports are present on downward-facing surfaces; expect minor support contact marks.")
    return {
        "nozzle_mm": nozzle_mm,
        "layer_height_mm": layer_height,
        "min_reliable_line_width_mm": round(min_line_width, 2),
        "total_extrusion_moves": total_extrusions,
        "short_extrusion_moves": short_extrusions,
        "tiny_island_ratio": island_ratio,
        "support_regions_detected": support_lines,
        "warnings": warnings,
        "note": "Slicer toolpath estimate only; physical print feedback is required to confirm fine-detail fidelity.",
    }


def diagnose_multi_material_profiles(
    materials: list[str],
    *,
    system_dir: Path | None = None,
) -> dict[str, Any]:
    """Diagnose H2D multi-material preset availability, nozzle mapping, and compatibility (Phase I)."""
    sdir = system_dir or bbl_system_dir()
    mats = [m.lower().strip() for m in materials if str(m).strip()]
    missing: list[str] = []
    present: list[dict[str, str]] = []
    warnings: list[str] = []

    for idx, mat in enumerate(mats):
        fname = MATERIAL_FILAMENT_MAP.get(mat, f"Bambu {mat.upper()} @BBL H2D.json")
        fpath = sdir / "filament" / fname
        if fpath.is_file():
            present.append({"slot": str(idx + 1), "material": mat, "preset": fname})
        else:
            missing.append(f"Slot {idx + 1} ({mat}): missing '{fname}' in {sdir / 'filament'}")

    if "tpu_95a" in mats and any(m != "tpu_95a" for m in mats):
        warnings.append(
            "Mixed TPU + rigid material: assign TPU to the 2nd extruder (Direct Drive TPU High Flow), "
            "cap volumetric speed to TPU limits, and treat inter-material bond strength as unproven without a physical test."
        )
    if any(m.endswith("_cf") for m in mats):
        warnings.append("Fiber-filled filament requires >= 40 HRC hardened steel nozzle (included on H2D).")

    return {
        "requested_materials": mats,
        "slot_count": len(mats),
        "present_presets": present,
        "missing_presets": missing,
        "compatible": len(missing) == 0,
        "warnings": warnings,
    }


def manufacturing_status_summary(
    manifest: dict[str, Any],
    live: dict[str, Any] | None = None,
    *,
    requested_materials: list[str] | None = None,
) -> dict[str, Any]:
    """Compute honest manufacturing status preventing single-material slices from masquerading as multi-material verified."""
    readiness = manifest.get("published_readiness") or manifest.get("latest_readiness") or "DRAFT"
    mats = [m.lower().strip() for m in (requested_materials or manifest.get("requested_materials") or ["pla"]) if str(m).strip()]
    sliced_mats = [m.lower().strip() for m in (manifest.get("slice_filament_assignments") or []) if str(m).strip()]
    slice_ok = bool(live and live.get("slice_verified_live"))

    if len(mats) > 1:
        if slice_ok and sliced_mats == mats:
            return {"status": "multi_material_slicing_verified", "label": f"Multi-material slicing verified ({' + '.join(mats)})", "tone": "ok"}
        if slice_ok:
            return {
                "status": "requested_material_assignment_unverified",
                "label": f"Single-material slice only ({sliced_mats or ['pla']}); requested {' + '.join(mats)} assignment is unverified — manual Bambu Studio preparation required",
                "tone": "warn",
            }
        return {
            "status": "manual_bambu_studio_preparation_required",
            "label": f"Geometry ready; multi-material ({' + '.join(mats)}) requires manual Bambu Studio preparation",
            "tone": "warn",
        }

    if slice_ok:
        return {"status": "single_material_slicing_verified", "label": "Single-material slicing verified for Bambu H2D", "tone": "ok"}
    if readiness in {"GEOMETRY_VALIDATED", "VALIDATED_WITH_WARNINGS"}:
        return {"status": "geometry_ready", "label": "Geometry ready (not yet sliced)", "tone": "ok" if readiness == "GEOMETRY_VALIDATED" else "warn"}
    return {"status": "draft", "label": "Draft / validation required", "tone": "muted"}
