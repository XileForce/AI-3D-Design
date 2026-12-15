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
from studio.intent import DesignBrief, DesignRequest, quality_mode_config, route_design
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
    slice_after: bool = False,
    dimension_axis: str = "height",
    cancel_event: Any = None,
    on_stage: Any = None,
    on_prompt_id: Any = None,
    allow_unsuitable_reference: bool = False,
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
    )

    slice_report = None
    if slice_after and gen_meta.get("mesh", {}).get("published"):
        from studio.slicer import slice_artifact

        slice_report = slice_artifact(project, supports=True)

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
    brief = DesignBrief(
        description=request.description,
        references=list(request.references),
        material=request.material,
        nozzle_mm=request.nozzle_mm,
        quality_mode=request.quality_mode,
    )
    proj_dir = resolve_project(request.project_name) if _exists(request.project_name) else None
    routing = route_design(brief, project_dir=proj_dir)

    if routing["method"] == "parametric_cad":
        if proj_dir is not None and (proj_dir / "src" / "design.py").is_file():
            from studio.pipeline import build_project

            if on_stage is not None:
                on_stage("Building CAD model", f"Running build123d ({cfg['cad_quality']})...")
            build_res = build_project(proj_dir, quality=cfg["cad_quality"], force=True)
            return {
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
                f"'{request.project_name}' is a functional CAD design ({routing['reason']}). "
                "The standalone WebUI does not invent free-form parametric CAD code; "
                "ask the Cursor agent to build this CAD design cleanly."
            ),
        }

    if routing["method"] == "hybrid" and (proj_dir is None or not (proj_dir / "src" / "design.py").is_file()):
        return {
            "status": "needs_cad_agent",
            "routing": routing,
            "brief": brief.as_dict(),
            "message": (
                f"'{request.project_name}' is a hybrid artistic+CAD design ({routing['reason']}). "
                "Ask the Cursor agent to coordinate the precision CAD interface with the artistic mesh."
            ),
        }

    if routing["method"] == "mesh_modification" and proj_dir is not None:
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
                "status": "completed" if prep.get("published") else "failed",
                "project": str(proj_dir),
                "routing": routing,
                "generation": {"readiness": (prep.get("assessment") or {}).get("readiness"), "mesh": prep, "prompt_id": None},
            }

    if request.quality_mode == "exceptional":
        project = resolve_project(request.project_name) if _exists(request.project_name) else _create_generative_project(request.project_name)
        ensure_project_dirs(project)
        if request.references:
            ref_path = _stage_supplied_reference(project, Path(request.references[0]))
            ref_meta = {"image": str(ref_path), "source": "user_supplied", "sha256": file_sha256(ref_path)}
        else:
            if on_stage is not None:
                on_stage("Generating reference artwork", "Running FLUX.2 Klein 4B locally for Exceptional Quality...")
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

        from studio.candidates import generate_candidates, publish_candidate, select_best_candidate

        cand_res = generate_candidates(
            request.project_name,
            Path(ref_meta["image"]),
            specs=[("trellis2", 1), ("pixal3d", 1)],
            quality="balanced",
            height_mm=request.size_mm,
            dimension_axis=request.dimension_axis,
            base_url=base_url,
            cancel_event=cancel_event,
            on_stage=on_stage,
            on_prompt_id=on_prompt_id,
        )
        all_records = list(cand_res.get("candidates") or [])
        initial_winner_id = (cand_res.get("selection") or {}).get("selected")
        if initial_winner_id and not (cancel_event is not None and cancel_event.is_set()):
            winner_rec = next((c for c in all_records if c.get("candidate_id") == initial_winner_id), None)
            if winner_rec:
                if on_stage is not None:
                    on_stage("Refining geometry", f"Running maximum-resolution refinement on {winner_rec['model'].upper()}...")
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
                )
                all_records.extend(refined.get("candidates") or [])

        final_selection = select_best_candidate(all_records)
        winner_id = final_selection.get("selected")
        if not winner_id:
            return {
                "status": "failed",
                "project": str(project),
                "routing": routing,
                "reference": ref_meta,
                "candidates": {"candidates": all_records, "selection": final_selection},
                "generation": {"readiness": "VALIDATION_FAILED", "mesh": {"published": False, "note": final_selection.get("reason", "No candidate passed eligibility gates.")}},
            }
        pub = publish_candidate(project, winner_id, cancel_event=cancel_event)
        return {
            "status": "completed",
            "project": str(project),
            "routing": routing,
            "reference": ref_meta,
            "candidates": {"candidates": all_records, "selection": final_selection},
            "generation": {"readiness": "GEOMETRY_VALIDATED", "mesh": {"published": True, **pub}, "prompt_id": None},
        }

    # Direct supplied reference in Quick / Standard mode: bypass FLUX completely.
    if request.references:
        project = resolve_project(request.project_name) if _exists(request.project_name) else _create_generative_project(request.project_name)
        ensure_project_dirs(project)
        ref_path = _stage_supplied_reference(project, Path(request.references[0]))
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
        )
        return {
            "status": "completed",
            "project": str(project),
            "routing": routing,
            "reference": {"image": str(ref_path), "source": "user_supplied", "sha256": file_sha256(ref_path)},
            "generation": gen_meta,
        }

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
        slice_after=request.slice_after,
        dimension_axis=request.dimension_axis,
        cancel_event=cancel_event,
        on_stage=on_stage,
        on_prompt_id=on_prompt_id,
    )
    gen_res["status"] = "completed"
    return gen_res
