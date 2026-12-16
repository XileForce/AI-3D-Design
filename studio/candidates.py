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
from studio.meshops import assess_print_mesh, center_on_bed, load_manufacturing_mesh, scale_to_dimension
from studio.paths import ensure_project_dirs, resolve_project
from studio.preview import render_mesh_contact_sheet
from studio.repair import repair_progressive
from studio.resources import ResourceMonitor
from studio.revisions import archive_published, new_revision_id, publish_staging
from studio.serve import write_viewer_files


CANONICAL_REF_CAMERAS: dict[str, tuple[tuple[float, float, float], float]] = {
    "front": ((0.0, -1.0, 0.0), 0.0),
    "front_right_3q": ((0.70, -1.0, 0.25), 35.0),
    "front_left_3q": ((-0.70, -1.0, 0.25), -35.0),
    "right_side": ((1.0, 0.0, 0.0), 90.0),
    "left_side": ((-1.0, 0.0, 0.0), -90.0),
    "elevated_3q": ((0.75, -1.0, 0.55), 35.0),
}


def evaluate_reference_fidelity(
    ref_image: Path,
    candidate_stl: Path,
    *,
    aligned_out: Path | None = None,
) -> dict[str, Any]:
    """Compare observed-view silhouette across bounded canonical cameras against the reference image.

    Does not freely search arbitrary orientations; records alignment uncertainty and
    distinguishes observed-view agreement from unseen rear-surface plausibility.
    """
    import pyvista as pv

    ref = Image.open(ref_image).convert("RGB")
    ref_arr = np.asarray(ref, dtype=np.float32) / 255.0
    border = np.concatenate([ref_arr[0, :], ref_arr[-1, :], ref_arr[:, 0], ref_arr[:, -1]], axis=0)
    bg = np.median(border, axis=0)
    ref_mask = np.linalg.norm(ref_arr - bg, axis=2) > 0.12

    def _crop_resize(mask: np.ndarray, size: int = 128) -> tuple[np.ndarray, float]:
        ys, xs = np.where(mask)
        if len(ys) == 0:
            return np.zeros((size, size), dtype=bool), 1.0
        y0, y1 = int(ys.min()), int(ys.max()) + 1
        x0, x1 = int(xs.min()), int(xs.max()) + 1
        h, w = y1 - y0, x1 - x0
        aspect = w / max(h, 1)
        side = max(h, w)
        padded = np.zeros((side, side), dtype=np.uint8)
        y_off = (side - h) // 2
        x_off = (side - w) // 2
        padded[y_off : y_off + h, x_off : x_off + w] = mask[y0:y1, x0:x1].astype(np.uint8) * 255
        resized = Image.fromarray(padded).resize((size, size), Image.Resampling.NEAREST)
        return np.asarray(resized) > 127, aspect

    rm, r_aspect = _crop_resize(ref_mask)

    pv.OFF_SCREEN = True
    mesh = pv.read(candidate_stl)

    scores: list[dict[str, Any]] = []
    best_img: np.ndarray | None = None
    best_score = -1.0

    for view_name, (direction, az_deg) in CANONICAL_REF_CAMERAS.items():
        plotter = pv.Plotter(off_screen=True, window_size=(256, 256))
        plotter.set_background("#ffffff")
        plotter.add_mesh(mesh, color="#404040", smooth_shading=False)
        plotter.enable_parallel_projection()
        center = np.array(plotter.center)
        dir_v = np.array(direction, dtype=float)
        dir_v = dir_v / np.linalg.norm(dir_v)
        span = float(np.max(plotter.bounds[1::2]) - np.min(plotter.bounds[0::2]))
        plotter.camera.up = (0.0, 0.0, 1.0)
        plotter.camera.focal_point = center
        plotter.camera.position = center + dir_v * max(span * 2.4, 20.0)
        plotter.reset_camera()
        img_arr = plotter.screenshot(return_img=True)
        plotter.close()

        rend_mask = np.mean(img_arr[:, :, :3], axis=2) < 245.0
        cm, c_aspect = _crop_resize(rend_mask)
        inter = int(np.sum(rm & cm))
        union = int(np.sum(rm | cm))
        iou = inter / union if union else 0.0
        aspect_agreement = min(r_aspect, c_aspect) / max(r_aspect, c_aspect, 1e-6)
        combined = iou * (0.5 + 0.5 * aspect_agreement)
        scores.append(
            {
                "view": view_name,
                "azimuth_deg": az_deg,
                "iou": round(float(iou), 4),
                "aspect_agreement": round(float(aspect_agreement), 4),
                "combined": round(float(combined), 4),
            }
        )
        if combined > best_score:
            best_score = combined
            best_img = img_arr

    scores.sort(key=lambda s: s["combined"], reverse=True)
    best = scores[0]
    margin = best["combined"] - (scores[1]["combined"] if len(scores) > 1 else 0.0)
    if best["iou"] < 0.35:
        uncertainty = "high"
    elif margin < 0.04:
        uncertainty = "medium"
    else:
        uncertainty = "low"

    if aligned_out is not None and best_img is not None:
        aligned_out.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(best_img[:, :, :3]).save(aligned_out)

    return {
        "observed_view_silhouette_iou": best["iou"],
        "aspect_agreement": best["aspect_agreement"],
        "aligned_view": best["view"],
        "aligned_azimuth_deg": best["azimuth_deg"],
        "alignment_uncertainty": uncertainty,
        "canonical_scores": scores[:3],
        "aligned_render": str(aligned_out) if aligned_out else None,
        "kind": "observed_view_only",
        "note": (
            f"Aligned to canonical '{best['view']}' ({best['azimuth_deg']:+.0f} deg, uncertainty={uncertainty}); "
            "unseen rear surfaces are not directly observed in a single reference."
        ),
    }


def store_candidate_from_mesh(
    project: Path,
    source_mesh: Path,
    *,
    model: str,
    seed: int,
    quality: str,
    height_mm: float,
    dimension_axis: str = "height",
    ref_image: Path | None = None,
    y_up_to_z_up: bool = True,
    resources: dict[str, Any] | None = None,
    server_ms: int | None = None,
    description: str = "",
    known_dimensions_mm: dict[str, float] | None = None,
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
    scaled = center_on_bed(scale_to_dimension(raw_mesh, height_mm, axis=dimension_axis))
    repaired, repair_report = repair_progressive(scaled, physical_mm=True)
    seated = center_on_bed(repaired)
    measured = float(max(seated.extents[0], seated.extents[1])) if dimension_axis == "length" else float(seated.extents[2])
    if abs(measured - height_mm) > max(0.25, height_mm * 0.005):
        seated = center_on_bed(scale_to_dimension(seated, height_mm, axis=dimension_axis))

    stl_path = cdir / "candidate.stl"
    seated.export(stl_path)
    stl_sha = file_sha256(stl_path)
    assessment = assess_print_mesh(stl_path, requested_height_mm=height_mm, dimension_axis=dimension_axis)
    design_fidelity = repair_report.get("design_fidelity_status", "FIDELITY_NOT_ASSESSED")
    render_mesh_contact_sheet(stl_path, cdir / "previews", cand_id, image_size=(640, 480))

    ref_fid = evaluate_reference_fidelity(ref_image, stl_path) if (ref_image and ref_image.is_file()) else None
    from studio.specs import assess_dimensional_accuracy

    dim_acc = assess_dimensional_accuracy(
        assessment["stats"]["extents_mm"],
        description=description,
        known_dimensions_mm=known_dimensions_mm,
        dimension_axis=dimension_axis,
        requested_size_mm=height_mm,
    )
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
        "dimension_axis": dimension_axis,
        "eligible": eligible,
        "readiness": assessment["readiness"],
        "design_fidelity_status": design_fidelity,
        "requirements_sha256": (
            __import__("hashlib")
            .sha256(
                json.dumps(
                    {"description": description, "known_dimensions_mm": known_dimensions_mm or {}, "dimension_axis": dimension_axis, "height_mm": height_mm},
                    sort_keys=True,
                ).encode("utf-8")
            )
            .hexdigest()[:16]
            if (description or known_dimensions_mm)
            else None
        ),
        "description": description,
        "known_dimensions_mm": known_dimensions_mm,
        "dimensional_accuracy": dim_acc,
        "repair_outcome": repair_report.get("outcome"),
        "stats": assessment["stats"],
        "checks": assessment["checks"],
        "repair_fidelity": repair_report.get("fidelity"),
        "reference_fidelity": ref_fid,
        "resources": resources,
        "server_execution_ms": server_ms,
        "stl": str(stl_path),
        "stl_sha256": stl_sha,
        "raw": str(stored_src),
        "raw_sha256": file_sha256(stored_src),
        "preview": str(cdir / "previews" / "contact_sheet.png"),
        "reference_image": str(ref_image) if ref_image else None,
        "reference_sha256": file_sha256(ref_image) if (ref_image and ref_image.is_file()) else None,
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
    dimension_axis: str = "height",
    base_url: str = "http://127.0.0.1:8188",
    cancel_event: Any = None,
    on_stage: Any = None,
    on_prompt_id: Any = None,
    description: str = "",
    known_dimensions_mm: dict[str, float] | None = None,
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
    for idx, (model, seed) in enumerate(plan, start=1):
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("Candidate generation cancelled by user.")
        if on_stage is not None:
            on_stage(
                f"Generating candidate {idx}/{len(plan)}",
                f"Running {model.upper()} (seed {seed}, {quality}) on GPU...",
            )
        gid = time.strftime("%Y%m%dT%H%M%S") + f"-{model}-s{seed}"
        try:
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
                if on_prompt_id is not None:
                    on_prompt_id(pid)
                entry = client.wait(pid, timeout=1800)
            if cancel_event is not None and cancel_event.is_set():
                raise RuntimeError("Candidate generation cancelled by user.")
            files = [item for item in output_files(entry) if str(item.get("filename", "")).lower().endswith(".glb")]
            if not files:
                raise RuntimeError("Generation completed without a GLB artifact.")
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
                dimension_axis=dimension_axis,
                ref_image=ref_image,
                y_up_to_z_up=True,
                resources=mon.summary(),
                server_ms=timings.get("server_execution_ms"),
                description=description,
                known_dimensions_mm=known_dimensions_mm,
            )
            rec["prompt_id"] = pid
            tmp_glb.unlink(missing_ok=True)
            records.append(rec)
        except Exception as exc:
            if cancel_event is not None and cancel_event.is_set():
                raise
            records.append(
                {
                    "candidate_id": f"failed-{gid}",
                    "model": model,
                    "seed": seed,
                    "quality": quality,
                    "height_mm": height_mm,
                    "dimension_axis": dimension_axis,
                    "eligible": False,
                    "readiness": "GENERATION_FAILED",
                    "design_fidelity_status": "FIDELITY_NOT_ASSESSED",
                    "error": str(exc),
                }
            )

    selection = select_best_candidate(records)
    return {"project": str(project), "candidates": records, "selection": selection}


def target_faces_for_print(height_mm: float, nozzle_mm: float = 0.4) -> int:
    """Scale mesh triangle budget to physical print dimensions and nozzle diameter."""
    scale = max(float(height_mm), 10.0) / max(float(nozzle_mm), 0.2)
    return int(min(350_000, max(25_000, scale * 450)))


def visual_requirement_state(candidate: dict[str, Any]) -> str:
    """Classify mandatory visual requirements without treating a missing or unqualified review as success."""
    from studio.critic import is_critic_qualified

    vr = candidate.get("visual_review") or {}
    if not vr or not vr.get("available") or vr.get("review_status") in {"unavailable", "incomplete"}:
        return "unverified"
    if not is_critic_qualified(vr):
        return "advisory_unqualified"
    failed = list(vr.get("mandatory_requirements_failed") or [])
    if failed:
        return "failed"
    if vr.get("unobservable_requirements"):
        return "not_observable"
    return "satisfied"


def manual_visual_approval_matches(candidate: dict[str, Any]) -> bool:
    approval = candidate.get("manual_visual_approval") or {}
    sha = approval.get("geometry_sha256")
    if not sha or sha != candidate.get("stl_sha256"):
        return False
    cand_req = candidate.get("requirements_sha256") or (candidate.get("visual_review") or {}).get("requirements_sha256")
    if cand_req and approval.get("requirements_sha256") != cand_req:
        return False
    return True


def manual_dimension_revision_matches(candidate: dict[str, Any]) -> bool:
    rev = candidate.get("manual_dimension_revision") or {}
    sha = rev.get("geometry_sha256")
    if not sha or sha != candidate.get("stl_sha256") or not str(rev.get("reason") or "").strip():
        return False
    cand_req = candidate.get("requirements_sha256") or (candidate.get("visual_review") or {}).get("requirements_sha256")
    if cand_req and rev.get("requirements_sha256") != cand_req:
        return False
    return True


def publication_block_reason(candidate: dict[str, Any]) -> str | None:
    """Why this candidate cannot be published. Exploration uses a separate gate."""
    if not candidate.get("eligible"):
        return "Geometry is not eligible for publication."
    if candidate.get("rejected_by_correction_guard"):
        return "Candidate was rejected by the correction guard."
    dim = candidate.get("dimensional_accuracy") or {}
    if dim.get("checked") and not dim.get("passed") and not manual_dimension_revision_matches(candidate):
        return (
            f"Dimensional accuracy failed ({dim.get('status')}: max error {dim.get('max_error_pct')}%). "
            "Visual approval cannot override dimensional distortion; provide an explicit dimension revision or regenerate."
        )
    state = visual_requirement_state(candidate)
    candidate["visual_requirement_state"] = state
    if state == "failed":
        return "A confirmed mandatory visual requirement failed. Manual approval cannot publish it."
    if state == "satisfied":
        return None
    if manual_visual_approval_matches(candidate):
        return None
    if state == "advisory_unqualified":
        return "Visual critic is unqualified (findings are advisory only). Approve this exact geometry checksum and requirements to publish."
    if state == "not_observable":
        return "Visual requirements are not observable. Approve this exact geometry checksum to publish."
    return "Visual inference is unavailable. Approve this exact geometry checksum to publish valid geometry."


def write_candidate_record(project: Path, record: dict[str, Any]) -> None:
    """Persist a candidate record inside its own candidate directory."""
    cid = str(record.get("candidate_id") or "")
    root = (project / "candidates").resolve()
    cdir = (root / cid).resolve()
    if not cid or cdir.parent != root:
        raise ValueError(f"Invalid candidate path: {cid}")
    cdir.mkdir(parents=True, exist_ok=True)
    (cdir / "candidate.json").write_text(json.dumps(record, indent=2), encoding="utf-8")


def select_best_candidate(
    candidates: list[dict[str, Any]],
    *,
    allow_review: bool = False,
    require_visual_clearance: bool = False,
    purpose: str | None = None,
) -> dict[str, Any]:
    """Select a candidate for exploration or for publication.

    Exploration may keep geometry that has a correctable mandatory visual defect.
    Publication never treats a confirmed failure, or a missing review, as accepted.
    """
    exploring = purpose == "exploration"
    publishing = purpose == "publication" or (purpose is None and require_visual_clearance)
    rejected: list[dict[str, Any]] = []
    eligible: list[dict[str, Any]] = []
    for cand in candidates:
        state = visual_requirement_state(cand)
        cand["visual_requirement_state"] = state
        visually_clear = state == "satisfied" or manual_visual_approval_matches(cand)
        blocked = (
            not cand.get("eligible")
            or cand.get("rejected_by_correction_guard")
            or (not allow_review and cand.get("design_fidelity_status") == "REVIEW_REQUIRED")
            or (state == "failed" and not exploring)
            or (publishing and not visually_clear)
        )
        if blocked:
            rejected.append(cand)
        else:
            eligible.append(cand)
    if not eligible:
        return {
            "selected": None,
            "ranked": [],
            "rejected": [c["candidate_id"] for c in rejected],
            "automatic_acceptance": False,
            "reason": "No candidate passed hard eligibility and mandatory visual gates.",
        }

    fidelity_rank = {
        "NO_MEANINGFUL_DAMAGE": 0,
        "MINOR_ACCEPTABLE_CHANGES": 1,
        "REVIEW_REQUIRED": 2,
        "FIDELITY_NOT_ASSESSED": 3,
    }
    visual_sev_rank = {"none": 0, "minor": 1, "major": 2, "critical": 3}

    def _sort_key(c: dict[str, Any]) -> tuple:
        from studio.critic import is_critic_qualified

        f_tier = fidelity_rank.get(c.get("design_fidelity_status", "FIDELITY_NOT_ASSESSED"), 3)
        vr = c.get("visual_review") or {}
        state = c.get("visual_requirement_state") or visual_requirement_state(c)
        qualified = is_critic_qualified(vr)
        if qualified and vr.get("available") and state not in {"unverified", "advisory_unqualified"}:
            v_unreviewed = 0
            v_sev = visual_sev_rank.get(str(vr.get("severity", "none")).lower(), 0)
            v_confirmed = len(vr.get("confirmed_findings") or [])
            v_mandatory = len(vr.get("mandatory_requirements_failed") or [])
            blinded_pref = 0 if c.get("blinded_comparison_winner") else 1
        else:
            v_unreviewed = 1
            v_sev = 0
            v_confirmed = 0
            v_mandatory = 0
            blinded_pref = 1
        rf = c.get("reference_fidelity") or {}
        ref_iou = float(rf.get("observed_view_silhouette_iou", 0.5))
        ref_aspect = float(rf.get("aspect_agreement", 1.0))
        ref_score = ref_iou * (0.5 + 0.5 * ref_aspect)
        comps = c.get("stats", {}).get("components", 99)
        clean_mfg = 0 if c.get("readiness") == "GEOMETRY_VALIDATED" else 1
        warn_count = sum(1 for ch in c.get("checks", []) if ch.get("status") == "warn")
        dim_acc = c.get("dimensional_accuracy") or {}
        dim_fail = 1 if (dim_acc.get("checked") and not dim_acc.get("passed")) else 0
        return (
            dim_fail,
            f_tier,
            v_mandatory,
            v_sev,
            v_unreviewed,
            v_confirmed,
            blinded_pref,
            -round(ref_score, 3),
            0 if comps == 1 else 1,
            clean_mfg,
            warn_count,
        )

    ranked = sorted(eligible, key=_sort_key)
    winner = ranked[0]
    win_dim = winner.get("dimensional_accuracy") or {}
    dim_ok = not (win_dim.get("checked") and not win_dim.get("passed"))
    return {
        "selected": winner["candidate_id"],
        "ranked": [c["candidate_id"] for c in ranked],
        "rejected": [c["candidate_id"] for c in rejected],
        "automatic_acceptance": visual_requirement_state(winner) == "satisfied" and dim_ok,
        "visual_requirement_state": visual_requirement_state(winner),
        "purpose": purpose or ("publication" if publishing else "exploration" if exploring else "ranking"),
        "reason": (
            f"Selected {winner['candidate_id']} ({winner['model']}, seed {winner['seed']}): "
            f"readiness={winner['readiness']}, fidelity={winner['design_fidelity_status']}."
        ),
    }


def publish_candidate(
    project: Path,
    candidate_id: str,
    *,
    allow_review: bool = False,
    approved_sha256: str | None = None,
    manual_visual_sha: str | None = None,
    manual_requirements_sha: str | None = None,
    approved_dimension_revision: bool = False,
    dimension_revision_reason: str | None = None,
    cancel_event: Any = None,
) -> dict[str, Any]:
    """Promote an evaluated candidate to the active published design after live integrity & geometry checks."""
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("Candidate publication cancelled before commit.")
    cands_root = (project / "candidates").resolve()
    cdir = (cands_root / candidate_id).resolve()
    if not candidate_id or cdir.parent != cands_root:
        raise ValueError(f"Invalid candidate path: {candidate_id}")
    cjson = cdir / "candidate.json"
    if not cjson.is_file():
        raise FileNotFoundError(f"Candidate not found: {cjson}")
    rec = json.loads(cjson.read_text(encoding="utf-8"))
    if rec.get("design_fidelity_status") == "UNACCEPTABLE_RECONSTRUCTION":
        raise PermissionError("Unacceptable reconstruction cannot be published.")
    if not rec.get("eligible"):
        raise ValueError(f"Refusing to publish ineligible candidate {candidate_id}.")
    stl_src = (cdir / "candidate.stl").resolve()
    if not stl_src.is_file() or stl_src.parent != cdir:
        raise FileNotFoundError(f"Candidate STL missing or outside candidate directory: {stl_src}")
    recorded_sha = rec.get("stl_sha256")
    if not recorded_sha:
        raise ValueError(f"Candidate {candidate_id} is missing required stl_sha256 integrity checksum.")
    live_stl_sha = file_sha256(stl_src)
    if live_stl_sha != recorded_sha:
        raise ValueError(f"Candidate STL checksum mismatch for {candidate_id}; refusing to publish tampered artifact.")
    if rec.get("design_fidelity_status") == "REVIEW_REQUIRED":
        if not allow_review:
            raise PermissionError(f"Candidate {candidate_id} requires fidelity review; pass allow_review=True to publish.")
        if not approved_sha256 or approved_sha256 != live_stl_sha:
            raise PermissionError(
                f"Candidate {candidate_id} requires explicit approved_sha256 matching {live_stl_sha[:12]}."
            )
    if manual_visual_sha:
        if manual_visual_sha != live_stl_sha:
            raise PermissionError("Manual visual approval checksum does not match this candidate.")
        cand_req = rec.get("requirements_sha256") or (rec.get("visual_review") or {}).get("requirements_sha256")
        if manual_requirements_sha and cand_req and manual_requirements_sha != cand_req:
            raise PermissionError("Manual visual approval requirements checksum does not match this candidate.")
        if visual_requirement_state(rec) == "failed":
            raise PermissionError("A confirmed mandatory visual failure cannot be published by manual approval.")
        if visual_requirement_state(rec) != "satisfied":
            rec["manual_visual_approval"] = {
                "geometry_sha256": live_stl_sha,
                "requirements_sha256": cand_req,
                "source": "explicit",
            }
            cjson.write_text(json.dumps(rec, indent=2), encoding="utf-8")
    dim_axis = str(rec.get("dimension_axis") or "height")
    live_assessment = assess_print_mesh(stl_src, requested_height_mm=rec.get("height_mm"), dimension_axis=dim_axis)
    if live_assessment["readiness"] not in {"GEOMETRY_VALIDATED", "VALIDATED_WITH_WARNINGS"}:
        raise ValueError(f"Live geometry revalidation failed for {candidate_id}: {live_assessment['readiness']}")

    # Live dimensional revalidation on actual manufacturing geometry
    prior_dim = rec.get("dimensional_accuracy") or {}
    if prior_dim.get("checked") or rec.get("known_dimensions_mm") or rec.get("description"):
        from studio.specs import assess_dimensional_accuracy

        live_dim = assess_dimensional_accuracy(
            live_assessment["stats"]["extents_mm"],
            description=str(rec.get("description") or ""),
            known_dimensions_mm=rec.get("known_dimensions_mm"),
            dimension_axis=dim_axis,
            requested_size_mm=rec.get("height_mm"),
        )
        if live_dim.get("checked"):
            rec["dimensional_accuracy"] = live_dim
        effective_dim = live_dim if live_dim.get("checked") else prior_dim
        if effective_dim.get("checked") and not effective_dim.get("passed"):
            if approved_dimension_revision and str(dimension_revision_reason or "").strip():
                cand_req = rec.get("requirements_sha256") or (rec.get("visual_review") or {}).get("requirements_sha256")
                rec["manual_dimension_revision"] = {
                    "geometry_sha256": live_stl_sha,
                    "requirements_sha256": cand_req,
                    "reason": str(dimension_revision_reason).strip(),
                }
                cjson.write_text(json.dumps(rec, indent=2), encoding="utf-8")
            elif not manual_dimension_revision_matches(rec):
                raise PermissionError(
                    f"Dimensional validation failed ({effective_dim.get('status')}: max error {effective_dim.get('max_error_pct')}%). "
                    "Visual approval cannot override dimensional distortion."
                )

    block = publication_block_reason(rec)
    if block:
        raise PermissionError(block)

    revision = new_revision_id(candidate_id)
    staging = project / ".cache" / "staging" / revision
    if staging.exists():
        shutil.rmtree(staging)
    (staging / "exports" / "stl").mkdir(parents=True, exist_ok=True)
    (staging / "reports").mkdir(parents=True, exist_ok=True)
    (staging / "previews").mkdir(parents=True, exist_ok=True)

    stl_dest = staging / "exports" / "stl" / "mesh.stl"
    shutil.copy2(stl_src, stl_dest)
    for png in (cdir / "previews").glob("*.png"):
        shutil.copy2(png, staging / "previews" / png.name)

    assessment = {
        "revision": revision,
        "readiness": live_assessment["readiness"],
        "design_fidelity_status": rec["design_fidelity_status"],
        "stats": live_assessment["stats"],
        "checks": live_assessment["checks"],
    }
    val_path = staging / "reports" / "mesh_validation.json"
    val_path.write_text(json.dumps(assessment, indent=2), encoding="utf-8")
    (staging / "reports" / "mesh_repair.json").write_text(json.dumps(rec, indent=2), encoding="utf-8")
    write_viewer_files(
        staging,
        {
            "name": project.name,
            "stamp": revision,
            "readiness": live_assessment["readiness"],
            "design_fidelity_status": rec["design_fidelity_status"],
            "parts": [{"name": "mesh", "stl": "/models/mesh.stl", "color": "#C8C2B8", "material": "", "explode": [0, 0, 0]}],
        },
        revision,
    )

    ext = live_assessment["stats"]["extents_mm"]
    dims = {
        "x": round(float(ext[0]), 2),
        "y": round(float(ext[1]), 2),
        "z": round(float(ext[2]), 2),
        "actual_height_mm": round(float(ext[2]), 2),
        "requested_size_mm": rec.get("height_mm"),
        "dimension_axis": dim_axis,
        "height": round(float(ext[2]), 2),
    }
    manifest_updates = {
        "project_type": "generative",
        "name": project.name,
        "backend": rec["model"],
        "quality": rec["quality"],
        "latest_readiness": live_assessment["readiness"],
        "published_readiness": live_assessment["readiness"],
        "latest_revision": revision,
        "published_revision": revision,
        "published_candidate_id": candidate_id,
        "design_fidelity_status": rec["design_fidelity_status"],
        "requested_dimensions_mm": {dim_axis: rec.get("height_mm")} if rec.get("height_mm") else None,
        "dimension_axis": dim_axis,
        "published_dimensions_mm": dims,
        "physical_dimensions_mm": dims,
        "manufacturing_artifact": "exports/stl/mesh.stl",
        "manufacturing_checksum": file_sha256(stl_dest),
        "validation": "reports/mesh_validation.json",
        "validation_checksum": file_sha256(val_path),
        "published_manufacturing_fingerprint": manufacturing_fingerprint(),
        "failed_revision": None,
        "slice_verified": False,
    }
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("Candidate publication cancelled before commit.")
    publish_staging(staging, project, manifest_updates=manifest_updates, commit_gate=cancel_event)
    archive_published(project, revision, summary=f"Published candidate {candidate_id}.", manifest_snapshot=manifest_updates)
    return {"published": True, "revision": revision, "manufacturing_checksum": live_stl_sha, "candidate_id": candidate_id, "artifact": str(project / "exports" / "stl" / "mesh.stl")}
