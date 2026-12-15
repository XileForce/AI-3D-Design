"""Image-to-3D through the local ComfyUI server.

Geometry is the goal. Texture sampling and the 1536 upsample stage from the
official template are not submitted, because this machine has 16 GB of VRAM.
Sampler settings below were read from the installed template
3d_pixal3d_trellis2_image_to_model.json (ComfyUI 0.49.0): structure uses 12
euler steps at CFG 1, and the shape stage uses 12 euler steps at CFG 7.5.
The model passes through ModelSamplingSD3 with shift 5, matching that template.
"""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

from studio.comfy_client import ComfyClient, ComfyError, output_files
from studio.meshops import assess_print_mesh, import_and_prepare
from studio.paths import ensure_project_dirs, resolve_project
from studio.prompts import reference_prompt
from studio.readiness import meaning

PRESETS = {
    "draft": {"crop": 512, "structure_steps": 8, "shape_steps": 8},
    "balanced": {"crop": 512, "structure_steps": 12, "shape_steps": 12},
    "final": {"crop": 768, "structure_steps": 12, "shape_steps": 12},
}
ALIASES = {"fast": "draft", "maximum": "final"}
MODELS = {
    "pixal3d": {
        "unet": "pixal3d_int8_convrot.safetensors",
        "conditioning": "Pixal3DConditioning",
        "pad": 1.1,
    },
    "trellis2": {
        "unet": "trellis_2_int8_convrot.safetensors",
        "conditioning": "Trellis2Conditioning",
        "pad": 1.0,
    },
}
LOCAL_NODES = {
    "LoadBackgroundRemovalModel",
    "CLIPVisionLoader",
    "UNETLoader",
    "VAELoader",
    "LoadImage",
    "RemoveBackground",
    "ImageCropToMask",
    "Pixal3DConditioning",
    "Trellis2Conditioning",
    "ModelSamplingSD3",
    "EmptyTrellis2LatentStructure",
    "KSampler",
    "VaeDecodeStructureTrellis2",
    "Trellis2ShapeStage",
    "VaeDecodeShapeTrellis",
    "SaveGLB",
}


def normalize_quality(quality: str) -> str:
    quality = ALIASES.get(quality, quality)
    if quality not in PRESETS:
        raise ValueError(f"Quality must be one of: {', '.join(PRESETS)}.")
    return quality


def build_geometry_prompt(
    *,
    model: str,
    image_name: str,
    seed: int,
    quality: str,
    generation_id: str,
) -> dict:
    if model not in MODELS:
        raise ValueError(f"Model must be one of: {', '.join(MODELS)}.")
    spec = MODELS[model]
    preset = PRESETS[normalize_quality(quality)]
    prefix = f"studio/{generation_id}"
    prompt: dict[str, dict] = {
        "1": {"class_type": "LoadBackgroundRemovalModel", "inputs": {"bg_removal_name": "birefnet.safetensors"}},
        "2": {"class_type": "CLIPVisionLoader", "inputs": {"clip_name": "dino_v3_L_naf_fp32.safetensors"}},
        "3": {"class_type": "UNETLoader", "inputs": {"unet_name": spec["unet"], "weight_dtype": "default"}},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": "trellis_2_shape_vae_bf16.safetensors"}},
        "5": {"class_type": "LoadImage", "inputs": {"image": image_name}},
        "6": {"class_type": "RemoveBackground", "inputs": {"bg_removal_model": ["1", 0], "image": ["5", 0]}},
        "7": {
            "class_type": "ImageCropToMask",
            "inputs": {
                "images": ["5", 0],
                "masks": ["6", 0],
                "width": preset["crop"],
                "height": preset["crop"],
                "pad_factor": spec["pad"],
                "grow_mask": 0,
                "background": "#000000",
            },
        },
        "9": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["3", 0], "shift": 5.0}},
        "10": {"class_type": "EmptyTrellis2LatentStructure", "inputs": {"batch_size": 1}},
        "11": {
            "class_type": "KSampler",
            "inputs": {
                "model": ["9", 0],
                "seed": int(seed),
                "steps": preset["structure_steps"],
                "cfg": 1.0,
                "sampler_name": "euler",
                "scheduler": "normal",
                "positive": ["8", 0],
                "negative": ["8", 1],
                "latent_image": ["10", 0],
                "denoise": 1.0,
            },
        },
        "12": {
            "class_type": "VaeDecodeStructureTrellis2",
            "inputs": {"samples": ["11", 0], "vae": ["4", 0], "resolution": "32"},
        },
        "13": {
            "class_type": "Trellis2ShapeStage",
            "inputs": {"positive": ["8", 0], "negative": ["8", 1], "voxel": ["12", 0]},
        },
        "14": {
            "class_type": "KSampler",
            "inputs": {
                "model": ["9", 0],
                "seed": int(seed),
                "steps": preset["shape_steps"],
                "cfg": 7.5,
                "sampler_name": "euler",
                "scheduler": "normal",
                "positive": ["13", 0],
                "negative": ["13", 1],
                "latent_image": ["13", 2],
                "denoise": 1.0,
            },
        },
        "15": {"class_type": "VaeDecodeShapeTrellis", "inputs": {"samples": ["14", 0], "vae": ["4", 0]}},
        "16": {"class_type": "SaveGLB", "inputs": {"mesh": ["15", 0], "filename_prefix": prefix}},
    }
    conditioning: dict = {
        "class_type": spec["conditioning"],
        "inputs": {"clip_vision_model": ["2", 0], "image": ["7", 0]},
    }
    if model == "pixal3d":
        conditioning["inputs"]["camera_angle_x"] = 49.13
    prompt["8"] = conditioning
    _reject_remote_nodes(prompt)
    return prompt


def _reject_remote_nodes(prompt: dict) -> None:
    for node in prompt.values():
        name = node.get("class_type", "")
        if name not in LOCAL_NODES:
            raise ComfyError(f"Workflow tried to use a node that is not on the local geometry list: {name}")
        if any(token in name for token in ("Meshy", "Tripo", "Api")):
            raise ComfyError(f"Refusing remote or paid node {name}.")


def _require_nodes(client: ComfyClient, prompt: dict) -> None:
    info = client.object_info()
    missing = sorted({node["class_type"] for node in prompt.values() if node["class_type"] not in info})
    if missing:
        raise ComfyError(
            "The running ComfyUI is missing nodes this workflow needs: " + ", ".join(missing)
        )
    unet_loader = info.get("UNETLoader", {}).get("input", {}).get("required", {}).get("unet_name", [[]])
    choices = unet_loader[0] if unet_loader else []
    for node in prompt.values():
        if node["class_type"] == "UNETLoader":
            wanted = node["inputs"]["unet_name"]
            if choices and wanted not in choices:
                raise ComfyError(
                    f"Model file {wanted} is not installed in ComfyUI. "
                    "Do not download a second copy if it is still transferring."
                )


def generate_from_image(
    project_name: str,
    image: Path,
    *,
    model: str = "pixal3d",
    quality: str = "balanced",
    seed: int = 1,
    height_mm: float | None = None,
    timeout: float = 1800,
    base_url: str = "http://127.0.0.1:8188",
) -> dict:
    quality = normalize_quality(quality)
    project = resolve_project(project_name) if _exists(project_name) else _create_generative_project(project_name)
    ensure_project_dirs(project)
    generation_id = time.strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:8]
    folder = project / "generations" / generation_id
    folder.mkdir(parents=True)
    client = ComfyClient(base_url)
    client.system_stats()
    uploaded = client.upload_image(image)
    prompt = build_geometry_prompt(
        model=model,
        image_name=uploaded,
        seed=seed,
        quality=quality,
        generation_id=generation_id,
    )
    _require_nodes(client, prompt)
    (folder / "workflow.json").write_text(json.dumps(prompt, indent=2), encoding="utf-8")
    started = time.perf_counter()
    prompt_id = client.submit(prompt)
    entry = client.wait(prompt_id, timeout=timeout)
    elapsed = time.perf_counter() - started
    files = [item for item in output_files(entry) if str(item.get("filename", "")).lower().endswith(".glb")]
    if not files:
        raise ComfyError(
            f"Prompt {prompt_id} finished without a GLB in its own history. "
            "The output folder was not scanned for an unrelated file."
        )
    destination = folder / "original.glb"
    client.download_output(files[0], destination)
    prepared = import_and_prepare(
        destination,
        project,
        height_mm=height_mm,
        y_up_to_z_up=True,
    )
    assessment = None
    readiness = "GENERATED"
    if height_mm is not None and prepared.get("print_stl"):
        assessment = assess_print_mesh(Path(prepared["print_stl"]), height_mm)
        readiness = assessment["readiness"]
    metadata = {
        "generation_id": generation_id,
        "prompt_id": prompt_id,
        "model": model,
        "quality": quality,
        "seed": seed,
        "seconds": round(elapsed, 2),
        "image": str(image),
        "uploaded_as": uploaded,
        "glb": str(destination),
        "readiness": readiness,
        "readiness_meaning": meaning(readiness),
        "mesh": prepared,
        "assessment": assessment,
        "texture": "not requested; geometry-only workflow",
        "upsample": "not requested; 1536 upsample is not used on 16 GB",
    }
    (folder / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    manifest = {
        "manifest_version": 1,
        "project_type": "generative",
        "name": project.name,
        "design_intent": "",
        "latest_readiness": readiness,
        "published_readiness": readiness if readiness in {"GEOMETRY_VALIDATED", "VALIDATED_WITH_WARNINGS"} else None,
        "latest_revision": generation_id,
        "published_revision": generation_id if readiness in {"GEOMETRY_VALIDATED", "VALIDATED_WITH_WARNINGS"} else None,
        "backend": model,
        "quality": quality,
        "physical_dimensions_mm": {"height": height_mm} if height_mm else None,
        "stale": False,
        "generation": str(folder),
    }
    (project / "project.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return metadata


def prepare_text_prompt(project_name: str, description: str, *, style: str = "clay") -> dict:
    """Record a reconstruction prompt. Does not call a remote image API.

    No local text-to-image checkpoint is required for this step. Image
    generation stays blocked until a checkpoint exists in the local ComfyUI
    models/checkpoints folder.
    """
    project = resolve_project(project_name) if _exists(project_name) else _create_generative_project(project_name)
    ensure_project_dirs(project)
    prompt = reference_prompt(description, style=style)
    path = project / "references" / "reference_prompt.txt"
    path.write_text(prompt + "\n", encoding="utf-8")
    return {
        "project": str(project),
        "prompt_file": str(path),
        "prompt": prompt,
        "image_generation": "blocked",
        "reason": (
            "No local checkpoint was selected. Supply a reference image to "
            "studio generate --image. This workspace will not call a paid or remote image API."
        ),
    }


def _exists(name: str) -> bool:
    try:
        resolve_project(name)
    except FileNotFoundError:
        return False
    return True


def _create_generative_project(name: str) -> Path:
    from studio.paths import projects_dir

    slug = "".join(ch if ch.isalnum() or ch in ("-", "_") else "-" for ch in name.strip()).strip("-")
    if not slug:
        raise ValueError("Project name is empty.")
    project = projects_dir() / slug
    if _exists(slug):
        return resolve_project(slug)
    ensure_project_dirs(project)
    (project / "project.json").write_text(
        json.dumps(
            {
                "manifest_version": 1,
                "project_type": "generative",
                "name": slug,
                "latest_readiness": "DRAFT",
                "published_readiness": None,
                "stale": False,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return project
