"""Local text-to-image and reference-image editing using FLUX.2 Klein 4B FP8 in ComfyUI."""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from studio.comfy_client import ComfyClient, ComfyError, execution_timings, output_files
from studio.fingerprint import file_sha256
from studio.paths import ensure_project_dirs, resolve_project
from studio.resources import ResourceMonitor

IMAGE_MODEL_ASSETS = {
    "unet": "flux-2-klein-4b-fp8.safetensors",
    "clip": "qwen_3_4b.safetensors",
    "vae": "flux2-vae.safetensors",
}

IMAGE_PRESETS = {
    "draft": {"width": 768, "height": 768, "steps": 4, "cfg": 1.0},
    "balanced": {"width": 1024, "height": 1024, "steps": 4, "cfg": 1.0},
    "final": {"width": 1024, "height": 1024, "steps": 6, "cfg": 1.0},
}
IMAGE_ALIASES = {"fast": "draft", "quick": "draft", "standard": "balanced", "maximum": "final", "exceptional": "final"}

LOCAL_IMAGE_NODES = {
    "UNETLoader",
    "CLIPLoader",
    "VAELoader",
    "CLIPTextEncode",
    "ConditioningZeroOut",
    "EmptyFlux2LatentImage",
    "KSamplerSelect",
    "Flux2Scheduler",
    "RandomNoise",
    "CFGGuider",
    "SamplerCustomAdvanced",
    "VAEDecode",
    "VAEEncode",
    "LoadImage",
    "ImageScaleToTotalPixels",
    "ReferenceLatent",
    "SaveImage",
}


def normalize_image_quality(quality: str) -> str:
    key = IMAGE_ALIASES.get(quality.lower().strip(), quality.lower().strip())
    if key not in IMAGE_PRESETS:
        raise ValueError(f"Image quality must be one of: {', '.join(IMAGE_PRESETS)}.")
    return key


def build_reconstruction_prompt(description: str, *, style: str = "neutral clay sculpture") -> str:
    """Format a prompt optimized for clean silhouette and 3D reconstruction."""
    return build_view_prompt(description, "three_quarter", style=style)


def build_view_prompt(description: str, view: str, *, style: str = "neutral clay sculpture") -> str:
    """Prompt for one isolated reconstruction view. Never requests a multi-panel collage."""
    clean = description.strip().rstrip(".")
    poses = {
        "front": "straight-on front elevation view facing the front directly, single view only",
        "left": "pure left side profile view facing left, showing full length and side silhouette, single view only",
        "back": "straight-on rear elevation view facing the back directly, single view only",
        "right": "pure right side profile view facing right, showing full length and side silhouette, single view only",
        "three_quarter": "informative front three-quarter perspective view showing front, side, length, width, and height together, single view only",
    }
    pose = poses.get(view, poses["three_quarter"])
    return (
        f"Studio 3D product render of a single {clean}, {style}, {pose}, "
        "one single camera angle, full object centered on a solid black background, "
        "object spans about 85 percent of the square frame, clean silhouette, "
        "soft even lighting, no collage, no grid, no split screen, no multiple angles, no text, no watermark, solid physical thickness"
    )


def compare_reference_strategies(description: str, view: str = "left") -> dict[str, Any]:
    """Describe both reference methods. Neither is treated as better before a workstation comparison."""
    master = build_view_prompt(description, "three_quarter")
    edit = (
        f"Edit the master reference into the {view} cardinal view. Keep the same object, proportions, pose, "
        "features, elevation 0, field of view 20 degrees, and black background. Do not redesign the object."
    )
    sheet = (
        "Generate one turnaround sheet with front, left, rear, and right views in that order, "
        "identical scale, elevation 0, and field of view 20 degrees, then split the sheet into cardinal images."
    )
    return {
        "flux_master_then_edit": {"master_prompt": master, "edit_prompt": edit},
        "flux_turnaround_sheet": {"prompt": sheet},
        "preferred": None,
        "note": "These approaches are compared on the workstation. Neither is assumed to produce more consistent views.",
    }


def build_t2i_prompt(
    *,
    prompt_text: str,
    seed: int = 1,
    quality: str = "balanced",
    prefix: str = "studio/ref",
) -> dict[str, dict[str, Any]]:
    preset = IMAGE_PRESETS[normalize_image_quality(quality)]
    w, h = preset["width"], preset["height"]
    return {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": IMAGE_MODEL_ASSETS["unet"], "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": IMAGE_MODEL_ASSETS["clip"], "type": "flux2", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": IMAGE_MODEL_ASSETS["vae"]}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": prompt_text}},
        "5": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["4", 0]}},
        "6": {"class_type": "EmptyFlux2LatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        "7": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
        "8": {"class_type": "Flux2Scheduler", "inputs": {"steps": preset["steps"], "width": w, "height": h}},
        "9": {"class_type": "RandomNoise", "inputs": {"noise_seed": int(seed)}},
        "10": {
            "class_type": "CFGGuider",
            "inputs": {"model": ["1", 0], "positive": ["4", 0], "negative": ["5", 0], "cfg": preset["cfg"]},
        },
        "11": {
            "class_type": "SamplerCustomAdvanced",
            "inputs": {
                "noise": ["9", 0],
                "guider": ["10", 0],
                "sampler": ["7", 0],
                "sigmas": ["8", 0],
                "latent_image": ["6", 0],
            },
        },
        "12": {"class_type": "VAEDecode", "inputs": {"samples": ["11", 0], "vae": ["3", 0]}},
        "13": {"class_type": "SaveImage", "inputs": {"images": ["12", 0], "filename_prefix": prefix}},
    }


def build_image_edit_prompt(
    *,
    image_name: str,
    edit_instruction: str,
    seed: int = 1,
    quality: str = "balanced",
    prefix: str = "studio/ref_edit",
) -> dict[str, dict[str, Any]]:
    preset = IMAGE_PRESETS[normalize_image_quality(quality)]
    w, h = preset["width"], preset["height"]
    prompt = build_t2i_prompt(prompt_text=edit_instruction, seed=seed, quality=quality, prefix=prefix)
    prompt["14"] = {"class_type": "LoadImage", "inputs": {"image": image_name}}
    prompt["15"] = {
        "class_type": "ImageScaleToTotalPixels",
        "inputs": {"image": ["14", 0], "upscale_method": "nearest-exact", "megapixels": 1.0, "resolution_steps": 1},
    }
    prompt["16"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["15", 0], "vae": ["3", 0]}}
    prompt["17"] = {"class_type": "ReferenceLatent", "inputs": {"conditioning": ["4", 0], "latent": ["16", 0]}}
    prompt["18"] = {"class_type": "ReferenceLatent", "inputs": {"conditioning": ["5", 0], "latent": ["16", 0]}}
    prompt["10"]["inputs"]["positive"] = ["17", 0]
    prompt["10"]["inputs"]["negative"] = ["18", 0]
    return prompt


def _require_image_assets(client: ComfyClient, prompt: dict[str, dict[str, Any]]) -> None:
    for node in prompt.values():
        ct = node.get("class_type", "")
        if ct not in LOCAL_IMAGE_NODES:
            raise ComfyError(f"Image workflow uses unsupported node: {ct}")
    info = client.object_info()
    missing = sorted({n["class_type"] for n in prompt.values() if n["class_type"] not in info})
    if missing:
        raise ComfyError("ComfyUI is missing image-generation nodes: " + ", ".join(missing))

    checks = (
        ("UNETLoader", "unet_name"),
        ("CLIPLoader", "clip_name"),
        ("VAELoader", "vae_name"),
    )
    for ct, key in checks:
        req = info.get(ct, {}).get("input", {}).get("required", {}).get(key, [])
        choices = req[0] if req and isinstance(req[0], list) else []
        for node in prompt.values():
            if node["class_type"] == ct:
                wanted = node["inputs"][key]
                if choices and wanted not in choices:
                    raise ComfyError(f"Required image model asset '{wanted}' for {ct} is not installed in ComfyUI.")


def assess_reference_image(image_path: Path) -> dict[str, Any]:
    """Deterministic image-quality heuristic for 3D reconstruction suitability."""
    img = Image.open(image_path).convert("RGB")
    arr = np.asarray(img, dtype=np.float32) / 255.0
    h, w, _ = arr.shape
    border = np.concatenate([arr[0, :], arr[-1, :], arr[:, 0], arr[:, -1]], axis=0)
    bg_color = np.median(border, axis=0)
    dist = np.linalg.norm(arr - bg_color, axis=2)
    fg_mask = dist > 0.12
    fg_ratio = float(np.mean(fg_mask))
    border_fg = float(
        np.mean(
            np.concatenate([fg_mask[0, :], fg_mask[-1, :], fg_mask[:, 0], fg_mask[:, -1]])
        )
    )
    suitable = (0.08 <= fg_ratio <= 0.85) and (border_fg < 0.25) and (min(w, h) >= 512)
    reasons: list[str] = []
    if fg_ratio < 0.08:
        reasons.append("Foreground object is too small or blends into background.")
    if fg_ratio > 0.85:
        reasons.append("Foreground fills too much of the frame.")
    if border_fg >= 0.25:
        reasons.append("Object appears clipped at the image border.")
    return {
        "suitable": suitable,
        "foreground_ratio": round(fg_ratio, 3),
        "border_clip_ratio": round(border_fg, 3),
        "resolution": [w, h],
        "reasons": reasons,
        "kind": "heuristic",
        "note": "Deterministic background-separation and framing check; not artistic/vision critique.",
    }


def generate_reference_image(
    project: Path,
    description: str,
    *,
    style: str = "neutral clay sculpture",
    seed: int = 1,
    quality: str = "balanced",
    base_url: str = "http://127.0.0.1:8188",
    timeout: float = 300.0,
    on_submitted: Any = None,
    view_label: str | None = None,
) -> dict[str, Any]:
    ensure_project_dirs(project)
    ref_id = time.strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:8]
    ref_dir = project / "references" / "generated" / ref_id
    ref_dir.mkdir(parents=True, exist_ok=True)
    from studio.multiview import classify_subject, informative_view

    view = view_label or informative_view(classify_subject(description))
    prompt_text = build_view_prompt(description, view, style=style)
    workflow = build_t2i_prompt(prompt_text=prompt_text, seed=seed, quality=quality, prefix=f"studio/ref_{ref_id}")

    client = ComfyClient(base_url)
    client.system_stats()
    _require_image_assets(client, workflow)
    (ref_dir / "workflow.json").write_text(json.dumps(workflow, indent=2), encoding="utf-8")

    with ResourceMonitor() as mon:
        started = time.perf_counter()
        prompt_id = client.submit(workflow)
        if on_submitted is not None:
            on_submitted(prompt_id)
        (ref_dir / "prompt.json").write_text(
            json.dumps({"prompt_id": prompt_id, "ref_id": ref_id, "seed": seed, "quality": quality, "status": "submitted"}, indent=2),
            encoding="utf-8",
        )
        entry = client.wait(prompt_id, timeout=timeout)
        elapsed = round(time.perf_counter() - started, 2)

    files = [f for f in output_files(entry) if str(f.get("filename", "")).lower().endswith((".png", ".jpg", ".webp"))]
    if not files:
        raise ComfyError(f"Image prompt {prompt_id} finished without an image output.")
    dest = ref_dir / "reference.png"
    client.download_output(files[0], dest)
    # Also copy to references/latest_reference.png for quick inspection
    latest = project / "references" / "latest_reference.png"
    latest.write_bytes(dest.read_bytes())

    assessment = assess_reference_image(dest)
    timings = execution_timings(entry)
    meta = {
        "ref_id": ref_id,
        "prompt_id": prompt_id,
        "model": IMAGE_MODEL_ASSETS["unet"],
        "prompt_text": prompt_text,
        "view_label": view,
        "seed": seed,
        "quality": quality,
        "elapsed_s": elapsed,
        "server_execution_ms": timings.get("server_execution_ms"),
        "image": str(dest),
        "image_sha256": file_sha256(dest),
        "assessment": assessment,
        "resources": mon.summary(),
    }
    (ref_dir / "metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


def edit_reference_image(
    project: Path,
    source_image: Path,
    edit_instruction: str,
    *,
    seed: int = 1,
    quality: str = "balanced",
    base_url: str = "http://127.0.0.1:8188",
    timeout: float = 300.0,
    on_submitted: Any = None,
) -> dict[str, Any]:
    ensure_project_dirs(project)
    ref_id = time.strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:8]
    ref_dir = project / "references" / "generated" / ref_id
    ref_dir.mkdir(parents=True, exist_ok=True)
    client = ComfyClient(base_url)
    client.system_stats()
    uploaded = client.upload_image(source_image)
    workflow = build_image_edit_prompt(
        image_name=uploaded,
        edit_instruction=edit_instruction,
        seed=seed,
        quality=quality,
        prefix=f"studio/edit_{ref_id}",
    )
    _require_image_assets(client, workflow)
    (ref_dir / "workflow.json").write_text(json.dumps(workflow, indent=2), encoding="utf-8")

    with ResourceMonitor() as mon:
        started = time.perf_counter()
        prompt_id = client.submit(workflow)
        if on_submitted is not None:
            on_submitted(prompt_id)
        (ref_dir / "prompt.json").write_text(
            json.dumps({"prompt_id": prompt_id, "ref_id": ref_id, "source": str(source_image), "status": "submitted"}, indent=2),
            encoding="utf-8",
        )
        entry = client.wait(prompt_id, timeout=timeout)
        elapsed = round(time.perf_counter() - started, 2)

    files = [f for f in output_files(entry) if str(f.get("filename", "")).lower().endswith((".png", ".jpg", ".webp"))]
    if not files:
        raise ComfyError(f"Edit prompt {prompt_id} finished without an image output.")
    dest = ref_dir / "reference.png"
    client.download_output(files[0], dest)
    assessment = assess_reference_image(dest)
    meta = {
        "ref_id": ref_id,
        "prompt_id": prompt_id,
        "source_image": str(source_image),
        "edit_instruction": edit_instruction,
        "seed": seed,
        "elapsed_s": elapsed,
        "image": str(dest),
        "image_sha256": file_sha256(dest),
        "assessment": assessment,
        "resources": mon.summary(),
    }
    (ref_dir / "metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


def recover_image_generation(project: Path, ref_id: str, *, base_url: str = "http://127.0.0.1:8188") -> dict[str, Any]:
    ref_dir = project / "references" / "generated" / ref_id
    prompt_file = ref_dir / "prompt.json"
    if not prompt_file.is_file():
        raise FileNotFoundError(f"No prompt.json in {ref_dir}")
    rec = json.loads(prompt_file.read_text(encoding="utf-8"))
    client = ComfyClient(base_url)
    entry = client.wait(rec["prompt_id"], timeout=300.0)
    files = [f for f in output_files(entry) if str(f.get("filename", "")).lower().endswith((".png", ".jpg", ".webp"))]
    if not files:
        raise ComfyError("Recovered image prompt had no image output.")
    dest = ref_dir / "reference.png"
    client.download_output(files[0], dest)
    return {"ref_id": ref_id, "prompt_id": rec["prompt_id"], "image": str(dest), "assessment": assess_reference_image(dest)}
