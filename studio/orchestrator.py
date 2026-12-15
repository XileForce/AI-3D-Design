"""End-to-end Text-to-3D and design orchestration."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from studio.comfy_client import ComfyError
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
        chosen_ref = ref_meta
        if ref_meta["assessment"]["suitable"]:
            break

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

    if routing["method"] == "parametric_cad" and (proj_dir is None or not (proj_dir / "src" / "design.py").is_file()):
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

    if request.quality_mode == "exceptional" and not request.references:
        project = resolve_project(request.project_name) if _exists(request.project_name) else _create_generative_project(request.project_name)
        ensure_project_dirs(project)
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
        from studio.candidates import generate_candidates, publish_candidate

        specs = [("trellis2", 1), ("pixal3d", 1), ("trellis2", 2)]
        cand_res = generate_candidates(
            request.project_name,
            Path(ref_meta["image"]),
            specs=specs,
            quality="balanced",
            height_mm=request.size_mm,
            dimension_axis=request.dimension_axis,
            base_url=base_url,
            cancel_event=cancel_event,
            on_stage=on_stage,
            on_prompt_id=on_prompt_id,
        )
        winner_id = cand_res.get("selection", {}).get("selected")
        if not winner_id:
            return {
                "status": "failed",
                "project": str(project),
                "routing": routing,
                "reference": ref_meta,
                "candidates": cand_res,
                "generation": {"readiness": "VALIDATION_FAILED", "mesh": {"published": False, "note": cand_res.get("selection", {}).get("reason", "No candidate passed eligibility gates.")}},
            }
        pub = publish_candidate(project, winner_id)
        return {
            "status": "completed",
            "project": str(project),
            "routing": routing,
            "reference": ref_meta,
            "candidates": cand_res,
            "generation": {"readiness": "GEOMETRY_VALIDATED", "mesh": {"published": True, **pub}, "prompt_id": None},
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
