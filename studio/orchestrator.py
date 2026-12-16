"""End-to-end Text-to-3D and design orchestration."""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from typing import Any

from studio.comfy_client import ComfyError
from studio.fingerprint import file_sha256
from studio.generate import _create_generative_project, _exists, generate_from_image
from studio.image_gen import generate_reference_image
from studio.intent import DesignBrief, DesignRequest, brief_from_request, load_persisted_brief, parse_revision_instruction, persist_design_brief, quality_mode_config, route_design
from studio.paths import ensure_project_dirs, resolve_project


def run_text_to_3d(
    project_name: str,
    prompt_text: str,
    *,
    model: str = "trellis2",
    quality: str = "balanced",
    height_mm: float = 180.0,
    seed: int = 1,
    style: str = "neutral clay sculpture",
    max_ref_attempts: int = 2,
    base_url: str = "http://127.0.0.1:8188",
    slice_after: bool = True,
    dimension_axis: str = "height",
    cancel_event: Any = None,
    on_stage: Any = None,
    on_prompt_id: Any = None,
    allow_unsuitable_reference: bool = False,
    defer_publish: bool = False,
) -> dict[str, Any]:
    """Generate a local reference image with FLUX.2 Klein 4B, assess it, and build a validated 3D mesh."""
    project = resolve_project(project_name) if _exists(project_name) else _create_generative_project(project_name)
    ensure_project_dirs(project)
    brief = DesignBrief(description=prompt_text, artistic_requirements=[style], quality_mode=quality)
    routing = route_design(brief, project_dir=project)
    (project / "reports").mkdir(parents=True, exist_ok=True)
    (project / "reports" / "design_brief.json").write_text(
        json.dumps({"brief": brief.as_dict(), "routing": routing}, indent=2),
        encoding="utf-8",
    )

    ref_attempts: list[dict[str, Any]] = []
    chosen_ref: dict[str, Any] | None = None
    for attempt in range(max(1, max_ref_attempts)):
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("Generation cancelled by user.")
        if on_stage is not None:
            on_stage("Generating reference artwork", f"Running FLUX.2 Klein 4B locally (attempt {attempt + 1})...")
        ref_meta = generate_reference_image(
            project,
            prompt_text,
            style=style,
            seed=seed + attempt,
            quality=quality,
            base_url=base_url,
            on_submitted=on_prompt_id,
        )
        ref_attempts.append(ref_meta)
        if ref_meta["assessment"]["suitable"]:
            chosen_ref = ref_meta
            break
    if chosen_ref is None:
        if allow_unsuitable_reference and ref_attempts:
            chosen_ref = ref_attempts[-1]
        else:
            raise RuntimeError(
                "Generated reference image did not pass suitability checks after maximum attempts; "
                "refine the prompt or supply a reference image."
            )

    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("Generation cancelled by user.")
    if on_stage is not None:
        on_stage("Creating 3D geometry", f"Running {model.upper()} ({quality}) on GPU...")
    assert chosen_ref is not None
    gen_meta = generate_from_image(
        project_name,
        Path(chosen_ref["image"]),
        model=model,
        quality=quality,
        seed=seed,
        height_mm=height_mm,
        base_url=base_url,
        dimension_axis=dimension_axis,
        on_submitted=on_prompt_id,
        cancel_event=cancel_event,
        defer_publish=defer_publish,
    )

    slice_report = None
    if slice_after and gen_meta.get("mesh", {}).get("published"):
        from studio.manufacturing import prepare_project

        slice_report = prepare_project(project)

    return {
        "project": str(project),
        "routing": routing,
        "reference": chosen_ref,
        "reference_attempts": len(ref_attempts),
        "generation": gen_meta,
        "slice": slice_report,
    }


def _stage_supplied_reference(project: Path, ref_src: Path) -> Path:
    """Preserve a user-supplied reference inside project/references/ without overwriting originals."""
    src = ref_src.resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Supplied reference image not found: {ref_src}")
    ref_dir = project / "references"
    ref_dir.mkdir(parents=True, exist_ok=True)
    sha8 = file_sha256(src)[:8]
    dest = ref_dir / f"supplied_{sha8}{src.suffix.lower() or '.png'}"
    if src != dest.resolve():
        shutil.copy2(src, dest)
    latest = ref_dir / "latest_reference.png"
    if src != latest.resolve():
        shutil.copy2(src, latest)
    return dest


def _stage_supplied_references(project: Path, refs: list[str]) -> dict[str, Any]:
    """Preserve all supplied reference images with immutable identities and provenance."""
    staged: list[dict[str, Any]] = []
    for idx, raw_ref in enumerate(refs):
        src = Path(raw_ref).resolve()
        if not src.is_file():
            raise FileNotFoundError(f"Supplied reference image not found: {raw_ref}")
        ref_dir = project / "references"
        ref_dir.mkdir(parents=True, exist_ok=True)
        sha = file_sha256(src)
        dest = ref_dir / f"supplied_{sha[:8]}{src.suffix.lower() or '.png'}"
        if src != dest.resolve():
            shutil.copy2(src, dest)
        if idx == 0:
            latest = ref_dir / "latest_reference.png"
            if src != latest.resolve():
                shutil.copy2(src, latest)
        staged.append({"path": str(dest), "sha256": sha, "primary": idx == 0})
    mode = "single_view_reconstruction_multi_view_eval" if len(staged) > 1 else "single_view_reconstruction"
    (project / "references" / "provenance.json").write_text(
        json.dumps({"mode": mode, "references": staged}, indent=2),
        encoding="utf-8",
    )
    return {
        "image": staged[0]["path"],
        "images": [s["path"] for s in staged],
        "sha256": staged[0]["sha256"],
        "source": "user_supplied",
        "reconstruction_mode": mode,
        "provenance": staged,
    }


def apply_cad_parameter_revision(
    proj_dir: Path,
    instruction: str,
    *,
    quality: str = "final",
    cancel_event: Any = None,
) -> dict[str, Any]:
    """Apply a supported dimensional revision without editing src/design.py.

    The new value is validated and stored as a parameter override, then the
    design is rebuilt. This path does not call a generative model.
    """
    from studio.manifest import read_manifest
    from studio.parameters import commit_parameter_overrides, read_override_values
    from studio.pipeline import load_design, load_parameters

    design_file = proj_dir / "src" / "design.py"
    if not design_file.is_file():
        return {"status": "needs_cad_agent", "message": "No src/design.py found for CAD revision."}

    man = read_manifest(proj_dir)
    parameter_set = load_parameters(proj_dir)
    params = parameter_set.with_overrides(read_override_values(proj_dir)).as_dict()
    current_dims = dict(man.get("published_dimensions_mm") or {})
    if not current_dims:
        for k_axis, cands in (
            ("length", ("length_mm", "length", "len_mm", "x_mm", "size_mm")),
            ("width", ("width_mm", "width", "y_mm")),
            ("height", ("height_mm", "total_height", "height", "z_mm")),
        ):
            v = next((params[c] for c in cands if c in params and isinstance(params[c], (int, float))), None)
            if v is not None:
                current_dims[k_axis] = float(v)
    default_axis = str(man.get("dimension_axis") or "height")
    parsed = parse_revision_instruction(
        instruction,
        current_dims=current_dims,
        default_axis=default_axis,
        project_type="cad",
    )
    if parsed.get("needs_clarification"):
        return {
            "status": "needs_clarification",
            "parsed": parsed,
            "message": parsed.get("clarification_question") or "Please clarify the requested CAD dimension.",
        }
    if not parsed.get("valid", True):
        return {
            "status": "invalid",
            "parsed": parsed,
            "message": parsed.get("validation_error") or "Requested dimension is outside printable bounds.",
        }
    if not parsed.get("is_whole_object_scale") or parsed.get("target_mm") is None:
        return {
            "status": "needs_cad_agent",
            "parsed": parsed,
            "message": (
                f"Revision '{instruction}' ({parsed.get('interpretation', '')}) requires structural CAD edits. "
                "Ask the Cursor agent to update src/design.py while preserving existing interfaces."
            ),
        }
    axis = str(parsed.get("axis") or default_axis)
    target_mm = float(parsed["target_mm"])
    axis_candidates = {
        "length": ("length_mm", "length", "len_mm", "x_mm", "size_mm"),
        "width": ("width_mm", "width", "y_mm", "size_mm"),
        "height": ("height_mm", "total_height", "height", "z_mm", "size_mm"),
    }.get(axis, ("height_mm", "height", "size_mm"))

    matched_key = next(
        (
            key
            for key in axis_candidates
            if key in params and isinstance(params[key], (int, float)) and not isinstance(params[key], bool)
        ),
        None,
    )
    if matched_key is None:
        return {
            "status": "needs_cad_agent",
            "parsed": parsed,
            "message": (
                f"No direct '{axis}' parameter found in {proj_dir.name}/src/design.py params ({list(params.keys())}). "
                "Ask the Cursor agent to update the CAD geometry cleanly."
            ),
        }

    old_val = float(params[matched_key])
    if parsed.get("mode") == "scale_factor":
        new_val = round(old_val * float(parsed["factor"]), 3)
    elif parsed.get("mode") == "relative_delta":
        new_val = round(old_val + float(parsed["delta_mm"]), 3)
    else:
        new_val = round(target_mm, 3)

    if abs(new_val - old_val) < 1e-4:
        return {
            "status": "needs_cad_agent",
            "parsed": parsed,
            "message": f"Parameter '{matched_key}' is already {old_val} mm; no change applied.",
        }

    spec = parameter_set.spec(matched_key)
    if spec is not None and (spec.computed or not spec.editable):
        return {
            "status": "needs_cad_agent",
            "parsed": parsed,
            "message": (
                f"Parameter '{matched_key}' is computed in src/design.py and cannot be overridden. "
                "Ask the Cursor agent to update the CAD design."
            ),
        }

    source_before = design_file.read_bytes()
    prior_overrides = read_override_values(proj_dir)
    committed = commit_parameter_overrides(
        proj_dir,
        {matched_key: new_val},
        quality=quality,
        cancel_event=cancel_event,
    )
    if design_file.read_bytes() != source_before:
        raise RuntimeError(f"Parameter revision edited {design_file}. Overrides must leave the design source unchanged.")
    if committed.get("status") == "invalid":
        return {
            "status": "invalid",
            "parsed": parsed,
            "errors": committed.get("errors"),
            "message": committed.get("message"),
        }
    if committed.get("status") != "completed":
        return {
            "status": "failed",
            "parsed": parsed,
            "message": committed.get("message") or f"Rebuilding with {matched_key}={new_val:g} mm failed.",
        }

    from studio.revisions import restore_revision

    prev_revision = man.get("published_revision")
    new_man = read_manifest(proj_dir)
    new_design, _ = load_design(proj_dir)
    new_dims = new_man.get("published_dimensions_mm") or dict(new_design.parameters)
    if new_dims == current_dims and current_dims:
        commit_parameter_overrides(
            proj_dir,
            prior_overrides,
            quality=quality,
            cancel_event=cancel_event,
            replace=True,
        )
        if prev_revision:
            try:
                restore_revision(proj_dir, str(prev_revision))
            except Exception:
                pass
        return {
            "status": "needs_cad_agent",
            "parsed": parsed,
            "message": (
                f"Updated {matched_key} -> {new_val}, but published dimensions did not change; "
                "restored previous overrides and published artifacts. Ask Cursor agent to inspect."
            ),
        }

    return {
        "status": "completed",
        "project": str(proj_dir),
        "parsed": parsed,
        "published": True,
        "parameter_updated": {matched_key: {"from": old_val, "to": new_val}},
        "published_dimensions_mm": new_dims,
        "parameter_revision": committed.get("revision"),
        "source_unchanged": True,
        "inference": "not_used",
        "generation": {
            "readiness": committed.get("readiness"),
            "mesh": {"published": True},
            "prompt_id": None,
        },
    }


def _bind_published_reports(project: Path, visual_review: dict[str, Any] | None, published_revision: str | None, published_sha: str | None) -> None:
    """Attach reports to the published geometry only when their checksum already matches it."""
    reports = project / "reports"
    reports.mkdir(parents=True, exist_ok=True)

    def _bind(path: Path, payload: dict[str, Any] | None) -> None:
        if not isinstance(payload, dict):
            return
        report_sha = payload.get("geometry_sha256")
        if published_sha and report_sha == published_sha:
            bound = dict(payload)
            bound["published_revision"] = published_revision
            bound["published_geometry_sha256"] = published_sha
            bound["stale"] = False
        else:
            bound = dict(payload)
            bound.pop("published_revision", None)
            bound.pop("published_geometry_sha256", None)
            bound["stale"] = True
            bound["stale_reason"] = "Report geometry checksum does not match the published geometry."
            bound["report_geometry_sha256"] = report_sha
        path.write_text(json.dumps(bound, indent=2), encoding="utf-8")

    _bind(reports / "visual_review.json", visual_review)
    hist = reports / "correction_history.json"
    if hist.is_file():
        try:
            _bind(hist, json.loads(hist.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            pass


def _publish_staged_mesh(project: Path, mesh: dict[str, Any], cancel_event: Any) -> dict[str, Any]:
    from studio.revisions import archive_published, publish_staging

    fields = dict(mesh.get("manifest_fields") or {})
    publish_staging(Path(mesh["staging_dir"]), project, manifest_updates=fields, commit_gate=cancel_event)
    archive_published(project, str(fields.get("published_revision")), summary="Published staged Standard result.", manifest_snapshot=fields)
    return {
        "published": True,
        "revision": fields.get("published_revision"),
        "manufacturing_checksum": fields.get("manufacturing_checksum"),
    }


def _snapshot_accepted(project: Path) -> str | None:
    """Archive the current accepted project so a failed manufacturing commit can restore it."""
    from studio.manifest import read_manifest
    from studio.revisions import archive_published

    try:
        manifest = read_manifest(project)
    except (OSError, json.JSONDecodeError, FileNotFoundError):
        return None
    revision = manifest.get("published_revision")
    if not revision:
        return None
    revision = str(revision)
    if not (project / "archive" / revision).exists():
        archive_published(
            project,
            revision,
            summary="Accepted project preserved before manufacturing publication.",
            manifest_snapshot=manifest,
        )
    return revision


def _restore_accepted(project: Path, revision: str | None) -> bool:
    if not revision:
        return False
    from studio.revisions import restore_revision

    restore_revision(project, revision)
    return True


def _prepare_manufacturing_slice(project: Path, request: DesignRequest, geometry_stl: Path) -> dict[str, Any]:
    """Slice before publication. A failure leaves the accepted project untouched."""
    if not (request.slice_after or (request.manufacturing_objectives or "").strip()):
        return {"requested": False, "ok": True}
    from studio.intent import manufacturing_objective_preferences
    from studio.manufacturing import prepare_project
    from studio.slicer import normalize_sliced_candidate, parse_manufacturing_objectives, rank_sliced_candidates

    try:
        report = prepare_project(project, brief_from_request(request), artifact_path=geometry_stl)
    except Exception as exc:
        return {
            "requested": True,
            "ok": False,
            "status": "manufacturing_failed",
            "note": f"Slicing failed before publication. The previous design was preserved. {exc}",
        }
    entry = normalize_sliced_candidate({"candidate_id": "selected", "stl_sha256": file_sha256(geometry_stl)}, report)
    objectives = parse_manufacturing_objectives(request.manufacturing_objectives or "")
    prefs = list(objectives.get("preferences") or [])
    for pref in manufacturing_objective_preferences(request.manufacturing_objective):
        if pref not in prefs:
            prefs.append(pref)
    objectives["preferences"] = prefs
    ranked = rank_sliced_candidates([entry], objectives)
    if not report.get("verified") or not ranked.get("hard_constraints_satisfied"):
        status = "constraints_unmet" if report.get("verified") else "manufacturing_failed"
        return {
            "requested": True,
            "ok": False,
            "status": status,
            "note": ranked.get("reason") or report.get("error") or "The slice is not verified.",
            "ranking": ranked,
        }
    return {"requested": True, "ok": True, "report": report, "entry": entry}


def _promote_slice_or_restore(project: Path, publication: dict[str, Any], prepared: dict[str, Any], previous_revision: str | None) -> dict[str, Any]:
    if not prepared.get("requested"):
        return {"published": True, "publication": publication}
    entry = prepared.get("entry") or {}
    report = prepared.get("report") or {}
    from studio.slicer import _publish_slice_result

    try:
        _publish_slice_result(
            project,
            Path(report["sliced_3mf"]),
            report,
            artifact_sha=str(publication.get("manufacturing_checksum") or ""),
            settings_fp=str(report.get("settings_fingerprint") or ""),
            check_published_sha=True,
        )
    except Exception as exc:
        restored = _restore_accepted(project, previous_revision)
        return {
            "published": False,
            "status": "manufacturing_failed",
            "restored_previous": restored,
            "note": f"Manufacturing publication failed and the previous accepted project was preserved. {exc}",
        }
    return {"published": True, "publication": publication, "slice": report}


def _commit_standard_result(project: Path, request: DesignRequest, gen_meta: dict[str, Any], *, ref_images: list[Path], base_url: str, cancel_event: Any, on_stage: Any, on_prompt_id: Any) -> dict[str, Any]:
    """Review staged Standard geometry, then publish the selected result once."""
    from studio.candidates import publish_candidate

    mesh = (gen_meta.get("mesh") or {}) if "mesh" in gen_meta else ((gen_meta.get("generation") or {}).get("mesh") or {})
    if cancel_event is not None and cancel_event.is_set():
        return {"status": "cancelled", "visual_review": None, "generation": gen_meta, "published": False}
    if not mesh.get("staged"):
        return {"status": "failed", "visual_review": None, "generation": gen_meta, "published": False}

    persist_design_brief(project, brief_from_request(request))
    # Enforce independent dimensional acceptance on staged Standard geometry before review/publication
    from studio.specs import assess_dimensional_accuracy, lookup_known_proportions

    staged_stl = Path(str(mesh.get("print_stl") or ""))
    if staged_stl.is_file() and (request.known_dimensions_mm or lookup_known_proportions(request.description)):
        import trimesh

        try:
            sm = trimesh.load(staged_stl, force="mesh", process=False)
            dim_res = assess_dimensional_accuracy(
                [float(v) for v in sm.extents],
                description=request.description,
                known_dimensions_mm=request.known_dimensions_mm,
                dimension_axis=request.dimension_axis,
                requested_size_mm=request.size_mm,
            )
        except Exception:
            dim_res = {"checked": True, "passed": False, "status": "measurement_failed"}
        if dim_res.get("checked") and not dim_res.get("passed"):
            staged_sha = file_sha256(staged_stl)
            reports_dir = project / "reports"
            reports_dir.mkdir(parents=True, exist_ok=True)
            (reports_dir / "dimensional_acceptance.json").write_text(json.dumps(dim_res, indent=2), encoding="utf-8")
            pending_dim = {
                "geometry_sha256": staged_sha,
                "print_stl": str(staged_stl),
                "staging_dir": mesh.get("staging_dir"),
                "manifest_fields": mesh.get("manifest_fields"),
                "dimensional_failure": True,
                "requires_dimension_revision": True,
                "dimensional_accuracy": dim_res,
                "note": (
                    f"Dimensional acceptance failed ({dim_res.get('status')}: max error {dim_res.get('max_error_pct')}%). "
                    "Candidate preserved for inspection; approve an explicit dimension revision to publish."
                ),
            }
            (reports_dir / "manual_review_pending.json").write_text(json.dumps(pending_dim, indent=2), encoding="utf-8")
            return {
                "status": "dimensional_validation_failed",
                "visual_review": None,
                "generation": gen_meta,
                "published": False,
                "dimensional_accuracy": dim_res,
                "note": pending_dim["note"],
            }
    decision = _run_standard_visual_review_and_correction(
        project,
        request,
        ref_images=ref_images,
        base_url=base_url,
        cancel_event=cancel_event,
        on_stage=on_stage,
        on_prompt_id=on_prompt_id,
        staged_stl=Path(mesh["print_stl"]),
    )
    if cancel_event is not None and cancel_event.is_set():
        return {"status": "cancelled", "visual_review": decision.get("visual_review"), "generation": gen_meta, "published": False}
    state = decision.get("requirements_state")
    if not decision.get("publish_candidate_id") and not decision.get("accept_staged"):
        if state in {"unverified", "not_observable", "advisory_unqualified"}:
            vr = decision.get("visual_review") or {}
            pending = {
                "geometry_sha256": decision.get("geometry_sha256"),
                "requirements_sha256": vr.get("requirements_sha256"),
                "print_stl": mesh.get("print_stl"),
                "staging_dir": mesh.get("staging_dir"),
                "manifest_fields": mesh.get("manifest_fields"),
                "requirements_state": state,
                "advisory_only": state == "advisory_unqualified",
                "advisory_findings": list(vr.get("confirmed_findings") or []) + list(vr.get("suspected_findings") or []),
                "note": (
                    "Visual critic is unqualified (findings are advisory only). Approve this checksum and requirements to publish."
                    if state == "advisory_unqualified"
                    else "Visual inference did not verify this geometry. Approve this checksum to publish it."
                ),
            }
            (project / "reports").mkdir(parents=True, exist_ok=True)
            from studio.candidates import write_candidate_record
            if staged_stl.is_file() and mesh.get("staging_dir"):
                sha = file_sha256(staged_stl)
                if sha != pending["geometry_sha256"]:
                    raise RuntimeError("Reviewed geometry changed before manual review.")
                cid = "standard-" + sha[:16]
                cdir = project / "candidates" / cid
                cdir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(staged_stl, cdir / "candidate.stl")
                previews = Path(mesh["staging_dir"]) / "previews"
                if previews.is_dir():
                    shutil.copytree(previews, cdir / "previews", dirs_exist_ok=True)
                write_candidate_record(project, dict(
                    candidate_id=cid, model=request.model, seed=request.seed, quality=request.quality or "balanced",
                    description=request.description, known_dimensions_mm=request.known_dimensions_mm,
                    height_mm=request.size_mm, dimension_axis=request.dimension_axis, eligible=True,
                    design_fidelity_status=mesh.get("design_fidelity_status", "FIDELITY_NOT_ASSESSED"),
                    readiness=mesh.get("assessment", {}).get("readiness", "UNVERIFIED"),
                    stl=str(cdir/"candidate.stl"), stl_sha256=sha, visual_review=vr,
                    requirements_sha256=pending["requirements_sha256"], slice_after=request.slice_after))
                pending["candidate_id"] = cid
            (project / "reports" / "manual_review_pending.json").write_text(json.dumps(pending, indent=2), encoding="utf-8")
            return {
                "status": "manual_review_required",
                "visual_review": decision.get("visual_review"),
                "generation": gen_meta,
                "published": False,
                "requirements_state": state,
                "manual_review": pending,
            }
        return {
            "status": "visual_review_incomplete",
            "visual_review": decision.get("visual_review"),
            "generation": gen_meta,
            "published": False,
            "requirements_state": state,
        }
    geometry_stl = Path(decision.get("geometry_path") or mesh.get("print_stl") or "")
    if (request.slice_after or (request.manufacturing_objectives or "").strip()) and not geometry_stl.is_file():
        return {
            "status": "manufacturing_failed",
            "visual_review": decision.get("visual_review"),
            "generation": gen_meta,
            "published": False,
            "note": "Slicing was requested, but the selected geometry file is missing. Nothing was published.",
        }
    prepared = _prepare_manufacturing_slice(project, request, geometry_stl) if geometry_stl.is_file() else {"requested": False, "ok": True}
    if prepared.get("requested") and not prepared.get("ok"):
        return {
            "status": prepared.get("status") or "manufacturing_failed",
            "visual_review": decision.get("visual_review"),
            "generation": gen_meta,
            "published": False,
            "note": prepared.get("note"),
        }
    previous_revision = _snapshot_accepted(project) if prepared.get("requested") else None
    if decision.get("publish_candidate_id"):
        pub = publish_candidate(project, str(decision["publish_candidate_id"]), cancel_event=cancel_event)
    else:
        pub = _publish_staged_mesh(project, mesh, cancel_event)
    promoted = _promote_slice_or_restore(project, pub, prepared, previous_revision)
    if not promoted.get("published"):
        return {
            "status": promoted.get("status") or "manufacturing_failed",
            "visual_review": decision.get("visual_review"),
            "generation": gen_meta,
            "published": False,
            "restored_previous": promoted.get("restored_previous"),
            "note": promoted.get("note"),
        }
    pub = promoted.get("publication") or pub
    _bind_published_reports(project, decision.get("visual_review"), pub.get("revision"), pub.get("manufacturing_checksum"))
    gen_meta = dict(gen_meta)
    gen_meta["mesh"] = {**mesh, "published": True, **pub}
    return {"status": "completed", "visual_review": decision.get("visual_review"), "generation": gen_meta, "published": True}


def _run_standard_visual_review_and_correction(
    project: Path,
    request: DesignRequest,
    *,
    ref_images: list[Path],
    base_url: str,
    cancel_event: Any = None,
    on_stage: Any = None,
    on_prompt_id: Any = None,
    staged_stl: Path | None = None,
) -> dict[str, Any]:
    """Run visual review and up to 1 bounded correction pass for Standard mode (Item 10)."""
    from studio.candidates import generate_candidates
    from studio.corrector import derive_candidate_seeds, run_bounded_correction_loop
    from studio.critic import build_acceptance_criteria, evaluate_candidate_visually, is_critic_qualified
    from studio.manifest import read_manifest
    from studio.vision import prepare_gpu_for_comfy

    man = read_manifest(project)
    stl_path = staged_stl.resolve() if staged_stl is not None else (project / (man.get("manufacturing_artifact") or "exports/stl/mesh.stl")).resolve()
    if not stl_path.is_file():
        return {"available": False, "review_status": "unavailable", "supporting_evidence": "Published STL not found."}

    if on_stage is not None:
        on_stage("Inspecting actual design", "Running Standard-mode visual review...")
    criteria = build_acceptance_criteria(
        request.description,
        routing_method="generative_image_to_3d" if ref_images else "generative_text_to_3d",
        references=[str(p) for p in ref_images],
        required_dimensions_mm={request.dimension_axis: request.size_mm},
    )
    (project / "reports").mkdir(parents=True, exist_ok=True)
    (project / "reports" / "acceptance_criteria.json").write_text(json.dumps(criteria, indent=2), encoding="utf-8")

    pub_rev = man.get("published_revision")
    initial_cand = {
        "candidate_id": f"std_{pub_rev or 'current'}",
        "model": request.model,
        "seed": request.seed,
        "quality": request.quality or "balanced",
        "stl": str(stl_path),
        "stl_sha256": file_sha256(stl_path),
        "eligible": True,
        "readiness": man.get("published_readiness") or "GEOMETRY_VALIDATED",
        "design_fidelity_status": man.get("design_fidelity_status") or "MINOR_ACCEPTABLE_CHANGES",
    }
    ev = evaluate_candidate_visually(
        stl_path,
        candidate_id=initial_cand["candidate_id"],
        criteria=criteria,
        eval_dir=project / ".cache" / "standard_eval",
        reference_images=ref_images,
        cache_dir=project / ".cache" / "vision",
        revision_id=str(pub_rev) if pub_rev else None,
        cancel_event=cancel_event,
    )
    final_ev = ev
    needs_correction = is_critic_qualified(ev) and ev.get("available") and (
        bool(ev.get("mandatory_requirements_failed"))
        or (
            str(ev.get("severity") or "none").lower() in {"major", "critical"}
            and bool(ev.get("confirmed_findings"))
        )
    )
    if needs_correction:
        ref_primary = ref_images[0] if ref_images else None
        if ref_primary is not None and ref_primary.is_file():
            def _apply_std_corr(action: str, cand: dict[str, Any], it: int) -> dict[str, Any] | None:
                prepare_gpu_for_comfy()
                m = str(cand.get("model") or request.model)
                s = int(cand.get("seed") or request.seed)
                q = str(cand.get("quality") or "balanced")
                if action == "try_alternate_backend":
                    m = "pixal3d" if m == "trellis2" else "trellis2"
                elif action == "try_alternate_seed":
                    s = derive_candidate_seeds(s + it * 17, 2, salt="std_corr")[1]
                elif action == "run_max_resolution":
                    q = "final"
                else:
                    return {"unsupported_action": True, "reason": f"Action '{action}' unsupported in Standard mode."}
                res_c = generate_candidates(
                    request.project_name,
                    ref_primary,
                    specs=[(m, s)],
                    quality=q,
                    height_mm=request.size_mm,
                    dimension_axis=request.dimension_axis,
                    base_url=base_url,
                    cancel_event=cancel_event,
                    on_stage=on_stage,
                    on_prompt_id=on_prompt_id,
                )
                cands = res_c.get("candidates") or []
                return cands[0] if cands else None

            def _eval_std(cand: dict[str, Any]) -> dict[str, Any]:
                return evaluate_candidate_visually(
                    Path(cand["stl"]),
                    candidate_id=str(cand["candidate_id"]),
                    criteria=criteria,
                    eval_dir=project / "candidates" / str(cand["candidate_id"]) / "eval_views",
                    reference_images=ref_images,
                    cache_dir=project / ".cache" / "vision",
                    cancel_event=cancel_event,
                )

            corr_res = run_bounded_correction_loop(
                project,
                initial_cand,
                ev,
                quality_mode="standard",
                apply_action_fn=_apply_std_corr,
                evaluate_fn=_eval_std,
                cancel_event=cancel_event,
            )
            final_ev = corr_res.get("best_eval") or ev
            if corr_res.get("correction_summary", {}).get("improved"):
                best_c = corr_res.get("best_candidate") or {}
                if best_c.get("candidate_id"):
                    return {
                        "visual_review": final_ev,
                        "geometry_sha256": best_c.get("stl_sha256"),
                        "geometry_path": best_c.get("stl"),
                        "publish_candidate_id": str(best_c["candidate_id"]),
                        "accept_staged": False,
                        "requirements_state": "satisfied" if final_ev.get("available") and not final_ev.get("mandatory_requirements_failed") else "unverified",
                    }

    state = "unverified"
    if final_ev.get("available") and final_ev.get("review_status") not in {"unavailable", "incomplete"}:
        if not is_critic_qualified(final_ev):
            state = "advisory_unqualified"
        elif final_ev.get("mandatory_requirements_failed"):
            state = "failed"
        elif final_ev.get("unobservable_requirements"):
            state = "not_observable"
        else:
            state = "satisfied"
    return {
        "visual_review": final_ev,
        "geometry_sha256": file_sha256(stl_path),
        "geometry_path": str(stl_path),
        "publish_candidate_id": None,
        "accept_staged": state == "satisfied",
        "requirements_state": state,
    }


def execute_design_request(
    request: DesignRequest,
    *,
    base_url: str = "http://127.0.0.1:8188",
    cancel_event: Any = None,
    on_stage: Any = None,
    on_prompt_id: Any = None,
) -> dict[str, Any]:
    """Unified orchestration entrypoint across WebUI, CLI, and conversational agent."""
    cfg = quality_mode_config(request.quality_mode)
    from studio.manufacturing import prepare_project
    brief = brief_from_request(request)
    proj_dir = resolve_project(request.project_name) if _exists(request.project_name) else None
    previous_brief = load_persisted_brief(proj_dir) if proj_dir is not None else None
    if proj_dir is not None:
        persist_design_brief(proj_dir, brief)
    routing = route_design(brief, project_dir=proj_dir)
    from studio.manufacturing import geometry_change_required

    from studio.manifest import open_decision
    if (proj_dir is not None and previous_brief is not None and not geometry_change_required(brief, previous_brief)
            and open_decision(proj_dir, mode="geometry")["allowed"]):
        from studio.manufacturing import prepare_design_manufacturing

        prepared = prepare_project(proj_dir, brief, on_stage=on_stage) if request.slice_after else None
        plan = (json.loads((proj_dir / "reports" / "manufacturing_plan.json").read_text(encoding="utf8"))
                if prepared else prepare_design_manufacturing(brief, proj_dir))
        return {
            "slice": prepared,
            "status": "manufacturing_updated",
            "project": str(proj_dir),
            "routing": routing,
            "geometry_regenerated": False,
            "manufacturing_plan": plan,
            "message": "Manufacturing settings were updated from the new objective. The existing geometry was kept.",
        }

    if routing["method"] == "parametric_cad":
        if proj_dir is not None and (proj_dir / "src" / "design.py").is_file():
            from studio.pipeline import build_project

            # If the request looks like a revision to an existing CAD project, apply & verify parameter change
            # rather than silently rebuilding unchanged source.
            parsed = parse_revision_instruction(request.description, project_type="cad")
            if parsed.get("mode") not in {"unparsed"} and parsed.get("is_whole_object_scale"):
                if on_stage is not None:
                    on_stage("Updating CAD parameters", f"Applying revision and rebuilding ({cfg['cad_quality']})...")
                rev_res = apply_cad_parameter_revision(
                    proj_dir,
                    request.description,
                    quality=cfg["cad_quality"],
                    cancel_event=cancel_event,
                )
                if request.slice_after and rev_res.get("published"):
                    rev_res["slice"] = prepare_project(proj_dir, brief)
                rev_res["routing"] = routing
                return rev_res
            from studio.manufacturing import enforce_planned_cad

            enforced = enforce_planned_cad(proj_dir, brief, quality=cfg["cad_quality"], cancel_event=cancel_event)
            if enforced is not None:
                if request.slice_after and enforced.get("status") == "completed":
                    enforced["slice"] = prepare_project(proj_dir, brief)
                enforced["routing"] = routing
                return enforced
            if on_stage is not None:
                on_stage("Building CAD model", f"Running build123d ({cfg['cad_quality']})...")
            started = time.perf_counter()
            build_res = build_project(proj_dir, quality=cfg["cad_quality"], force=True, cancel_event=cancel_event)
            build_seconds = time.perf_counter() - started
            if request.slice_after and build_res.get("result") == "fail":
                from studio.manufacturing import review_failed_build
                build_res = review_failed_build(build_res, brief, cancel_event=cancel_event)
            return {
                "cad_build_seconds": build_seconds,
                "correction": build_res.get("correction"),
                "handoff": build_res.get("handoff"),
                "slice": prepare_project(proj_dir, brief, on_stage=on_stage) if request.slice_after and build_res.get("result") == "pass" else None,
                "status": "completed" if build_res.get("result") == "pass" else "failed",
                "project": str(proj_dir),
                "routing": routing,
                "generation": {
                    "readiness": build_res.get("readiness"),
                    "mesh": {"published": build_res.get("result") == "pass"},
                    "prompt_id": None,
                },
            }
        from studio.manufacturing import cad_agent_handoff, prepare_design_manufacturing

        plan = prepare_design_manufacturing(brief, proj_dir)
        return {
            "status": "needs_cad_agent",
            "routing": routing,
            "brief": brief.as_dict(),
            "manufacturing_plan": plan,
            "handoff": cad_agent_handoff(brief, routing, plan),
            "message": (
                f"'{request.project_name}' is a functional CAD design ({routing['reason']}). "
                "The standalone WebUI does not invent free-form parametric CAD code; "
                "ask the Cursor agent to build this CAD design cleanly."
            ),
        }

    if routing["method"] == "hybrid":
        if proj_dir is not None and (proj_dir / "src" / "design.py").is_file():
            from studio.pipeline import build_project

            if on_stage is not None:
                on_stage("Building hybrid CAD model", f"Running build123d ({cfg['cad_quality']})...")
            started = time.perf_counter()
            build_res = build_project(proj_dir, quality=cfg["cad_quality"], force=True, cancel_event=cancel_event)
            build_seconds = time.perf_counter() - started
            if request.slice_after and build_res.get("result") == "fail":
                from studio.manufacturing import review_failed_build
                build_res = review_failed_build(build_res, brief, cancel_event=cancel_event)
            return {
                "cad_build_seconds": build_seconds,
                "correction": build_res.get("correction"),
                "handoff": build_res.get("handoff"),
                "slice": prepare_project(proj_dir, brief, on_stage=on_stage) if request.slice_after and build_res.get("result") == "pass" else None,
                "status": "completed" if build_res.get("result") == "pass" else "failed",
                "project": str(proj_dir),
                "routing": routing,
                "generation": {
                    "readiness": build_res.get("readiness"),
                    "mesh": {"published": build_res.get("result") == "pass"},
                    "prompt_id": None,
                },
            }
        return {
            "status": "needs_cad_agent",
            "routing": routing,
            "brief": brief.as_dict(),
            "message": (
                f"'{request.project_name}' is a hybrid artistic+CAD design ({routing['reason']}). "
                "Ask the Cursor agent to coordinate the precision CAD interface with the artistic mesh."
            ),
        }

    if routing["method"] == "mesh_modification":
        if proj_dir is not None:
            from studio.manifest import read_manifest
            from studio.meshops import import_and_prepare

            man = read_manifest(proj_dir)
            src_rel = man.get("published_input") or man.get("manufacturing_artifact")
            if src_rel and (proj_dir / src_rel).is_file():
                if on_stage is not None:
                    on_stage("Modifying mesh", f"Scaling existing mesh to {request.size_mm:.1f} mm ({request.dimension_axis})...")
                prep = import_and_prepare(
                    (proj_dir / src_rel).resolve(),
                    proj_dir,
                    height_mm=request.size_mm,
                    dimension_axis=request.dimension_axis,
                    cancel_event=cancel_event,
                )
                return {
                    "slice": prepare_project(proj_dir, brief) if request.slice_after and prep.get("published") else None,
                    "status": "completed" if prep.get("published") else "failed",
                    "project": str(proj_dir),
                    "routing": routing,
                    "generation": {"readiness": (prep.get("assessment") or {}).get("readiness"), "mesh": prep, "prompt_id": None},
                }
        return {
            "status": "unsupported",
            "routing": routing,
            "brief": brief.as_dict(),
            "message": (
                f"Mesh modification requested for '{request.project_name}', but no published mesh artifact exists to modify. "
                "Generate or import a mesh first rather than falling back to text-to-3D."
            ),
        }

    if request.quality_mode == "exceptional":
        from studio.candidates import generate_candidates, publish_candidate, select_best_candidate
        from studio.corrector import derive_candidate_seeds, run_bounded_correction_loop
        from studio.critic import build_acceptance_criteria, compare_candidates_visually, evaluate_candidate_visually, is_critic_qualified
        from studio.vision import unload_vision_model

        from studio.multiview import (
            CARDINAL_VIEWS,
            assess_multiview_capability,
            canonical_view,
            generate_multiview_mesh,
            generate_multiview_references,
            select_reconstruction_workflow,
        )
        from studio.comfy_client import ComfyClient

        project = resolve_project(request.project_name) if _exists(request.project_name) else _create_generative_project(request.project_name)
        ensure_project_dirs(project)
        persist_design_brief(project, brief)
        if on_stage is not None:
            on_stage("Understanding design requirements", "Defining mandatory features and acceptance criteria...")
        criteria = build_acceptance_criteria(
            request.description,
            routing_method=routing["method"],
            references=list(request.references),
            required_dimensions_mm={request.dimension_axis: request.size_mm},
        )
        (project / "reports").mkdir(parents=True, exist_ok=True)
        (project / "reports" / "acceptance_criteria.json").write_text(json.dumps(criteria, indent=2), encoding="utf-8")

        mv_view_paths: dict[str, Path] = {}
        try:
            client_mv = ComfyClient(base_url)
            oi = client_mv.object_info()
            unets = (
                oi.get("UNETLoader", {}).get("input", {}).get("required", {}).get("unet_name", [[]])[0]
                if isinstance(oi, dict)
                else []
            )
            mv_cap = assess_multiview_capability(oi, unets if isinstance(unets, list) else [])
        except Exception:
            mv_cap = assess_multiview_capability(None, None)

        if request.references:
            from studio.multiview import classify_subject, register_reference_set, validate_reference_consistency

            ref_meta = _stage_supplied_references(project, list(request.references))
            supplied_records = []
            supplied_labels = []
            three_q_path: Path | None = None
            from studio.multiview import infer_view_from_name
            for idx, p_str in enumerate(request.references):
                p_obj = Path(p_str)
                details = request.reference_views[idx] if idx < len(request.reference_views) else {}
                lbl = canonical_view(details.get("view_label")) or infer_view_from_name(p_obj)
                supplied_labels.append(lbl or "unlabeled")
                supplied_records.append({"path": str(p_obj), "view_label": lbl, "origin": details.get("origin") or "supplied_unknown"})
                if lbl in CARDINAL_VIEWS:
                    mv_view_paths[lbl] = p_obj
                elif lbl == "three_quarter" and three_q_path is None:
                    three_q_path = p_obj
            wf_choice = select_reconstruction_workflow(request.quality_mode, request.description, supplied_labels, mv_cap)
            if len(supplied_records) >= 2:
                reg = register_reference_set(project, supplied_records)
                cons = validate_reference_consistency(reg["images"], category=classify_subject(request.description))
                ref_meta["consistency"] = cons
                if not cons.get("consistent", True):
                    wf_choice["multiview_reconstruction"] = False
                    wf_choice["reference_limitation"] = (
                        "Uploaded multi-view consistency gate failed ("
                        + "; ".join(cons.get("deterministic_issues") or [])
                        + ")."
                    )
                    ref_meta["limitation"] = wf_choice["reference_limitation"]
            if three_q_path is not None:
                ref_meta["image"] = str(three_q_path)
        else:
            wf_choice = select_reconstruction_workflow(
                request.quality_mode, request.description, list(CARDINAL_VIEWS), mv_cap
            )
            if wf_choice.get("multiview_reconstruction"):
                import psutil

                avail_gb = psutil.virtual_memory().available / 1e9
                target_views = ("front", "left") if avail_gb < 12.0 else CARDINAL_VIEWS
                if on_stage is not None:
                    on_stage(
                        "Preparing multi-angle references",
                        f"Generating {len(target_views)}-view FLUX reference set...",
                    )
                mv_refs = generate_multiview_references(
                    project,
                    request.description,
                    style=request.style,
                    views=target_views,
                    quality=request.quality or cfg["gen_quality"],
                    seed=request.seed,
                    base_url=base_url,
                    cancel_event=cancel_event,
                    on_submitted=on_prompt_id,
                )
                mv_view_paths = {k: Path(v) for k, v in mv_refs["views"].items()}
                mv_consistent = bool((mv_refs.get("consistency") or {}).get("consistent", True))
                if not mv_consistent:
                    wf_choice["multiview_reconstruction"] = False
                    wf_choice["reference_limitation"] = mv_refs.get("limitation") or "Multi-view reference consistency check failed; using single informative reference."
                    # Generate an informative 3/4 reference and verify suitability + single-panel check.
                    from studio.multiview import _foreground_mask, _has_multipanel_split

                    info_ref = generate_reference_image(
                        project,
                        request.description,
                        style=request.style,
                        seed=request.seed,
                        quality=request.quality or cfg["gen_quality"],
                        base_url=base_url,
                        on_submitted=on_prompt_id,
                    )
                    if not info_ref.get("assessment", {}).get("suitable", True) or _has_multipanel_split(_foreground_mask(Path(info_ref["image"]))):
                        info_ref = generate_reference_image(
                            project,
                            request.description,
                            style=request.style,
                            seed=request.seed + 11,
                            quality=request.quality or cfg["gen_quality"],
                            base_url=base_url,
                            on_submitted=on_prompt_id,
                        )
                    ref_meta = {
                        "image": info_ref["image"],
                        "images": [info_ref["image"]],
                        "multiview": mv_refs,
                        "limitation": wf_choice["reference_limitation"],
                    }
                else:
                    # Prefer informative 3/4 view for single-view competitors rather than treating a side profile as 3/4.
                    preferred_sv = mv_view_paths.get("three_quarter") or next(iter(mv_view_paths.values()))
                    if "three_quarter" not in mv_view_paths:
                        info_3q = generate_reference_image(
                            project,
                            request.description,
                            style=request.style,
                            seed=request.seed,
                            quality=request.quality or cfg["gen_quality"],
                            base_url=base_url,
                            on_submitted=on_prompt_id,
                        )
                        preferred_sv = Path(info_3q["image"])
                    ref_meta = {
                        "image": str(preferred_sv),
                        "images": [str(p) for p in mv_view_paths.values()],
                        "multiview": mv_refs,
                    }
            else:
                if on_stage is not None:
                    on_stage("Preparing reference images", "Running FLUX.2 Klein 4B locally for Exceptional Quality...")
                ref_meta = generate_reference_image(
                    project,
                    request.description,
                    style=request.style,
                    seed=request.seed,
                    quality=request.quality or cfg["gen_quality"],
                    base_url=base_url,
                    on_submitted=on_prompt_id,
                )
                if not ref_meta.get("assessment", {}).get("suitable", True):
                    raise RuntimeError("Generated reference failed suitability checks; refine the prompt or supply a reference image.")

        ref_images_list = [Path(p) for p in (ref_meta.get("images") or [ref_meta["image"]])]
        seeds = derive_candidate_seeds(request.seed, 2)
        cand_res = generate_candidates(
            request.project_name,
            Path(ref_meta["image"]),
            specs=[("trellis2", seeds[0]), ("pixal3d", seeds[1])],
            quality="balanced",
            height_mm=request.size_mm,
            dimension_axis=request.dimension_axis,
            base_url=base_url,
            cancel_event=cancel_event,
            on_stage=on_stage,
            on_prompt_id=on_prompt_id,
            description=request.description,
            known_dimensions_mm=request.known_dimensions_mm,
        )
        all_records = list(cand_res.get("candidates") or [])
        if wf_choice.get("multiview_reconstruction") and len(mv_view_paths) >= 2 and not (cancel_event is not None and cancel_event.is_set()):
            try:
                if on_stage is not None:
                    on_stage("Creating multi-view 3D geometry", f"Running native Pixal3D Multi-View ({len(mv_view_paths)} views)...")
                mv_res = generate_multiview_mesh(
                    request.project_name,
                    mv_view_paths,
                    quality="balanced",
                    height_mm=request.size_mm,
                    dimension_axis=request.dimension_axis,
                    seed=seeds[0],
                    base_url=base_url,
                    cancel_event=cancel_event,
                    on_submitted=on_prompt_id,
                    publish=False,
                )
                from studio.candidates import store_candidate_from_mesh

                mv_cand = store_candidate_from_mesh(
                    project,
                    Path(mv_res["glb"]),
                    model="pixal3d_multiview",
                    seed=seeds[0],
                    quality="balanced",
                    height_mm=request.size_mm,
                    dimension_axis=request.dimension_axis,
                    ref_image=Path(ref_meta["image"]),
                    y_up_to_z_up=True,
                    resources=mv_res.get("resources"),
                    server_ms=mv_res.get("server_execution_ms"),
                    description=request.description,
                    known_dimensions_mm=request.known_dimensions_mm,
                )
                all_records.append(mv_cand)
            except Exception as exc:
                all_records.append(
                    {
                        "candidate_id": f"failed-mv-{seeds[0]}",
                        "model": "pixal3d_multiview",
                        "seed": seeds[0],
                        "eligible": False,
                        "readiness": "GENERATION_FAILED",
                        "error": str(exc),
                    }
                )
        initial_selection = select_best_candidate(all_records)
        initial_winner_id = initial_selection.get("selected")

        # Adaptive exploration fallback if initial candidates all failed.
        if not initial_winner_id and not (cancel_event is not None and cancel_event.is_set()):
            alt_seeds = derive_candidate_seeds(request.seed + 100, 2, salt="adaptive")
            retry_res = generate_candidates(
                request.project_name,
                Path(ref_meta["image"]),
                specs=[("trellis2", alt_seeds[0]), ("pixal3d", alt_seeds[1])],
                quality="balanced",
                height_mm=request.size_mm,
                dimension_axis=request.dimension_axis,
                base_url=base_url,
                cancel_event=cancel_event,
                on_stage=on_stage,
                on_prompt_id=on_prompt_id,
                description=request.description, known_dimensions_mm=request.known_dimensions_mm,
            )
            all_records.extend(retry_res.get("candidates") or [])
            initial_selection = select_best_candidate(all_records)
            initial_winner_id = initial_selection.get("selected")

        def _eval_cand(rec: dict[str, Any]) -> dict[str, Any]:
            cid = str(rec["candidate_id"])
            ev = evaluate_candidate_visually(
                Path(rec["stl"]),
                candidate_id=cid,
                criteria=criteria,
                eval_dir=project / "candidates" / cid / "eval_views",
                reference_images=ref_images_list,
                cache_dir=project / ".cache" / "vision",
                cancel_event=cancel_event,
            )
            rec["visual_review"] = ev
            from studio.candidates import write_candidate_record

            try:
                write_candidate_record(project, rec)
            except ValueError:
                pass
            return ev

        if on_stage is not None:
            on_stage("Inspecting actual design", "Running visual review on eligible candidates...")
        for rec in all_records:
            if rec.get("eligible") and rec.get("stl"):
                _eval_cand(rec)

        initial_selection = select_best_candidate(all_records, purpose="exploration")
        initial_winner_id = initial_selection.get("selected")

        if initial_winner_id and not (cancel_event is not None and cancel_event.is_set()):
            winner_rec = next((c for c in all_records if c.get("candidate_id") == initial_winner_id), None)
            if winner_rec:
                unload_vision_model()
                if on_stage is not None:
                    on_stage("Refining important details", f"Running maximum-resolution refinement on {winner_rec['model'].upper()}...")
                if winner_rec["model"] == "pixal3d_multiview" and len(mv_view_paths) >= 2:
                    from studio.candidates import store_candidate_from_mesh

                    ComfyClient(base_url).free_memory()
                    mv_fin = generate_multiview_mesh(
                        request.project_name,
                        mv_view_paths,
                        quality="final",
                        height_mm=request.size_mm,
                        dimension_axis=request.dimension_axis,
                        seed=int(winner_rec["seed"]),
                        base_url=base_url,
                        cancel_event=cancel_event,
                        on_submitted=on_prompt_id,
                        publish=False,
                    )
                    fin_cand = store_candidate_from_mesh(
                        project,
                        Path(mv_fin["glb"]),
                        model="pixal3d_multiview",
                        seed=int(winner_rec["seed"]),
                        quality="final",
                        height_mm=request.size_mm,
                        dimension_axis=request.dimension_axis,
                        ref_image=Path(ref_meta["image"]),
                        y_up_to_z_up=True,
                        resources=mv_fin.get("resources"),
                        server_ms=mv_fin.get("server_execution_ms"),
                        description=request.description, known_dimensions_mm=request.known_dimensions_mm,
                    )
                    refined = {"candidates": [fin_cand]}
                else:
                    refined = generate_candidates(
                        request.project_name,
                        Path(ref_meta["image"]),
                        specs=[(winner_rec["model"], int(winner_rec["seed"]))],
                        quality="final",
                        height_mm=request.size_mm,
                        dimension_axis=request.dimension_axis,
                        base_url=base_url,
                        cancel_event=cancel_event,
                        on_stage=on_stage,
                        on_prompt_id=on_prompt_id,
                        description=request.description, known_dimensions_mm=request.known_dimensions_mm,
                    )
                ref_cands = list(refined.get("candidates") or [])
                for rc in ref_cands:
                    if rc.get("eligible") and rc.get("stl"):
                        _eval_cand(rc)
                all_records.extend(ref_cands)

                # Blinded A/B comparison between balanced winner and final refined candidate.
                refined_ok = next((rc for rc in ref_cands if rc.get("eligible")), None)
                if refined_ok is not None:
                    cmp_res = compare_candidates_visually(
                        winner_rec,
                        refined_ok,
                        criteria=criteria,
                        eval_root=project / ".cache" / "eval_compare",
                        reference_images=ref_images_list,
                    )
                    if cmp_res.get("available") and cmp_res.get("winner_candidate_id") and is_critic_qualified(cmp_res):
                        preferred_id = cmp_res["winner_candidate_id"]
                        # Boost preferred candidate slightly in selection record if consistent.
                        for rec in all_records:
                            if rec.get("candidate_id") == preferred_id:
                                rec["blinded_comparison_winner"] = True

                # Bounded corrective iteration if confirmed defects remain from a qualified critic.
                best_now_id = select_best_candidate(all_records, purpose="exploration").get("selected")
                best_now = next((c for c in all_records if c.get("candidate_id") == best_now_id), None)
                if best_now and (best_now.get("visual_review") or {}).get("available") and is_critic_qualified(best_now.get("visual_review")):
                    def _apply_corr(action: str, cand: dict[str, Any], it: int) -> dict[str, Any] | None:
                        from studio.vision import prepare_gpu_for_comfy

                        prepare_gpu_for_comfy()
                        m = str(cand.get("model") or "trellis2")
                        s = int(cand.get("seed") or 1)
                        q = str(cand.get("quality") or "balanced")
                        if action == "try_alternate_backend":
                            m = "pixal3d" if m == "trellis2" else "trellis2"
                        elif action == "try_alternate_seed":
                            s = derive_candidate_seeds(s + it * 17, 2, salt="corr")[1]
                        elif action == "run_max_resolution":
                            q = "final"
                        elif action == "less_destructive_repair":
                            raw_src = Path(str(cand.get("raw_mesh") or cand.get("stl") or ""))
                            if not raw_src.is_file():
                                return {"unsupported_action": True, "reason": "No raw mesh available for less-destructive repair."}
                            from studio.meshops import assess_print_mesh

                            new_cid = f"{cand.get('candidate_id')}_ldr{it}"
                            cdir = project / "candidates" / new_cid
                            cdir.mkdir(parents=True, exist_ok=True)
                            out_stl = cdir / "candidate.stl"
                            shutil.copy2(raw_src, out_stl)
                            ass = assess_print_mesh(
                                out_stl,
                                requested_height_mm=request.size_mm,
                                dimension_axis=request.dimension_axis,
                            )
                            new_rec = {
                                **cand,
                                "candidate_id": new_cid,
                                "stl": str(out_stl),
                                "stl_sha256": file_sha256(out_stl),
                                "readiness": ass["readiness"],
                                "eligible": ass["readiness"] in {"GEOMETRY_VALIDATED", "VALIDATED_WITH_WARNINGS"},
                                "checks": ass["checks"],
                                "stats": ass["stats"],
                            }
                            (cdir / "candidate.json").write_text(json.dumps(new_rec, indent=2), encoding="utf-8")
                            all_records.append(new_rec)
                            return new_rec
                        else:
                            return {"unsupported_action": True, "reason": f"Correction action '{action}' is not implemented for this pipeline."}
                        if m not in {"trellis2", "pixal3d"}:
                            m = "pixal3d"
                        res_c = generate_candidates(
                            request.project_name,
                            Path(ref_meta["image"]),
                            specs=[(m, s)],
                            quality=q,
                            height_mm=request.size_mm,
                            dimension_axis=request.dimension_axis,
                            base_url=base_url,
                            cancel_event=cancel_event,
                            on_stage=on_stage,
                            on_prompt_id=on_prompt_id,
                            description=request.description,
                            known_dimensions_mm=request.known_dimensions_mm,
                        )
                        new_cands = res_c.get("candidates") or []
                        if new_cands:
                            all_records.extend(new_cands)
                            return new_cands[0]
                        return None

                    corr_res = run_bounded_correction_loop(
                        project,
                        best_now,
                        best_now.get("visual_review") or {},
                        quality_mode=request.quality_mode,
                        apply_action_fn=_apply_corr,
                        evaluate_fn=_eval_cand,
                        cancel_event=cancel_event,
                    )
                    if corr_res.get("correction_summary", {}).get("improved"):
                        best_corr = corr_res.get("best_candidate") or {}
                        if best_corr.get("candidate_id"):
                            best_corr["correction_loop_winner"] = True

        final_selection = select_best_candidate(all_records, purpose="publication")
        winner_id = final_selection.get("selected")
        if not winner_id:
            approvable = [
                {
                    "candidate_id": c.get("candidate_id"),
                    "geometry_sha256": c.get("stl_sha256"),
                    "requirements_sha256": c.get("requirements_sha256") or (c.get("visual_review") or {}).get("requirements_sha256"),
                    "visual_requirement_state": c.get("visual_requirement_state"),
                }
                for c in all_records
                if c.get("eligible") and c.get("visual_requirement_state") in {"unverified", "not_observable", "advisory_unqualified"}
            ]
            pending_status = "manual_review_required" if approvable else (
                "visual_review_incomplete" if any((c.get("visual_review") or {}).get("review_status") in {"unavailable", "incomplete"} for c in all_records) else "failed"
            )
            if approvable:
                (project / "reports").mkdir(parents=True, exist_ok=True)
                (project / "reports" / "manual_review_pending.json").write_text(
                    json.dumps({"candidates": approvable}, indent=2),
                    encoding="utf-8",
                )
            return {
                "status": pending_status,
                "project": str(project),
                "routing": routing,
                "reference": ref_meta,
                "manual_review_candidates": approvable,
                "candidates": {"candidates": all_records, "selection": final_selection},
                "generation": {"readiness": "VALIDATION_FAILED", "mesh": {"published": False, "note": final_selection.get("reason", "No candidate passed publication gates.")}},
            }

        slicer_ranking: dict[str, Any] | None = None
        selected_slice: dict[str, Any] | None = None
        if request.slice_after or request.manufacturing_objectives:
            from studio.slicer import normalize_sliced_candidate, parse_manufacturing_objectives, rank_sliced_candidates

            from studio.intent import manufacturing_objective_preferences

            objectives = parse_manufacturing_objectives(request.manufacturing_objectives or "")
            prefs = list(objectives.get("preferences") or [])
            for pref in manufacturing_objective_preferences(request.manufacturing_objective):
                if pref not in prefs:
                    prefs.append(pref)
            objectives["preferences"] = prefs
            shortlisted = [
                c for c in all_records
                if c.get("candidate_id") in (final_selection.get("ranked") or [])[:2] and c.get("stl")
            ]
            sliced_entries: list[dict[str, Any]] = []
            slice_reports = {}
            for sc in shortlisted:
                try:
                    from studio.manufacturing import prepare_project

                    srep = prepare_project(project, brief, artifact_path=Path(sc["stl"]))
                except Exception as exc:
                    srep = {"verified": False, "error": str(exc)}
                slice_reports[sc["candidate_id"]] = srep
                sliced_entries.append(normalize_sliced_candidate(sc, srep))
            slicer_ranking = rank_sliced_candidates(sliced_entries, objectives=objectives)
            (project / "reports").mkdir(parents=True, exist_ok=True)
            (project / "reports" / "slicer_ranking.json").write_text(json.dumps(slicer_ranking, indent=2), encoding="utf-8")
            if not slicer_ranking.get("hard_constraints_satisfied") or not slicer_ranking.get("selected_candidate_id"):
                return {
                    "status": "constraints_unmet",
                    "project": str(project),
                    "routing": routing,
                    "reference": ref_meta,
                    "slicer_ranking": slicer_ranking,
                    "candidates": {"candidates": all_records, "selection": final_selection},
                    "generation": {"readiness": "VALIDATION_FAILED", "mesh": {"published": False, "note": slicer_ranking.get("reason")}},
                }
            winner_id = str(slicer_ranking["selected_candidate_id"])
            selected_slice = slicer_ranking.get("selected") if isinstance(slicer_ranking.get("selected"), dict) else None
            final_selection = dict(final_selection)
            final_selection["selected"] = winner_id
            final_selection["slicer_selected_candidate_id"] = winner_id

        winner_final = next((c for c in all_records if c.get("candidate_id") == winner_id), {})
        if selected_slice is not None and selected_slice.get("geometry_sha256") != winner_final.get("stl_sha256"):
            return {
                "status": "failed",
                "project": str(project),
                "routing": routing,
                "slicer_ranking": slicer_ranking,
                "generation": {"mesh": {"published": False, "note": "Selected slice geometry does not match the selected candidate."}},
            }
        previous_revision = _snapshot_accepted(project) if selected_slice is not None else None
        pub = publish_candidate(project, winner_id, cancel_event=cancel_event)
        pub_rev = pub.get("revision")
        pub_sha = pub.get("manufacturing_checksum")
        if selected_slice is not None:
            disagree = pub_sha != winner_final.get("stl_sha256") or not selected_slice.get("sliced_3mf")
            if not disagree:
                try:
                    from studio.slicer import _publish_slice_result

                    _publish_slice_result(
                        project,
                        Path(selected_slice["sliced_3mf"]),
                        slice_reports[winner_id],
                        artifact_sha=pub_sha,
                        settings_fp=str(selected_slice.get("settings_fingerprint") or ""),
                        check_published_sha=True,
                    )
                except Exception as exc:
                    restored = _restore_accepted(project, previous_revision)
                    return {
                        "status": "manufacturing_failed",
                        "project": str(project),
                        "routing": routing,
                        "slicer_ranking": slicer_ranking,
                        "restored_previous": restored,
                        "generation": {"mesh": {"published": False, "note": f"Slice publication failed. Previous accepted project preserved. {exc}"}},
                    }
            else:
                restored = _restore_accepted(project, previous_revision)
                return {
                    "status": "manufacturing_failed",
                    "project": str(project),
                    "routing": routing,
                    "slicer_ranking": slicer_ranking,
                    "restored_previous": restored,
                    "generation": {"mesh": {"published": False, "note": "Published geometry does not agree with the verified slice. Previous accepted project preserved."}},
                }
        _bind_published_reports(project, winner_final.get("visual_review"), pub_rev, pub_sha)
        return {
            "status": "completed",
            "project": str(project),
            "routing": routing,
            "reference": ref_meta,
            "visual_review": winner_final.get("visual_review"),
            "slicer_ranking": slicer_ranking,
            "candidates": {"candidates": all_records, "selection": final_selection},
            "generation": {"readiness": "GEOMETRY_VALIDATED", "mesh": {"published": True, **pub}, "prompt_id": None},
        }

    # Direct supplied reference in Quick / Standard mode: bypass FLUX completely.
    if request.references:
        from studio.vision import prepare_gpu_for_comfy

        prepare_gpu_for_comfy()
        project = resolve_project(request.project_name) if _exists(request.project_name) else _create_generative_project(request.project_name)
        ensure_project_dirs(project)
        ref_meta = _stage_supplied_references(project, list(request.references))
        ref_path = Path(ref_meta["image"])
        if on_stage is not None:
            on_stage("Creating 3D geometry", f"Reconstructing directly from supplied reference via {request.model.upper()}...")
        gen_meta = generate_from_image(
            request.project_name,
            ref_path,
            model=request.model,
            quality=request.quality or cfg["gen_quality"],
            seed=request.seed,
            height_mm=request.size_mm,
            base_url=base_url,
            dimension_axis=request.dimension_axis,
            on_submitted=on_prompt_id,
            cancel_event=cancel_event,
            defer_publish=request.quality_mode == "standard",
        )
        if request.quality_mode == "standard":
            committed = _commit_standard_result(
                project,
                request,
                gen_meta,
                ref_images=[Path(p) for p in (ref_meta.get("images") or [ref_path])],
                base_url=base_url,
                cancel_event=cancel_event,
                on_stage=on_stage,
                on_prompt_id=on_prompt_id,
            )
            return {
                "status": committed["status"],
                "project": str(project),
                "routing": routing,
                "reference": ref_meta,
                "visual_review": committed.get("visual_review"),
                "published": committed.get("published"),
                "restored_previous": committed.get("restored_previous"),
                "note": committed.get("note"),
                "manual_review": committed.get("manual_review"),
                "generation": committed.get("generation") or gen_meta,
            }
        return {
            "status": "completed",
            "project": str(project),
            "routing": routing,
            "reference": ref_meta,
            "visual_review": None,
            "slice": prepare_project(project, brief) if request.slice_after and gen_meta.get("mesh", {}).get("published") else None,
            "generation": gen_meta,
        }

    from studio.vision import prepare_gpu_for_comfy

    prepare_gpu_for_comfy()
    gen_res = run_text_to_3d(
        request.project_name,
        request.description,
        model=request.model,
        quality=request.quality or cfg["gen_quality"],
        height_mm=request.size_mm,
        seed=request.seed,
        style=request.style,
        max_ref_attempts=cfg["ref_candidates"],
        base_url=base_url,
        slice_after=request.slice_after and request.quality_mode != "standard",
        dimension_axis=request.dimension_axis,
        cancel_event=cancel_event,
        on_stage=on_stage,
        on_prompt_id=on_prompt_id,
        defer_publish=request.quality_mode == "standard",
    )
    if request.quality_mode == "standard":
        proj_std = Path(gen_res["project"])
        ref_img = Path((gen_res.get("reference") or {}).get("image") or "")
        committed = _commit_standard_result(
            proj_std,
            request,
            gen_res.get("generation") or {},
            ref_images=[ref_img] if ref_img.is_file() else [],
            base_url=base_url,
            cancel_event=cancel_event,
            on_stage=on_stage,
            on_prompt_id=on_prompt_id,
        )
        gen_res["status"] = committed["status"]
        gen_res["visual_review"] = committed.get("visual_review")
        gen_res["published"] = committed.get("published")
        gen_res["restored_previous"] = committed.get("restored_previous")
        gen_res["note"] = committed.get("note")
        gen_res["manual_review"] = committed.get("manual_review")
        gen_res["generation"] = committed.get("generation") or gen_res.get("generation")
        return gen_res
    gen_res["status"] = "completed"
    return gen_res
