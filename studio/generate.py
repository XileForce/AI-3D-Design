"""Image-to-3D through the local ComfyUI server.

Geometry is the goal. Uses the official ComfyUI 0.49.0 geometry pipeline
(CFGOverride, RescaleCFG, MoGe FOV for Pixal3D, RemeshMesh solid, DecimateMesh,
MeshSmoothNormals) without texture baking.
"""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

from studio.comfy_client import ComfyClient, ComfyError, ensure_comfy_running, execution_timings, output_files
from studio.fingerprint import file_sha256
from studio.meshops import import_and_prepare
from studio.paths import ensure_project_dirs, resolve_project
from studio.prompts import reference_prompt
from studio.readiness import meaning

PRESETS = {
    "draft": {
        "crop": 512,
        "structure_steps": 12,
        "shape_steps": 12,
        "use_moge": False,
        "upsample": False,
        "remesh_res": 384,
        "decimate_faces": 150000,
    },
    "balanced": {
        "crop": 1024,
        "structure_steps": 12,
        "shape_steps": 20,
        "use_moge": True,
        "upsample": False,
        "remesh_res": 512,
        "decimate_faces": 300000,
    },
    "final": {
        "crop": 1024,
        "structure_steps": 12,
        "shape_steps": 20,
        "use_moge": True,
        "upsample": True,
        "upsample_res": 1536,
        "upsample_steps": 12,
        "remesh_res": 768,
        "decimate_faces": 500000,
    },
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
    "LoadMoGeModel",
    "LoadImage",
    "RemoveBackground",
    "ImageCropToMask",
    "MoGeInference",
    "MoGeGeometryToFOV",
    "Pixal3DConditioning",
    "Pixal3DMultiViewConditioning",
    "Trellis2Conditioning",
    "CFGOverride",
    "RescaleCFG",
    "ModelSamplingSD3",
    "EmptyTrellis2LatentStructure",
    "KSampler",
    "VaeDecodeStructureTrellis2",
    "Trellis2ShapeStage",
    "Trellis2UpsampleStage",
    "VaeDecodeShapeTrellis",
    "RemeshMesh",
    "DecimateMesh",
    "FillHoles",
    "WeldVertices",
    "MeshSmoothNormals",
    "GetMeshInfo",
    "Load3D",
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
    workflow_mode: str = "native",
    save_intermediates: bool = False,
    dimension_axis: str = "height",
    on_submitted: Any = None,
    cancel_event: Any = None,
) -> dict:
    if model not in MODELS:
        raise ValueError(f"Model must be one of: {', '.join(MODELS)}.")
    if workflow_mode not in {"native", "raw"}:
        raise ValueError("workflow_mode must be 'native' or 'raw'.")
    spec = MODELS[model]
    preset = PRESETS[normalize_quality(quality)]
    prefix = f"studio/{generation_id}"

    use_native_cfg = workflow_mode == "native"
    use_moge = workflow_mode == "native" and preset["use_moge"] and model == "pixal3d"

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
        "10": {"class_type": "EmptyTrellis2LatentStructure", "inputs": {"batch_size": 1}},
    }

    if use_native_cfg:
        prompt["20"] = {
            "class_type": "CFGOverride",
            "inputs": {"model": ["3", 0], "cfg": 1.0, "start_percent": 0.667, "end_percent": 1.0},
        }
        prompt["21"] = {"class_type": "RescaleCFG", "inputs": {"model": ["20", 0], "multiplier": 0.7}}
        prompt["9"] = {"class_type": "ModelSamplingSD3", "inputs": {"model": ["21", 0], "shift": 5.0}}
        prompt["22"] = {
            "class_type": "CFGOverride",
            "inputs": {"model": ["3", 0], "cfg": 1.0, "start_percent": 0.769, "end_percent": 1.0},
        }
        prompt["23"] = {"class_type": "RescaleCFG", "inputs": {"model": ["22", 0], "multiplier": 0.5}}
        struct_model = ["9", 0]
        shape_model = ["23", 0]
        struct_cfg = 7.5
    else:
        prompt["9"] = {"class_type": "ModelSamplingSD3", "inputs": {"model": ["3", 0], "shift": 5.0}}
        struct_model = ["9", 0]
        shape_model = ["9", 0]
        struct_cfg = 1.0

    conditioning: dict = {
        "class_type": spec["conditioning"],
        "inputs": {"clip_vision_model": ["2", 0], "image": ["7", 0]},
    }
    if model == "pixal3d":
        if use_moge:
            prompt["24"] = {
                "class_type": "LoadMoGeModel",
                "inputs": {"model_name": "moge_2_vitl_normal_fp16.safetensors"},
            }
            prompt["25"] = {
                "class_type": "MoGeInference",
                "inputs": {
                    "moge_model": ["24", 0],
                    "image": ["7", 0],
                    "resolution_level": 9,
                    "fov_x_degrees": 0.0,
                    "batch_size": 4,
                    "force_projection": True,
                    "apply_mask": True,
                    "refine_steps": 3,
                },
            }
            prompt["26"] = {
                "class_type": "MoGeGeometryToFOV",
                "inputs": {"moge_geometry": ["25", 0], "axis": "horizontal", "unit": "degrees"},
            }
            conditioning["inputs"]["camera_angle_x"] = ["26", 0]
        else:
            conditioning["inputs"]["camera_angle_x"] = 49.13
    prompt["8"] = conditioning

    prompt["11"] = {
        "class_type": "KSampler",
        "inputs": {
            "model": struct_model,
            "seed": int(seed),
            "steps": preset["structure_steps"],
            "cfg": struct_cfg,
            "sampler_name": "euler",
            "scheduler": "normal",
            "positive": ["8", 0],
            "negative": ["8", 1],
            "latent_image": ["10", 0],
            "denoise": 1.0,
        },
    }
    prompt["12"] = {
        "class_type": "VaeDecodeStructureTrellis2",
        "inputs": {"samples": ["11", 0], "vae": ["4", 0], "resolution": "32"},
    }
    prompt["13"] = {
        "class_type": "Trellis2ShapeStage",
        "inputs": {"positive": ["8", 0], "negative": ["8", 1], "voxel": ["12", 0]},
    }
    prompt["14"] = {
        "class_type": "KSampler",
        "inputs": {
            "model": shape_model,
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
    }

    if workflow_mode == "native" and preset.get("upsample"):
        prompt["27"] = {
            "class_type": "Trellis2UpsampleStage",
            "inputs": {
                "positive": ["13", 0],
                "negative": ["13", 1],
                "shape_latent": ["14", 0],
                "vae": ["4", 0],
                "target_resolution": preset["upsample_res"],
            },
        }
        prompt["28"] = {
            "class_type": "KSampler",
            "inputs": {
                "model": shape_model,
                "seed": int(seed),
                "steps": preset["upsample_steps"],
                "cfg": 7.5,
                "sampler_name": "euler",
                "scheduler": "simple",
                "positive": ["27", 0],
                "negative": ["27", 1],
                "latent_image": ["27", 2],
                "denoise": 1.0,
            },
        }
        shape_decode_latent = ["28", 0]
    else:
        shape_decode_latent = ["14", 0]

    prompt["15"] = {"class_type": "VaeDecodeShapeTrellis", "inputs": {"samples": shape_decode_latent, "vae": ["4", 0]}}

    if workflow_mode == "raw":
        prompt["16"] = {"class_type": "SaveGLB", "inputs": {"mesh": ["15", 0], "filename_prefix": prefix}}
    else:
        if save_intermediates:
            prompt["17"] = {
                "class_type": "SaveGLB",
                "inputs": {"mesh": ["15", 0], "filename_prefix": f"{prefix}_raw"},
            }
        prompt["29"] = {
            "class_type": "RemeshMesh",
            "inputs": {
                "mesh": ["15", 0],
                "resolution": preset["remesh_res"],
                "sign_mode": "solid",
                "sign_mode.fill": 20.0,
                "sign_mode.qef": False,
                "band": 1.0,
                "project_back": 0.0,
                "fix_poles": False,
                "smooth_iters": 4,
                "drop_small_components": 0.01,
                "precluster_max_verts": 20000000,
            },
        }
        if save_intermediates:
            prompt["18"] = {
                "class_type": "SaveGLB",
                "inputs": {"mesh": ["29", 0], "filename_prefix": f"{prefix}_remeshed"},
            }
        prompt["30"] = {
            "class_type": "DecimateMesh",
            "inputs": {
                "mesh": ["29", 0],
                "target_face_count": preset["decimate_faces"],
                "placement_mode": "midpoint",
            },
        }
        prompt["31"] = {
            "class_type": "MeshSmoothNormals",
            "inputs": {"mesh": ["30", 0], "crease_angle": 180.0},
        }
        prompt["16"] = {"class_type": "SaveGLB", "inputs": {"mesh": ["31", 0], "filename_prefix": prefix}}

    _reject_remote_nodes(prompt)
    return prompt


def _reject_remote_nodes(prompt: dict) -> None:
    for node in prompt.values():
        name = node.get("class_type", "")
        if name not in LOCAL_NODES:
            raise ComfyError(f"Workflow tried to use a node that is not on the local geometry list: {name}")
        if any(token in name for token in ("Meshy", "Tripo", "Api", "Rodin", "Tencent")):
            raise ComfyError(f"Refusing remote or paid node {name}.")


def _require_nodes(client: ComfyClient, prompt: dict) -> None:
    info = client.object_info()
    missing = sorted({node["class_type"] for node in prompt.values() if node["class_type"] not in info})
    if missing:
        raise ComfyError(
            "The running ComfyUI is missing nodes this workflow needs: " + ", ".join(missing)
        )
    loader_checks = (
        ("UNETLoader", "unet_name"),
        ("VAELoader", "vae_name"),
        ("CLIPVisionLoader", "clip_name"),
        ("LoadBackgroundRemovalModel", "bg_removal_name"),
        ("LoadMoGeModel", "model_name"),
    )
    for class_type, input_key in loader_checks:
        loader_req = info.get(class_type, {}).get("input", {}).get("required", {}).get(input_key, [])
        choices: list[str] = []
        if loader_req and isinstance(loader_req[0], list):
            choices = loader_req[0]
        elif len(loader_req) > 1 and isinstance(loader_req[1], dict):
            choices = loader_req[1].get("options") or []
        for node in prompt.values():
            if node["class_type"] == class_type:
                wanted = node["inputs"][input_key]
                if choices and wanted not in choices:
                    raise ComfyError(
                        f"Model file {wanted} for {class_type} is not installed in ComfyUI. "
                        "Do not download a second copy if it is still transferring."
                    )


def _gpu_snapshot(stats: dict) -> dict:
    device = (stats.get("devices") or [{}])[0]
    return {
        "device": device.get("name"),
        "vram_total_gb": round(float(device.get("vram_total") or 0) / 1e9, 2),
        "vram_free_gb": round(float(device.get("vram_free") or 0) / 1e9, 2),
    }


def _finalize_generation(
    client: ComfyClient,
    project: Path,
    folder: Path,
    entry: dict,
    *,
    generation_id: str,
    prompt_id: str,
    model: str,
    quality: str,
    seed: int,
    image: Path,
    image_sha: str,
    uploaded: str,
    height_mm: float | None,
    workflow_mode: str,
    elapsed_wait_s: float,
    gpu_before: dict,
    dimension_axis: str = "height",
    cancel_event: Any = None,
    defer_publish: bool = False,
) -> dict:
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("Generation cancelled before finalization.")
    t_dl0 = time.perf_counter()
    files = [item for item in output_files(entry) if str(item.get("filename", "")).lower().endswith(".glb")]
    if not files:
        raise ComfyError(
            f"Prompt {prompt_id} finished without a GLB in its own history. "
            "The output folder was not scanned for an unrelated file."
        )
    # Main output is the last SaveGLB (prefix without _raw / _remeshed) if intermediates were saved.
    main_files = [
        item for item in files
        if not ("_raw" in str(item.get("filename", "")) or "_remeshed" in str(item.get("filename", "")))
    ]
    target_item = main_files[-1] if main_files else files[-1]
    destination = folder / "original.glb"
    client.download_output(target_item, destination)
    for item in files:
        fname = str(item.get("filename", ""))
        if item is not target_item:
            client.download_output(item, folder / fname)
    download_s = round(time.perf_counter() - t_dl0, 3)

    t_prep0 = time.perf_counter()
    prepared = import_and_prepare(
        destination,
        project,
        height_mm=height_mm,
        y_up_to_z_up=True,
        generation_id=generation_id,
        dimension_axis=dimension_axis,
        cancel_event=cancel_event,
        defer_publish=defer_publish,
    )
    prepare_s = round(time.perf_counter() - t_prep0, 3)

    timings = execution_timings(entry)
    gpu_after = _gpu_snapshot(client.system_stats())
    assessment = prepared.get("assessment")
    readiness = (assessment or {}).get("readiness") or ("GENERATED" if prepared.get("published") else "VALIDATION_FAILED")
    if height_mm is None:
        readiness = "DRAFT"

    prompt_record = {
        "prompt_id": prompt_id,
        "generation_id": generation_id,
        "model": model,
        "quality": quality,
        "workflow_mode": workflow_mode,
        "seed": seed,
        "image_sha256": image_sha,
        "status": "completed",
        "glb": str(destination),
    }
    (folder / "prompt.json").write_text(json.dumps(prompt_record, indent=2), encoding="utf-8")

    metadata = {
        "generation_id": generation_id,
        "prompt_id": prompt_id,
        "model": model,
        "quality": quality,
        "workflow_mode": workflow_mode,
        "seed": seed,
        "seconds": round(elapsed_wait_s + download_s + prepare_s, 2),
        "timings": {
            "comfy_wait_s": round(elapsed_wait_s, 3),
            "server_execution_ms": timings.get("server_execution_ms"),
            "cached_nodes": timings.get("cached_nodes"),
            "download_s": download_s,
            "prepare_and_validate_s": prepare_s,
        },
        "gpu_before": gpu_before,
        "gpu_after": gpu_after,
        "image": str(image),
        "image_sha256": image_sha,
        "uploaded_as": uploaded,
        "glb": str(destination),
        "readiness": readiness,
        "readiness_meaning": meaning(readiness),
        "mesh": prepared,
        "assessment": assessment,
        "texture": "not requested; geometry-only workflow",
        "upsample": PRESETS[quality].get("upsample_res") if PRESETS[quality].get("upsample") else "not requested",
    }
    (folder / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    from studio.manifest import update_manifest

    update_manifest(
        project,
        {
            "project_type": "generative",
            "name": project.name,
            "backend": model,
            "quality": quality,
            "generation": str(folder),
            "prompt_id": prompt_id,
            "latest_generation_id": generation_id,
        },
    )
    return metadata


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
    workflow_mode: str = "native",
    save_intermediates: bool = False,
    dimension_axis: str = "height",
    on_submitted: Any = None,
    cancel_event: Any = None,
    defer_publish: bool = False,
) -> dict:
    quality = normalize_quality(quality)
    project = resolve_project(project_name) if _exists(project_name) else _create_generative_project(project_name)
    if (project / "src" / "design.py").is_file():
        raise ValueError(
            f"Project {project.name} is a parametric CAD project (src/design.py exists). "
            "Refusing to convert it into a generative project."
        )
    ensure_project_dirs(project)
    generation_id = time.strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:8]
    folder = project / "generations" / generation_id
    folder.mkdir(parents=True)
    image_sha = file_sha256(image.resolve())

    client = ComfyClient(base_url)
    gpu_before = _gpu_snapshot(ensure_comfy_running(base_url))
    uploaded = client.upload_image(image)
    prompt = build_geometry_prompt(
        model=model,
        image_name=uploaded,
        seed=seed,
        quality=quality,
        generation_id=generation_id,
        workflow_mode=workflow_mode,
        save_intermediates=save_intermediates,
    )
    _require_nodes(client, prompt)
    (folder / "workflow.json").write_text(json.dumps(prompt, indent=2), encoding="utf-8")
    started = time.perf_counter()
    prompt_id = client.submit(prompt)
    if on_submitted is not None:
        on_submitted(prompt_id)
    (folder / "prompt.json").write_text(
        json.dumps(
            {
                "prompt_id": prompt_id,
                "generation_id": generation_id,
                "model": model,
                "quality": quality,
                "workflow_mode": workflow_mode,
                "seed": seed,
                "image_sha256": image_sha,
                "status": "submitted",
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    entry = client.wait(prompt_id, timeout=timeout)
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("Generation cancelled after ComfyUI wait.")
    elapsed_wait = time.perf_counter() - started
    return _finalize_generation(
        client,
        project,
        folder,
        entry,
        generation_id=generation_id,
        prompt_id=prompt_id,
        model=model,
        quality=quality,
        seed=seed,
        image=image,
        image_sha=image_sha,
        uploaded=uploaded,
        height_mm=height_mm,
        workflow_mode=workflow_mode,
        elapsed_wait_s=elapsed_wait,
        gpu_before=gpu_before,
        dimension_axis=dimension_axis,
        cancel_event=cancel_event,
        defer_publish=defer_publish,
    )


def recover_generation(
    project_name: str,
    generation_id: str,
    *,
    height_mm: float | None = None,
    timeout: float = 1800,
    base_url: str = "http://127.0.0.1:8188",
) -> dict:
    """Recover an already-submitted ComfyUI job from generations/<id>/prompt.json without resubmitting."""
    project = resolve_project(project_name)
    folder = project / "generations" / generation_id
    prompt_file = folder / "prompt.json"
    if not prompt_file.is_file():
        raise FileNotFoundError(f"No prompt.json found in {folder}.")
    rec = json.loads(prompt_file.read_text(encoding="utf-8"))
    prompt_id = rec["prompt_id"]
    client = ComfyClient(base_url)
    gpu_before = _gpu_snapshot(ensure_comfy_running(base_url))
    started = time.perf_counter()
    entry = client.wait(prompt_id, timeout=timeout)
    elapsed_wait = time.perf_counter() - started
    return _finalize_generation(
        client,
        project,
        folder,
        entry,
        generation_id=generation_id,
        prompt_id=prompt_id,
        model=rec.get("model", "pixal3d"),
        quality=rec.get("quality", "balanced"),
        seed=int(rec.get("seed", 1)),
        image=Path(rec.get("image", "recovered")),
        image_sha=rec.get("image_sha256", ""),
        uploaded="",
        height_mm=height_mm,
        workflow_mode=rec.get("workflow_mode", "native"),
        elapsed_wait_s=elapsed_wait,
        gpu_before=gpu_before,
        dimension_axis=dimension_axis,
    )


def prepare_text_prompt(project_name: str, description: str, *, style: str = "clay") -> dict:
    """Record a reconstruction prompt. Does not call a remote image API.

    No local text-to-image checkpoint is required for this step. Image
    generation stays blocked until a checkpoint exists in the local ComfyUI
    models/checkpoints folder.
    """
    project = resolve_project(project_name) if _exists(project_name) else _create_generative_project(project_name)
    if (project / "src" / "design.py").is_file():
        raise ValueError(f"Project {project.name} is a parametric CAD project.")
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
