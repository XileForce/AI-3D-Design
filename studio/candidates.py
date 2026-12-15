"""Best-of-N candidate generation, observed-view reference fidelity, and hierarchical selection."""

from __future__ import annotations

import json
import shutil
import time
import uuid
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from studio.fingerprint import file_sha256, manufacturing_fingerprint
from studio.meshops import assess_print_mesh, center_on_bed, load_manufacturing_mesh, scale_to_height
from studio.paths import ensure_project_dirs, resolve_project
from studio.preview import render_mesh_contact_sheet
from studio.repair import repair_progressive
from studio.resources import ResourceMonitor
from studio.revisions import archive_published, new_revision_id, publish_staging
from studio.serve import write_viewer_files


def evaluate_reference_fidelity(ref_image: Path, candidate_stl: Path) -> dict[str, Any]:
    """Compare observed-view front silhouette of a candidate STL against the reference image.

    Single-view comparison cannot establish unseen rear-surface ground truth.
    """
    import pyvista as pv

    ref = Image.open(ref_image).convert("RGB")
    ref_arr = np.asarray(ref, dtype=np.float32) / 255.0
    border = np.concatenate([ref_arr[0, :], ref_arr[-1, :], ref_arr[:, 0], ref_arr[:, -1]], axis=0)
    bg = np.median(border, axis=0)
    ref_mask = np.linalg.norm(ref_arr - bg, axis=2) > 0.12

    pv.OFF_SCREEN = True
    mesh = pv.read(candidate_stl)
    plotter = pv.Plotter(off_screen=True, window_size=(256, 256))
    plotter.set_background("#ffffff")
    plotter.add_mesh(mesh, color="#404040", smooth_shading=False)
    plotter.enable_parallel_projection()
    center = np.array(plotter.center)
    span = float(np.max(plotter.bounds[1::2]) - np.min(plotter.bounds[0::2]))
    plotter.camera.up = (0.0, 0.0, 1.0)
    plotter.camera.focal_point = center
    plotter.camera.position = center + np.array([0.0, -max(span * 2.4, 20.0), 0.0])
    plotter.reset_camera()
    img_arr = plotter.screenshot(return_img=True)
    plotter.close()

    rend_mask = np.mean(img_arr[:, :, :3], axis=2) < 245.0

    def _crop_resize(mask: np.ndarray, size: int = 128) -> tuple[np.ndarray, float]:
        ys, xs = np.where(mask)
        if len(ys) == 0:
            return np.zeros((size, size), dtype=bool), 1.0
        y0, y1 = int(ys.min()), int(ys.max()) + 1
        x0, x1 = int(xs.min()), int(xs.max()) + 1
        aspect = (x1 - x0) / max(y1 - y0, 1)
        cropped = Image.fromarray((mask[y0:y1, x0:x1].astype(np.uint8) * 255))
        resized = cropped.resize((size, size), Image.Resampling.NEAREST)
        return np.asarray(resized) > 127, aspect

    rm, r_aspect = _crop_resize(ref_mask)
    cm, c_aspect = _crop_resize(rend_mask)
    inter = int(np.sum(rm & cm))
    union = int(np.sum(rm | cm))
    iou = inter / union if union else 0.0
    aspect_agreement = min(r_aspect, c_aspect) / max(r_aspect, c_aspect, 1e-6)
    return {
        "observed_view_silhouette_iou": round(float(iou), 4),
        "aspect_agreement": round(float(aspect_agreement), 4),
        "kind": "observed_view_only",
        "note": "Observed front-view silhouette agreement only; rear geometry is not directly observed in a single image.",
    }


def store_candidate_from_mesh(
    project: Path,
    source_mesh: Path,
    *,
    model: str,
    seed: int,
    quality: str,
    height_mm: float,
    ref_image: Path | None = None,
    y_up_to_z_up: bool = True,
    resources: dict[str, Any] | None = None,
    server_ms: int | None = None,
) -> dict[str, Any]:
    """Process and evaluate one candidate in isolation under candidates/<id>/ without publishing."""
    ensure_project_dirs(project)
    cand_id = time.strftime("%Y%m%dT%H%M%S") + f"-{model}-s{seed}-" + uuid.uuid4().hex[:6]
    cdir = project / "candidates" / cand_id
    cdir.mkdir(parents=True, exist_ok=True)
    stored_src = cdir / f"raw{source_mesh.suffix.lower()}"
    if source_mesh.resolve() != stored_src.resolve():
        shutil.copy2(source_mesh, stored_src)

    raw_mesh, load_report = load_manufacturing_mesh(stored_src, y_up_to_z_up=y_up_to_z_up)
    scaled = center_on_bed(scale_to_height(raw_mesh, height_mm))
    repaired, repair_report = repair_progressive(scaled, physical_mm=True)
    seated = center_on_bed(repaired)
    if abs(float(seated.extents[2]) - height_mm) > max(0.25, height_mm * 0.005):
        seated = center_on_bed(scale_to_height(seated, height_mm))

    stl_path = cdir / "candidate.stl"
    seated.export(stl_path)
    assessment = assess_print_mesh(stl_path, requested_height_mm=height_mm)
    design_fidelity = repair_report.get("design_fidelity_status", "FIDELITY_NOT_ASSESSED")
    render_mesh_contact_sheet(stl_path, cdir / "previews", cand_id, image_size=(640, 480))

    ref_fid = evaluate_reference_fidelity(ref_image, stl_path) if (ref_image and ref_image.is_file()) else None
    eligible = (
        assessment["readiness"] in {"GEOMETRY_VALIDATED", "VALIDATED_WITH_WARNINGS"}
        and design_fidelity != "UNACCEPTABLE_RECONSTRUCTION"
    )

    record = {
        "candidate_id": cand_id,
        "model": model,
        "seed": seed,
        "quality": quality,
        "height_mm": height_mm,
        "eligible": eligible,
        "readiness": assessment["readiness"],
        "design_fidelity_status": design_fidelity,
        "repair_outcome": repair_report.get("outcome"),
        "stats": assessment["stats"],
        "checks": assessment["checks"],
        "repair_fidelity": repair_report.get("fidelity"),
        "reference_fidelity": ref_fid,
        "resources": resources,
        "server_execution_ms": server_ms,
        "stl": str(stl_path),
        "raw": str(stored_src),
        "preview": str(cdir / "previews" / "contact_sheet.png"),
        "reference_image": str(ref_image) if ref_image else None,
    }
    (cdir / "candidate.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    return record


def generate_candidates(
    project_name: str,
    ref_image: Path,
    *,
    specs: list[tuple[str, int]] | None = None,
    quality: str = "balanced",
    height_mm: float = 180.0,
    base_url: str = "http://127.0.0.1:8188",
) -> dict[str, Any]:
    """Generate independent Best-of-N candidates across models/seeds and rank them."""
    from studio.comfy_client import ComfyClient, ensure_comfy_running, execution_timings, output_files
    from studio.generate import _create_generative_project, _exists, _require_nodes, build_geometry_prompt

    project = resolve_project(project_name) if _exists(project_name) else _create_generative_project(project_name)
    ensure_project_dirs(project)
    plan = specs or [("trellis2", 1), ("pixal3d", 1), ("trellis2", 2)]
    client = ComfyClient(base_url)
    ensure_comfy_running(base_url)
    uploaded = client.upload_image(ref_image)

    records: list[dict[str, Any]] = []
    for model, seed in plan:
        gid = time.strftime("%Y%m%dT%H%M%S") + f"-{model}-s{seed}"
        prompt = build_geometry_prompt(
            model=model,
            image_name=uploaded,
            seed=seed,
            quality=quality,
            generation_id=gid,
            workflow_mode="native",
        )
        _require_nodes(client, prompt)
        with ResourceMonitor() as mon:
            pid = client.submit(prompt)
            entry = client.wait(pid, timeout=1800)
        files = [item for item in output_files(entry) if str(item.get("filename", "")).lower().endswith(".glb")]
        if not files:
            continue
        tmp_glb = project / ".cache" / f"{gid}.glb"
        tmp_glb.parent.mkdir(parents=True, exist_ok=True)
        client.download_output(files[-1], tmp_glb)
        timings = execution_timings(entry)
        rec = store_candidate_from_mesh(
            project,
            tmp_glb,
            model=model,
            seed=seed,
            quality=quality,
            height_mm=height_mm,
            ref_image=ref_image,
            y_up_to_z_up=True,
            resources=mon.summary(),
            server_ms=timings.get("server_execution_ms"),
        )
        tmp_glb.unlink(missing_ok=True)
        records.append(rec)

    selection = select_best_candidate(records)
    return {"project": str(project), "candidates": records, "selection": selection}


def select_best_candidate(candidates: list[dict[str, Any]]) -> dict[str, Any]:
    """Hierarchical multi-objective selection: hard gates -> fidelity -> geometry -> manufacturing."""
    eligible = [c for c in candidates if c.get("eligible")]
    rejected = [c for c in candidates if not c.get("eligible")]
    if not eligible:
        return {"selected": None, "ranked": [], "rejected": [c["candidate_id"] for c in rejected], "reason": "No candidate passed hard eligibility gates."}

    fidelity_rank = {
        "NO_MEANINGFUL_DAMAGE": 0,
        "MINOR_ACCEPTABLE_CHANGES": 1,
        "REVIEW_REQUIRED": 2,
        "FIDELITY_NOT_ASSESSED": 3,
    }

    def _sort_key(c: dict[str, Any]) -> tuple:
        f_tier = fidelity_rank.get(c.get("design_fidelity_status", "FIDELITY_NOT_ASSESSED"), 3)
        ref_iou = (c.get("reference_fidelity") or {}).get("observed_view_silhouette_iou", 0.5)
        comps = c.get("stats", {}).get("components", 99)
        clean_mfg = 0 if c.get("readiness") == "GEOMETRY_VALIDATED" else 1
        warn_count = sum(1 for ch in c.get("checks", []) if ch.get("status") == "warn")
        return (f_tier, -round(ref_iou, 2), 0 if comps == 1 else 1, clean_mfg, warn_count)

    ranked = sorted(eligible, key=_sort_key)
    winner = ranked[0]
    return {
        "selected": winner["candidate_id"],
        "ranked": [c["candidate_id"] for c in ranked],
        "rejected": [c["candidate_id"] for c in rejected],
        "reason": (
            f"Selected {winner['candidate_id']} ({winner['model']}, seed {winner['seed']}): "
            f"readiness={winner['readiness']}, fidelity={winner['design_fidelity_status']}."
        ),
    }


def publish_candidate(project: Path, candidate_id: str, *, allow_review: bool = False) -> dict[str, Any]:
    """Promote an evaluated candidate to the active published design without rerunning inference."""
    cdir = project / "candidates" / candidate_id
    cjson = cdir / "candidate.json"
    if not cjson.is_file():
        raise FileNotFoundError(f"Candidate not found: {cjson}")
    rec = json.loads(cjson.read_text(encoding="utf-8"))
    if not rec.get("eligible"):
        raise ValueError(f"Refusing to publish ineligible candidate {candidate_id}.")
    if rec.get("design_fidelity_status") == "REVIEW_REQUIRED" and not allow_review:
        raise PermissionError(f"Candidate {candidate_id} requires fidelity review; pass allow_review=True to publish.")

    revision = new_revision_id(candidate_id)
    staging = project / ".cache" / "staging" / revision
    if staging.exists():
        shutil.rmtree(staging)
    (staging / "exports" / "stl").mkdir(parents=True, exist_ok=True)
    (staging / "reports").mkdir(parents=True, exist_ok=True)
    (staging / "previews").mkdir(parents=True, exist_ok=True)

    stl_dest = staging / "exports" / "stl" / "mesh.stl"
    shutil.copy2(Path(rec["stl"]), stl_dest)
    for png in (cdir / "previews").glob("*.png"):
        shutil.copy2(png, staging / "previews" / png.name)

    assessment = {
        "revision": revision,
        "readiness": rec["readiness"],
        "design_fidelity_status": rec["design_fidelity_status"],
        "stats": rec["stats"],
        "checks": rec["checks"],
    }
    val_path = staging / "reports" / "mesh_validation.json"
    val_path.write_text(json.dumps(assessment, indent=2), encoding="utf-8")
    (staging / "reports" / "mesh_repair.json").write_text(json.dumps(rec, indent=2), encoding="utf-8")
    write_viewer_files(
        staging,
        {
            "name": project.name,
            "stamp": revision,
            "readiness": rec["readiness"],
            "design_fidelity_status": rec["design_fidelity_status"],
            "parts": [{"name": "mesh", "stl": "/models/mesh.stl", "color": "#C8C2B8", "material": "", "explode": [0, 0, 0]}],
        },
        revision,
    )

    dims = {
        "x": round(float(rec["stats"]["extents_mm"][0]), 2),
        "y": round(float(rec["stats"]["extents_mm"][1]), 2),
        "z": round(float(rec["stats"]["extents_mm"][2]), 2),
        "height": rec["height_mm"],
    }
    manifest_updates = {
        "project_type": "generative",
        "name": project.name,
        "backend": rec["model"],
        "quality": rec["quality"],
        "latest_readiness": rec["readiness"],
        "published_readiness": rec["readiness"],
        "latest_revision": revision,
        "published_revision": revision,
        "published_candidate_id": candidate_id,
        "design_fidelity_status": rec["design_fidelity_status"],
        "published_dimensions_mm": dims,
        "physical_dimensions_mm": dims,
        "manufacturing_artifact": "exports/stl/mesh.stl",
        "manufacturing_checksum": file_sha256(stl_dest),
        "validation": "reports/mesh_validation.json",
        "validation_checksum": file_sha256(val_path),
        "published_manufacturing_fingerprint": manufacturing_fingerprint(),
        "failed_revision": None,
    }
    publish_staging(staging, project, manifest_updates=manifest_updates)
    archive_published(project, revision, summary=f"Published candidate {candidate_id}.", manifest_snapshot=manifest_updates)
    return {"published": True, "revision": revision, "candidate_id": candidate_id, "artifact": str(project / "exports" / "stl" / "mesh.stl")}
