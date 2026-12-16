"""Subject-aware reference views and native Pixal3D multi-view reconstruction.

Cardinal views follow the official ComfyUI ``Pixal3DMultiViewConditioning`` rig:
front azimuth 0, left 90, back 180, right 270, elevation 0, Z-up, horizontal
FOV 20 degrees for synthesized orbit renders. A three-quarter image is not
placed in a cardinal slot.

Cloud runs can build the workflow and score references. They do not mark a
live multi-view generation as successful.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

import numpy as np
from PIL import Image

from studio.fingerprint import file_sha256

CARDINAL_VIEWS = ("front", "left", "back", "right")
VIEW_ALIASES = {
    "rear": "back",
    "back": "back",
    "front": "front",
    "left": "left",
    "right": "right",
    "three_quarter": "three_quarter",
    "three-quarter": "three_quarter",
    "3/4": "three_quarter",
    "3q": "three_quarter",
}
# Official node: _VIEW_AZIMUTHS in comfy_extras/nodes_trellis2.py
PIXAL3D_AZIMUTHS = {"front": 0.0, "left": 90.0, "back": 180.0, "right": 270.0}
PIXAL3D_ELEVATION = 0.0
PIXAL3D_RIG_FOV = 20.0
MULTIVIEW_NODE = "Pixal3DMultiViewConditioning"
MULTIVIEW_UNET = "pixal3d_multiview_int8_convrot.safetensors"
REUSED_ASSETS = (
    "dino_v3_L_naf_fp32.safetensors",
    "trellis_2_shape_vae_bf16.safetensors",
    "birefnet.safetensors",
    "pixal3d_int8_convrot.safetensors",
    "trellis_2_int8_convrot.safetensors",
)
BENEFITING_CATEGORIES = {"vehicle", "creature", "bust", "character"}


def canonical_view(label: str | None) -> str | None:
    if not label:
        return None
    key = str(label).strip().lower().replace(" ", "_")
    return VIEW_ALIASES.get(key)


def classify_subject(description: str) -> str:
    text = description.lower()
    if any(word in text for word in ("car", "camaro", "vehicle", "truck", "wheelbase")):
        return "vehicle"
    if any(word in text for word in ("bust", "portrait", "head")):
        return "bust"
    if any(word in text for word in ("creature", "dragon", "monster", "animal")):
        return "creature"
    if any(word in text for word in ("character", "figurine", "warrior", "person")):
        return "character"
    return "generic"


def informative_view(category: str) -> str:
    """Prefer a view that shows depth. A straight-on front view hides a vehicle's length."""
    if category == "vehicle":
        return "three_quarter"
    if category in {"bust", "character", "creature"}:
        return "three_quarter"
    return "three_quarter"


def camera_for_view(view: str, *, synthesized: bool) -> dict[str, Any]:
    label = canonical_view(view) or view
    if label in PIXAL3D_AZIMUTHS:
        return {
            "view": label,
            "azimuth_deg": PIXAL3D_AZIMUTHS[label],
            "elevation_deg": PIXAL3D_ELEVATION,
            "fov_deg": PIXAL3D_RIG_FOV if synthesized else None,
            "convention": "pixal3d_orbit_z_up",
            "cardinal_slot": label,
            "frame": "object spans about 1/1.1 of a square frame",
        }
    return {
        "view": label,
        "azimuth_deg": 45.0 if label == "three_quarter" else None,
        "elevation_deg": 15.0 if label == "three_quarter" else None,
        "fov_deg": None,
        "convention": "informative_preview",
        "cardinal_slot": None,
        "frame": "not a Pixal3D cardinal slot",
    }


def reference_plan(quality_mode: str, description: str, supplied_labels: list[str] | None = None) -> dict[str, Any]:
    category = classify_subject(description)
    supplied = [canonical_view(label) or "unlabeled" for label in (supplied_labels or [])]
    informative = informative_view(category)
    benefits = category in BENEFITING_CATEGORIES
    if quality_mode == "quick":
        views = [informative]
        workflow = "single_view"
    elif quality_mode == "exceptional":
        views = list(CARDINAL_VIEWS)
        workflow = "native_multiview_when_available"
    elif benefits:
        views = list(CARDINAL_VIEWS)
        workflow = "native_multiview_when_available"
    else:
        views = [informative]
        workflow = "single_view"
    return {
        "quality_mode": quality_mode,
        "category": category,
        "benefits_from_multiview": benefits,
        "informative_view": informative,
        "requested_views": views,
        "supplied_views": supplied,
        "workflow": workflow,
        "avoid_straight_front_as_only_view": category == "vehicle",
        "approaches_to_compare": ["flux_master_then_edit", "flux_turnaround_sheet"],
        "neither_approach_assumed_superior": True,
    }


def infer_view_from_name(path: Path) -> str | None:
    stem = path.stem.lower().replace("-", "_").replace(" ", "_")
    for alias, label in VIEW_ALIASES.items():
        token = alias.replace("-", "_")
        if token in stem:
            return label
    return None


def register_reference_set(project: Path, images: list[dict[str, Any]]) -> dict[str, Any]:
    """Record every supplied or synthesized reference. Extra views are kept."""
    records = []
    needs_confirmation = []
    for item in images:
        path = Path(str(item["path"]))
        label = canonical_view(item.get("view_label")) or infer_view_from_name(path)
        origin = str(item.get("origin") or "supplied_unknown")
        synthesized = origin not in {"supplied_photograph", "supplied_unknown"}
        if label is None:
            needs_confirmation.append(str(path))
        records.append(
            {
                "path": str(path),
                "sha256": file_sha256(path) if path.is_file() else None,
                "view_label": label,
                "camera": camera_for_view(label, synthesized=synthesized) if label else None,
                "origin": origin,
                "factual_geometry": "supplied" if origin == "supplied_photograph" else "unverified_synthesis" if synthesized else "unknown",
                "synthesized_hidden_surfaces": synthesized,
            }
        )
    payload = {
        "images": records,
        "needs_confirmation": needs_confirmation,
        "discarded": [],
        "history": list(item.get("history") or [] for item in images),
    }
    # history collected above is a list of lists; flatten generation notes separately
    payload["history"] = [note for item in images for note in (item.get("history") or [])]
    dest = project / "reports" / "reference_set.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file():
        previous = json.loads(dest.read_text(encoding="utf-8"))
        payload["history"] = list(previous.get("history") or []) + payload["history"] + [
            {"event": "reference_set_updated", "count": len(records)}
        ]
    dest.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def _foreground_mask(path: Path) -> np.ndarray:
    image = Image.open(path).convert("RGB")
    array = np.asarray(image, dtype=np.float32) / 255.0
    border = np.concatenate([array[0, :], array[-1, :], array[:, 0], array[:, -1]], axis=0)
    background = np.median(border, axis=0)
    return np.linalg.norm(array - background, axis=2) > 0.12


def _foreground_ratio(path: Path) -> float:
    return float(np.mean(_foreground_mask(path)))


def _has_multipanel_split(mask: np.ndarray) -> bool:
    """Detect if an image contains >=2 separated panels (e.g. a 2x2 grid or stacked views)."""
    h, w = mask.shape
    for axis, size in ((0, w), (1, h)):
        # axis=0 checks columns (vertical split), axis=1 checks rows (horizontal split)
        proj = np.mean(mask, axis=axis) > 0.02
        bands = 0
        in_band = False
        band_len = 0
        gap_len = 0
        for active in proj:
            if active:
                if not in_band and (bands == 0 or gap_len >= max(4, int(size * 0.04))):
                    bands += 1
                    band_len = 1
                elif in_band:
                    band_len += 1
                in_band = True
                gap_len = 0
            else:
                if in_band and band_len < max(6, int(size * 0.08)):
                    bands = max(0, bands - 1)
                in_band = False
                gap_len += 1
        if bands >= 2:
            return True
    return False


def _mask_correlation(m1: np.ndarray, m2: np.ndarray) -> float:
    a = np.asarray(Image.fromarray((m1.astype(np.uint8) * 255)).resize((48, 48), Image.Resampling.BILINEAR), dtype=np.float32).ravel()
    b = np.asarray(Image.fromarray((m2.astype(np.uint8) * 255)).resize((48, 48), Image.Resampling.BILINEAR), dtype=np.float32).ravel()
    a -= a.mean()
    b -= b.mean()
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    return float(np.dot(a, b) / denom) if denom > 1e-6 else 0.0


def _bbox_aspect(mask: np.ndarray) -> float | None:
    ys, xs = np.where(mask)
    if len(ys) == 0:
        return None
    w = int(xs.max() - xs.min() + 1)
    h = int(ys.max() - ys.min() + 1)
    return w / max(h, 1)


def validate_reference_consistency(
    records: list[dict[str, Any]],
    *,
    category: str | None = None,
    critic: Callable[[list[dict[str, Any]]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Deterministic agreement check (scale, multipanel, view distinctness, aspect), plus optional critic."""
    ratios: list[float] = []
    masks_by_label: dict[str, np.ndarray] = {}
    issues: list[str] = []
    for record in records:
        path = Path(str(record.get("path") or ""))
        if not path.is_file():
            continue
        mask = _foreground_mask(path)
        ratios.append(float(np.mean(mask)))
        label = str(record.get("view_label") or "")
        if label:
            masks_by_label[label] = mask
        if _has_multipanel_split(mask):
            issues.append(f"Reference '{path.name}' ({label or 'unlabeled'}) appears to contain multiple separated panels/views.")
        if category == "vehicle" and label in {"left", "right"}:
            asp = _bbox_aspect(mask)
            if asp is not None and asp < 1.35:
                issues.append(f"Vehicle side view '{label}' is too narrow (aspect={asp:.2f} < 1.35); likely not a true side profile.")

    if len(ratios) >= 2 and max(ratios) - min(ratios) > 0.35:
        issues.append("Foreground scale differs sharply between views, which suggests inconsistent framing or proportions.")
    labels = [record.get("view_label") for record in records]
    if labels.count("front") > 1 or labels.count("back") > 1:
        issues.append("More than one image was labeled with the same cardinal view.")
    cardinal_misfile = [
        record.get("path")
        for record in records
        if record.get("view_label") == "three_quarter" and (record.get("camera") or {}).get("cardinal_slot")
    ]
    if cardinal_misfile:
        issues.append("A three-quarter image was assigned to a cardinal slot.")

    # Check that orthogonal cardinal views (front vs left/right) are actually distinct views.
    if "front" in masks_by_label:
        for side_lbl in ("left", "right"):
            if side_lbl in masks_by_label:
                corr = _mask_correlation(masks_by_label["front"], masks_by_label[side_lbl])
                if corr > 0.90:
                    issues.append(
                        f"Cardinal views 'front' and '{side_lbl}' are visually near-identical (corr={corr:.2f}); side rotation failed."
                    )

    critic_result = {"available": False, "status": "not_run"}
    if critic is not None:
        critic_result = critic(records)
    consistent = not issues and not (critic_result.get("available") and critic_result.get("inconsistent"))
    return {
        "consistent": consistent,
        "gate_passed": consistent,
        "deterministic_issues": issues,
        "foreground_ratios": [round(value, 3) for value in ratios],
        "critic": critic_result,
        "hidden_surfaces_verified": False,
        "note": "AI-generated hidden surfaces are not verified real-world geometry.",
    }


def assess_multiview_capability(
    object_info: dict[str, Any] | None,
    installed_unets: list[str] | None,
) -> dict[str, Any]:
    """Report node and checkpoint availability. Unknown inputs stay unavailable."""
    node_available = bool(object_info) and MULTIVIEW_NODE in object_info
    unet_available = bool(installed_unets) and MULTIVIEW_UNET in set(installed_unets)
    return {
        "node": MULTIVIEW_NODE,
        "node_available": node_available,
        "unet": MULTIVIEW_UNET,
        "unet_available": unet_available,
        "reused_assets": list(REUSED_ASSETS),
        "ready": bool(node_available and unet_available),
        "live_generation_verified": False,
        "resource_requirements": {
            "platform": "Windows",
            "gpu": "NVIDIA RTX 5080 16 GB",
            "peak_vram_gb": None,
            "peak_ram_gb": None,
            "note": "Peak memory is unmeasured until a workstation generation runs.",
        },
    }


def select_reconstruction_workflow(
    quality_mode: str,
    description: str,
    view_labels: list[str],
    capability: dict[str, Any],
) -> dict[str, Any]:
    plan = reference_plan(quality_mode, description, view_labels)
    cardinal = [label for label in view_labels if label in CARDINAL_VIEWS]
    if quality_mode == "quick" or not cardinal:
        return {
            "workflow": "single_view",
            "multiview_reconstruction": False,
            "reason": "Quick mode, or no cardinal views, uses one informative reference and the existing single-image reconstruction.",
            "plan": plan,
        }
    if capability.get("ready") and cardinal:
        return {
            "workflow": "native_pixal3d_multiview",
            "multiview_reconstruction": True,
            "node": MULTIVIEW_NODE,
            "unet": MULTIVIEW_UNET,
            "views": cardinal,
            "fov_deg": PIXAL3D_RIG_FOV,
            "reason": "Cardinal views are passed together to Pixal3DMultiViewConditioning. They are not concatenated into one image.",
            "plan": plan,
        }
    return {
        "workflow": "independent_single_view_candidates",
        "multiview_reconstruction": False,
        "reason": (
            "Native Pixal3D multi-view conditioning is not available. Independent single-view candidates "
            "can be evaluated against every reference. That evaluation is not multi-view geometry reconstruction."
        ),
        "plan": plan,
    }


def build_multiview_geometry_prompt(
    *,
    view_images: dict[str, str],
    seed: int,
    quality: str,
    generation_id: str,
    fov_deg: float = PIXAL3D_RIG_FOV,
    workflow_mode: str = "native",
    remove_background: bool = True,
) -> dict[str, dict]:
    """Build the native Pixal3D multi-view ComfyUI workflow with remeshing & optional upsampling."""
    from studio.generate import PRESETS, _reject_remote_nodes, normalize_quality

    views = {}
    for label, filename in view_images.items():
        canonical = canonical_view(label)
        if canonical not in CARDINAL_VIEWS:
            raise ValueError(f"'{label}' is not a Pixal3D cardinal view. Three-quarter images are not placed in front/left/back/right.")
        views[canonical] = filename
    if not views:
        raise ValueError("Pixal3D multi-view conditioning needs at least one cardinal view.")
    preset = PRESETS[normalize_quality(quality)]
    prompt: dict[str, dict] = {
        "2": {"class_type": "CLIPVisionLoader", "inputs": {"clip_name": "dino_v3_L_naf_fp32.safetensors"}},
        "3": {"class_type": "UNETLoader", "inputs": {"unet_name": MULTIVIEW_UNET, "weight_dtype": "default"}},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": "trellis_2_shape_vae_bf16.safetensors"}},
        "10": {"class_type": "EmptyTrellis2LatentStructure", "inputs": {"batch_size": 1}},
    }
    if remove_background:
        prompt["1"] = {"class_type": "LoadBackgroundRemovalModel", "inputs": {"bg_removal_name": "birefnet.safetensors"}}

    conditioning_inputs: dict[str, Any] = {"clip_vision_model": ["2", 0], "fov": float(fov_deg)}
    for index, label in enumerate(CARDINAL_VIEWS):
        if label not in views:
            continue
        load_id = str(130 + index)
        prompt[load_id] = {"class_type": "LoadImage", "inputs": {"image": views[label]}}
        if remove_background:
            bg_id = str(140 + index)
            crop_id = str(150 + index)
            prompt[bg_id] = {"class_type": "RemoveBackground", "inputs": {"bg_removal_model": ["1", 0], "image": [load_id, 0]}}
            prompt[crop_id] = {
                "class_type": "ImageCropToMask",
                "inputs": {
                    "images": [load_id, 0],
                    "masks": [bg_id, 0],
                    "width": preset["crop"],
                    "height": preset["crop"],
                    "pad_factor": 1.1,
                    "grow_mask": 0,
                    "background": "#000000",
                },
            }
            conditioning_inputs[label] = [crop_id, 0]
        else:
            conditioning_inputs[label] = [load_id, 0]

    prompt["8"] = {"class_type": MULTIVIEW_NODE, "inputs": conditioning_inputs}
    prompt["20"] = {"class_type": "CFGOverride", "inputs": {"model": ["3", 0], "cfg": 1.0, "start_percent": 0.667, "end_percent": 1.0}}
    prompt["21"] = {"class_type": "RescaleCFG", "inputs": {"model": ["20", 0], "multiplier": 0.7}}
    prompt["9"] = {"class_type": "ModelSamplingSD3", "inputs": {"model": ["21", 0], "shift": 5.0}}
    prompt["22"] = {"class_type": "CFGOverride", "inputs": {"model": ["3", 0], "cfg": 1.0, "start_percent": 0.769, "end_percent": 1.0}}
    prompt["23"] = {"class_type": "RescaleCFG", "inputs": {"model": ["22", 0], "multiplier": 0.5}}
    struct_model = ["9", 0]
    shape_model = ["23", 0]

    prompt["11"] = {
        "class_type": "KSampler",
        "inputs": {
            "model": struct_model,
            "seed": int(seed),
            "steps": preset["structure_steps"],
            "cfg": 7.5,
            "sampler_name": "euler",
            "scheduler": "normal",
            "positive": ["8", 0],
            "negative": ["8", 1],
            "latent_image": ["10", 0],
            "denoise": 1.0,
        },
    }
    prompt["12"] = {"class_type": "VaeDecodeStructureTrellis2", "inputs": {"samples": ["11", 0], "vae": ["4", 0], "resolution": "32"}}
    prompt["13"] = {"class_type": "Trellis2ShapeStage", "inputs": {"positive": ["8", 0], "negative": ["8", 1], "voxel": ["12", 0]}}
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
    prefix = f"studio/{generation_id}_multiview"
    if workflow_mode == "raw":
        prompt["16"] = {"class_type": "SaveGLB", "inputs": {"mesh": ["15", 0], "filename_prefix": prefix}}
    else:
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


def generate_multiview_references(
    project: Path,
    description: str,
    *,
    style: str = "neutral clay sculpture",
    approach: str = "master_then_edit",
    views: tuple[str, ...] = CARDINAL_VIEWS,
    quality: str = "balanced",
    seed: int = 1,
    base_url: str = "http://127.0.0.1:8188",
    cancel_event: Any = None,
    on_submitted: Any = None,
) -> dict[str, Any]:
    """Generate a multi-angle reference set via FLUX master-then-edit or turnaround sheet splitting."""
    import uuid
    from studio.image_gen import edit_reference_image, generate_reference_image

    target_views = [v for v in views if canonical_view(v) in CARDINAL_VIEWS] or ["front", "left"]
    records: list[dict[str, Any]] = []
    view_paths: dict[str, Path] = {}

    if approach == "turnaround_sheet":
        sheet_meta = generate_reference_image(
            project,
            f"Orthographic 4-view turnaround sheet ({', '.join(target_views)}) side-by-side in equal panels of {description}",
            style=style,
            seed=seed,
            quality=quality,
            base_url=base_url,
            on_submitted=on_submitted,
            view_label=target_views[0],
        )
        sheet = Image.open(sheet_meta["image"]).convert("RGB")
        n = len(target_views)
        pw = sheet.width // max(n, 1)
        out_dir = project / "references" / "generated" / f"turnaround_{uuid.uuid4().hex[:8]}"
        out_dir.mkdir(parents=True, exist_ok=True)
        for i, label in enumerate(target_views):
            crop = sheet.crop((i * pw, 0, (i + 1) * pw if i < n - 1 else sheet.width, sheet.height))
            side = max(crop.width, crop.height)
            sq = Image.new("RGB", (side, side), crop.getpixel((0, 0)))
            sq.paste(crop, ((side - crop.width) // 2, (side - crop.height) // 2))
            vp = out_dir / f"{label}.png"
            sq.save(vp, format="PNG")
            view_paths[label] = vp
            records.append({"path": str(vp), "view_label": label, "origin": "flux_turnaround_sheet", "history": [sheet_meta["ref_id"]]})
    else:
        master_label = target_views[0]
        master = generate_reference_image(
            project,
            description,
            style=style,
            seed=seed,
            quality=quality,
            base_url=base_url,
            on_submitted=on_submitted,
            view_label=master_label,
        )
        master_path = Path(master["image"])
        view_paths[master_label] = master_path
        records.append({"path": str(master_path), "view_label": master_label, "origin": "flux_master", "history": [master["ref_id"]]})
        for idx, label in enumerate(target_views[1:], start=1):
            if cancel_event is not None and cancel_event.is_set():
                raise RuntimeError("Reference generation cancelled.")
            edited = edit_reference_image(
                project,
                master_path,
                f"Rotate the exact same object to a clean {label} orthographic view on a solid neutral gray background, matching scale and proportions.",
                seed=seed + idx,
                quality=quality,
                base_url=base_url,
                on_submitted=on_submitted,
            )
            ep = Path(edited["image"])
            view_paths[label] = ep
            records.append({"path": str(ep), "view_label": label, "origin": "flux_master_then_edit", "history": [master["ref_id"], edited["ref_id"]]})

    reg = register_reference_set(project, records)
    consistency = validate_reference_consistency(reg["images"], category=classify_subject(description))
    limitation = None
    if not consistency["consistent"]:
        limitation = (
            "Multi-view reference consistency gate failed ("
            + "; ".join(consistency["deterministic_issues"][:3])
            + "). Falling back to single informative reference."
        )
    return {
        "approach": approach,
        "views": {k: str(v) for k, v in view_paths.items()},
        "reference_set": reg,
        "consistency": consistency,
        "gate_passed": consistency["consistent"],
        "limitation": limitation,
    }


def generate_multiview_mesh(
    project_name: str,
    view_paths: dict[str, Path],
    *,
    quality: str = "balanced",
    height_mm: float = 180.0,
    dimension_axis: str = "height",
    seed: int = 1,
    fov_deg: float = PIXAL3D_RIG_FOV,
    workflow_mode: str = "native",
    base_url: str = "http://127.0.0.1:8188",
    timeout: float = 1800.0,
    cancel_event: Any = None,
    on_submitted: Any = None,
    publish: bool = True,
) -> dict[str, Any]:
    """Execute native Pixal3D multi-view reconstruction in ComfyUI and run validation/preparation."""
    import time
    import uuid
    from studio.comfy_client import ComfyClient, ensure_comfy_running, execution_timings, output_files
    from studio.generate import _create_generative_project, _exists, _require_nodes, normalize_quality
    from studio.meshops import import_and_prepare
    from studio.paths import ensure_project_dirs, resolve_project
    from studio.resources import ResourceMonitor

    quality = normalize_quality(quality)
    project = resolve_project(project_name) if _exists(project_name) else _create_generative_project(project_name)
    ensure_project_dirs(project)
    generation_id = time.strftime("%Y%m%dT%H%M%S") + "-mv-" + uuid.uuid4().hex[:6]
    folder = project / "generations" / generation_id
    folder.mkdir(parents=True, exist_ok=True)

    client = ComfyClient(base_url)
    ensure_comfy_running(base_url)
    uploaded: dict[str, str] = {}
    for label, vpath in view_paths.items():
        p = Path(vpath)
        if p.is_file():
            uploaded[label] = client.upload_image(p)

    prompt = build_multiview_geometry_prompt(
        view_images=uploaded,
        seed=seed,
        quality=quality,
        generation_id=generation_id,
        fov_deg=fov_deg,
        workflow_mode=workflow_mode,
    )
    _require_nodes(client, prompt)
    (folder / "workflow.json").write_text(json.dumps(prompt, indent=2), encoding="utf-8")

    with ResourceMonitor() as mon:
        started = time.perf_counter()
        pid = client.submit(prompt)
        if on_submitted is not None:
            on_submitted(pid)
        entry = client.wait(pid, timeout=timeout)
        elapsed_s = round(time.perf_counter() - started, 2)

    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("Multi-view generation cancelled.")
    files = [item for item in output_files(entry) if str(item.get("filename", "")).lower().endswith(".glb")]
    if not files:
        raise RuntimeError(f"Multi-view prompt {pid} finished without a GLB output.")
    glb_path = folder / "original.glb"
    client.download_output(files[-1], glb_path)
    timings = execution_timings(entry)

    mesh_res = None
    if publish:
        mesh_res = import_and_prepare(
            glb_path,
            project,
            height_mm=height_mm,
            y_up_to_z_up=True,
            generation_id=generation_id,
            dimension_axis=dimension_axis,
            cancel_event=cancel_event,
        )
    return {
        "generation_id": generation_id,
        "prompt_id": pid,
        "model": "pixal3d_multiview",
        "quality": quality,
        "seed": seed,
        "views": {k: str(v) for k, v in view_paths.items()},
        "glb": str(glb_path),
        "elapsed_s": elapsed_s,
        "server_execution_ms": timings.get("server_execution_ms"),
        "resources": mon.summary(),
        "mesh": mesh_res,
        "readiness": ((mesh_res or {}).get("assessment") or {}).get("readiness") if mesh_res else "RAW",
    }


def dimensional_acceptance(spec: dict[str, float] | None, measured: dict[str, float] | None) -> dict[str, Any]:
    """Known overall dimensions are independent criteria. Length-only scaling is not accuracy."""
    if not spec:
        return {
            "status": "not_available",
            "accurate": False,
            "reason": "No verified overall dimensions were supplied. None were invented.",
        }
    required = {key: float(value) for key, value in spec.items() if key in {"length", "width", "height", "wheelbase"} and value}
    if not measured:
        return {"status": "unmeasured", "accurate": False, "required_mm": required, "reason": "The mesh was not measured against the supplied specification."}
    compared = {}
    missing = []
    for key, expected in required.items():
        actual = measured.get(key)
        if actual is None:
            missing.append(key)
            continue
        compared[key] = {"expected_mm": expected, "measured_mm": float(actual), "error_mm": round(float(actual) - expected, 2)}
    only_length = set(compared) == {"length"} and len(required) > 1
    within = all(abs(item["error_mm"]) <= max(1.0, 0.03 * item["expected_mm"]) for item in compared.values())
    accurate = bool(compared) and not missing and not only_length and within
    return {
        "status": "compared",
        "accurate": accurate,
        "required_mm": required,
        "compared": compared,
        "missing_measurements": missing,
        "length_only_scale": only_length,
        "reason": "Matching overall length alone does not establish an accurate reconstruction." if only_length or missing else "Compared with the supplied specification.",
    }


def regeneration_budget(max_attempts: int = 2) -> dict[str, int]:
    return {"max_attempts_per_view": max_attempts, "preserved_original": True}


BENCHMARK_CASES = (
    {"id": "camaro_1967", "category": "vehicle", "known_dimensions_mm": None},
    {"id": "fantasy_creature", "category": "creature", "known_dimensions_mm": None},
    {"id": "character_bust", "category": "bust", "known_dimensions_mm": None},
)
BENCHMARK_CONDITIONS = ("single_front", "single_three_quarter", "native_multiview")


def benchmark_template() -> dict[str, Any]:
    """Comparison slots for the workstation. Nothing here is a completed live run."""
    cases = {}
    for case in BENCHMARK_CASES:
        cases[case["id"]] = {
            "category": case["category"],
            "known_dimensions_mm": case["known_dimensions_mm"],
            "dimensions_invented": False,
            "conditions": {
                name: {
                    "status": "not_executed",
                    "live_generation_verified": False,
                    "metrics": {
                        "proportional_accuracy": None,
                        "feature_completeness": None,
                        "observed_view_fidelity": None,
                        "hidden_surface_plausibility": None,
                        "visual_preference": None,
                        "repair_fidelity": None,
                        "printability": None,
                        "runtime_s": None,
                        "peak_vram_gb": None,
                        "peak_ram_gb": None,
                    },
                }
                for name in BENCHMARK_CONDITIONS
            },
        }
    return {
        "schema_version": "1.0",
        "platform": "Windows RTX 5080",
        "live_generation_verified": False,
        "cases": cases,
    }
