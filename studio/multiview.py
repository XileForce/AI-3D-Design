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
        origin = str(item.get("origin") or "supplied_photograph")
        synthesized = origin != "supplied_photograph"
        if label is None:
            needs_confirmation.append(str(path))
        records.append(
            {
                "path": str(path),
                "sha256": file_sha256(path) if path.is_file() else None,
                "view_label": label,
                "camera": camera_for_view(label, synthesized=synthesized) if label else None,
                "origin": origin,
                "factual_geometry": "supplied" if origin == "supplied_photograph" else "unverified_synthesis",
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


def _foreground_ratio(path: Path) -> float:
    image = Image.open(path).convert("RGB")
    array = np.asarray(image, dtype=np.float32) / 255.0
    border = np.concatenate([array[0, :], array[-1, :], array[:, 0], array[:, -1]], axis=0)
    background = np.median(border, axis=0)
    mask = np.linalg.norm(array - background, axis=2) > 0.12
    return float(np.mean(mask))


def validate_reference_consistency(
    records: list[dict[str, Any]],
    *,
    critic: Callable[[list[dict[str, Any]]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Deterministic agreement check, plus the visual critic when one is supplied."""
    ratios = []
    for record in records:
        path = Path(str(record.get("path") or ""))
        if path.is_file():
            ratios.append(_foreground_ratio(path))
    issues: list[str] = []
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
    critic_result = {"available": False, "status": "not_run"}
    if critic is not None:
        critic_result = critic(records)
    return {
        "consistent": not issues and not (critic_result.get("available") and critic_result.get("inconsistent")),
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
) -> dict[str, dict]:
    """Build the native multi-view graph. This does not execute it."""
    from studio.generate import PRESETS, normalize_quality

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
    conditioning_inputs: dict[str, Any] = {"clip_vision_model": ["2", 0], "fov": float(fov_deg)}
    for index, label in enumerate(CARDINAL_VIEWS):
        if label not in views:
            continue
        node_id = str(30 + index)
        prompt[node_id] = {"class_type": "LoadImage", "inputs": {"image": views[label]}}
        conditioning_inputs[label] = [node_id, 0]
    prompt["8"] = {"class_type": MULTIVIEW_NODE, "inputs": conditioning_inputs}
    prompt["9"] = {"class_type": "ModelSamplingSD3", "inputs": {"model": ["3", 0], "shift": 5.0}}
    prompt["11"] = {
        "class_type": "KSampler",
        "inputs": {
            "model": ["9", 0],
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
    }
    prompt["15"] = {"class_type": "VaeDecodeShapeTrellis", "inputs": {"samples": ["14", 0], "vae": ["4", 0]}}
    prompt["16"] = {"class_type": "SaveGLB", "inputs": {"mesh": ["15", 0], "filename_prefix": f"studio/{generation_id}_multiview"}}
    return prompt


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
