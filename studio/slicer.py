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
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

from studio.bambu import discover_studio
from studio.fingerprint import file_sha256
from studio.paths import workspace_root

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
    "pla_cf": "Bambu PLA-CF @BBL H2D.json",
    "petg": "Bambu PETG HF @BBL H2D.json",
    "petg_cf": "Bambu PETG-CF @BBL H2D.json",
    "abs": "Bambu ABS @BBL H2D.json",
    "asa": "Bambu ASA @BBL H2D.json",
    "tpu_95a": "Bambu TPU 95A HF @BBL H2D.json",
    "support_pla": "Bambu Support For PLA @BBL H2D.json",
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
    """Recursively resolve Bambu Studio `inherits` JSON chain for a machine/process/filament preset."""
    root = (system_dir or bbl_system_dir()) / subdir
    visited: set[str] = set()
    chain: list[str] = []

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
        merged.update(data)
        chain.append(clean)
        return merged

    resolved = _load(filename)
    resolved.pop("inherits", None)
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
) -> dict[str, Any]:
    """Resolve complete inherited H2D machine, process, and filament JSONs + fingerprint."""
    sdir = system_dir or bbl_system_dir()
    nozzle_key = round(float(nozzle_mm), 1)
    if nozzle_key not in NOZZLE_PROCESS_MAP:
        raise ValueError(f"Unsupported H2D nozzle {nozzle_mm} mm. Choose from {sorted(NOZZLE_PROCESS_MAP)}.")

    machine_file = f"Bambu Lab H2D {nozzle_key:.1f} nozzle.json"
    machine, machine_chain = resolve_preset_chain("machine", machine_file, system_dir=sdir)

    proc_choices = NOZZLE_PROCESS_MAP[nozzle_key]
    best_lh = min(proc_choices, key=lambda k: abs(k - float(layer_height)))
    proc_file = proc_choices[best_lh]
    if not (sdir / "process" / proc_file).is_file():
        # Fallback to any matching H2D process for that nozzle
        candidates = sorted((sdir / "process").glob("*@BBL H2D*.json"))
        if not candidates:
            raise FileNotFoundError(f"No H2D process profiles found in {sdir / 'process'}")
        proc_file = candidates[0].name
    process, process_chain = resolve_preset_chain("process", proc_file, system_dir=sdir)

    if supports:
        process["enable_support"] = "1"
        process["support_type"] = "tree(auto)"
    if infill_pct is not None:
        process["sparse_infill_density"] = f"{int(infill_pct)}%"
    if wall_loops is not None:
        process["wall_loops"] = str(int(wall_loops))
    if overrides:
        process.update({k: str(v) if not isinstance(v, (list, dict)) else v for k, v in overrides.items()})

    mat_list = [m.lower().strip() for m in (materials or [material]) if str(m).strip()]
    if not mat_list:
        mat_list = ["pla"]
    filaments: list[dict[str, Any]] = []
    filament_chains: list[list[str]] = []
    for mat_key in mat_list:
        fil_file = MATERIAL_FILAMENT_MAP.get(mat_key, f"Bambu {mat_key.upper()} @BBL H2D.json")
        if not (sdir / "filament" / fil_file).is_file():
            fil_file = "Bambu PLA Basic @BBL H2D.json"
        fil_data, fil_chain = resolve_preset_chain("filament", fil_file, system_dir=sdir)
        filaments.append(fil_data)
        filament_chains.append(fil_chain)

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
            "nozzle_mm": nozzle_key,
            "layer_height_mm": best_lh,
            "material": mat_list[0],
            "materials": mat_list,
            "supports": bool(supports),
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
) -> dict[str, Any]:
    from studio.manifest import read_manifest, update_manifest
    from studio.revisions import project_lock

    with project_lock(project):
        manifest = read_manifest(project)
        published_sha = manifest.get("manufacturing_checksum")
        if check_published_sha and published_sha and published_sha != artifact_sha:
            raise RuntimeError(
                "Published geometry changed while slicing was running; refusing to publish stale slice results."
            )
        sliced_export = project / "exports" / "3mf" / f"{project.name}_sliced.3mf"
        sliced_export.parent.mkdir(parents=True, exist_ok=True)
        tmp_3mf = sliced_export.with_suffix(".3mf.tmp")
        shutil.copy2(cached_3mf, tmp_3mf)
        os.replace(tmp_3mf, sliced_export)

        pub_report = dict(report)
        pub_report["published_sliced_3mf"] = str(sliced_export)
        reports_dir = project / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        rep_path = reports_dir / "slice_report.json"
        tmp_rep = rep_path.with_suffix(".json.tmp")
        tmp_rep.write_text(json.dumps(pub_report, indent=2), encoding="utf-8")
        os.replace(tmp_rep, rep_path)

        update_manifest(
            project,
            {
                "slice_verified": True,
                "slice_report": "reports/slice_report.json",
                "slice_report_checksum": file_sha256(rep_path),
                "slice_artifact": sliced_export.relative_to(project).as_posix(),
                "slice_artifact_checksum": file_sha256(sliced_export),
                "slice_settings_fingerprint": settings_fp,
                "slice_source_checksum": artifact_sha,
                "slice_revision": manifest.get("published_revision"),
                "slicer_version": pub_report.get("slicer_version"),
            },
        )
        return pub_report


def slice_artifact(
    project: Path,
    *,
    artifact_path: Path | None = None,
    nozzle_mm: float = 0.4,
    layer_height: float = 0.20,
    material: str = "pla",
    materials: list[str] | None = None,
    supports: bool = False,
    infill_pct: int | None = None,
    wall_loops: int | None = None,
    arrange: bool = True,
    timeout_s: float = 180.0,
    force: bool = False,
    update_project: bool = True,
) -> dict[str, Any]:
    """Slice a validated project artifact headlessly in Bambu Studio and verify the output 3MF."""
    from studio.manifest import open_decision

    studio_info = discover_studio()
    exe = studio_info.get("executable")
    if not exe or not Path(exe).is_file():
        raise FileNotFoundError("Bambu Studio executable not found.")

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

    artifact_sha = file_sha256(artifact_path)
    profiles = resolve_h2d_profiles(
        nozzle_mm=nozzle_mm,
        layer_height=layer_height,
        material=material,
        materials=materials,
        supports=supports,
        infill_pct=infill_pct,
        wall_loops=wall_loops,
    )
    settings_fp = profiles["settings_fingerprint"]
    slicer_ver = studio_info.get("version") or "unknown"
    cache_key = hashlib.sha256(f"{artifact_sha}:{settings_fp}:{arrange}:{slicer_ver}".encode()).hexdigest()[:16]
    cache_dir = project / ".cache" / "slice" / cache_key
    cached_json = cache_dir / "slice_report.json"
    cached_3mf = cache_dir / "sliced.3mf"

    if not force and cached_json.is_file() and cached_3mf.is_file():
        try:
            report = json.loads(cached_json.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            report = {}
        cached_sha = file_sha256(cached_3mf)
        if (
            isinstance(report, dict)
            and report.get("artifact_sha256") == artifact_sha
            and report.get("settings_fingerprint") == settings_fp
            and report.get("sliced_3mf_sha256") == cached_sha
        ):
            report["cached"] = True
            report["sliced_3mf"] = str(cached_3mf)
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

        out_3mf = tdir / f"{artifact_path.stem}_sliced.3mf"
        cmd = [
            str(exe),
            "--load-settings",
            f"{m_json};{p_json}",
            "--load-filaments",
            ";".join(fil_paths),
        ]
        if arrange:
            cmd.extend(["--arrange", "1"])
        cmd.extend(["--slice", "0", "--debug", "2", "--export-3mf", str(out_3mf), str(artifact_path)])

        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            stdout, stderr = proc.communicate(timeout=timeout_s)
        except subprocess.TimeoutExpired as exc:
            proc.kill()
            proc.communicate()
            raise TimeoutError(f"Bambu Studio slicing timed out after {timeout_s:.0f}s.") from exc

        signed_rc, rc_msg = normalize_exit_code(proc.returncode)
        if signed_rc != 0:
            raise RuntimeError(f"Bambu Studio slicing failed: {rc_msg} (stderr: {(stderr or '')[:300]})")
        parsed = parse_sliced_3mf(out_3mf)

        cache_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(out_3mf, cached_3mf)

    elapsed = round(time.perf_counter() - started, 2)
    sliced_sha = file_sha256(cached_3mf)
    report = {
        "verified": True,
        "cached": False,
        "isolated": not update_project,
        "project": project.name,
        "artifact": str(artifact_path),
        "artifact_sha256": artifact_sha,
        "sliced_3mf": str(cached_3mf),
        "sliced_3mf_sha256": sliced_sha,
        "settings_fingerprint": settings_fp,
        "provenance": profiles["provenance"],
        "slicer_version": parsed.get("slicer_version") or slicer_ver,
        "elapsed_s": elapsed,
        "stats": parsed,
    }
    cached_json.write_text(json.dumps(report, indent=2), encoding="utf-8")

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
