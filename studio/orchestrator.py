"""End-to-end Text-to-3D and design orchestration."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from studio.comfy_client import ComfyError
from studio.generate import _create_generative_project, _exists, generate_from_image
from studio.image_gen import generate_reference_image
from studio.intent import DesignBrief, quality_mode_config, route_design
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
