"""Unified design intent, intelligent modeling routing, and revision classification."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
import re
from typing import Any

QUALITY_MODES = {
    "quick": {
        "cad_quality": "draft",
        "gen_quality": "draft",
        "ref_candidates": 1,
        "gen_candidates": 1,
        "description": "Fast exploration with one candidate and essential validation.",
    },
    "standard": {
        "cad_quality": "balanced",
        "gen_quality": "balanced",
        "ref_candidates": 2,
        "gen_candidates": 3,
        "description": "Balanced everyday quality with intelligent candidate selection.",
    },
    "exceptional": {
        "cad_quality": "final",
        "gen_quality": "final",
        "ref_candidates": 3,
        "gen_candidates": 6,
        "description": "Highest practical detail, multi-candidate exploration, and final validation.",
    },
}

FUNCTIONAL_KEYWORDS = (
    "mount", "bracket", "enclosure", "case", "housing", "holder", "stand",
    "organizer", "tray", "clip", "hook", "adapter", "spacer", "gear", "hinge",
    "thread", "screw", "bolt", "nut", "clamp", "dovetail", "replacement",
    "box", "lid", "vent", "pcb", "socket", "cradle", "clevis", "swivel",
)
ARTISTIC_KEYWORDS = (
    "figurine", "dragon", "creature", "monster", "character", "bust", "statue",
    "sculpture", "animal", "wolf", "knight", "gargoyle", "organic", "fantasy",
    "miniature", "collectible", "mask", "warrior", "phoenix",
    "car", "camaro", "vehicle", "truck", "aircraft", "airplane", "scale model",
)
VEHICLE_KEYWORDS = ("car", "camaro", "vehicle", "truck", "aircraft", "airplane", "scale model", "1:24", "1:18", "1:12")
HYBRID_KEYWORDS = (
    "themed", "with a base", "display base", "hexagonal base", "removable base",
    "sculpted holder", "decorative enclosure", "socket interface", "precision base",
    "controller stand", "headphone stand",
)
MESH_MOD_KEYWORDS = (
    "resize", "rescale", "taller", "shorter", "wider", "rotate", "flatten",
    "re-repair", "repair", "reorient",
)


def _has_kw(text: str, keywords: tuple[str, ...]) -> bool:
    return any(re.search(r"\b" + re.escape(kw) + r"\b", text) for kw in keywords)


def scale_ratio_to_mm(real_dimension_mm: float, ratio_denominator: float) -> float:
    """Convert a real-world object dimension and scale ratio (e.g. 24 for 1:24) into mm."""
    if real_dimension_mm <= 0 or ratio_denominator <= 0:
        raise ValueError("Real dimension and scale ratio denominator must be positive.")
    return round(float(real_dimension_mm) / float(ratio_denominator), 2)


@dataclass
class DesignRequest:
    project_name: str
    description: str
    quality_mode: str = "standard"
    size_mm: float = 180.0
    dimension_axis: str = "height"
    quality: str | None = None
    model: str = "trellis2"
    seed: int = 1
    style: str = "neutral clay sculpture"
    references: list[str] = field(default_factory=list)
    material: str = "pla"
    nozzle_mm: float = 0.4
    slice_after: bool = False

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class DesignBrief:
    description: str
    intended_use: str = ""
    functional_requirements: list[str] = field(default_factory=list)
    artistic_requirements: list[str] = field(default_factory=list)
    references: list[str] = field(default_factory=list)
    required_dimensions_mm: dict[str, float] = field(default_factory=dict)
    optional_dimensions_mm: dict[str, float] = field(default_factory=dict)
    fit_critical_measurements: dict[str, float] = field(default_factory=dict)
    material: str = "pla"
    nozzle_mm: float = 0.4
    quality_mode: str = "standard"
    priorities: list[str] = field(default_factory=list)
    revision_instructions: str = ""

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def quality_mode_config(mode: str) -> dict[str, Any]:
    key = mode.lower().strip()
    if key not in QUALITY_MODES:
        raise ValueError(f"Quality mode must be one of: {', '.join(QUALITY_MODES)}.")
    return dict(QUALITY_MODES[key])


def route_design(brief: DesignBrief, *, project_dir: Path | None = None) -> dict[str, Any]:
    """Select the modeling method from intent, references, and existing project state."""
    text = f"{brief.description} {brief.intended_use} {brief.revision_instructions}".lower()
    has_ref = bool(brief.references)
    has_cad = bool(project_dir and (project_dir / "src" / "design.py").is_file())
    stl_dir = (project_dir / "exports" / "stl") if project_dir else None
    has_mesh = bool(stl_dir and stl_dir.is_dir() and any(stl_dir.glob("*.stl")))

    is_functional = bool(brief.functional_requirements or brief.fit_critical_measurements) or _has_kw(
        text, FUNCTIONAL_KEYWORDS
    )
    is_artistic = bool(brief.artistic_requirements) or _has_kw(text, ARTISTIC_KEYWORDS)
    is_vehicle = _has_kw(text, VEHICLE_KEYWORDS)
    is_hybrid_cue = _has_kw(text, HYBRID_KEYWORDS)
    is_mesh_mod = _has_kw(text, MESH_MOD_KEYWORDS) and (has_mesh or "existing" in text)
    default_axis = "length" if is_vehicle else "height"

    if is_mesh_mod and not has_cad:
        return {
            "method": "mesh_modification",
            "backend": "meshops",
            "reason": "Requested deterministic modification of an existing mesh without regenerating geometry.",
            "requires_neural_inference": False,
            "default_dimension_axis": default_axis,
        }

    if (is_functional and is_artistic and not is_vehicle) or (is_hybrid_cue and is_artistic):
        return {
            "method": "hybrid",
            "backend": "trellis2+build123d",
            "reason": "Design combines organic artistic geometry with exact functional/fit interfaces.",
            "requires_neural_inference": not has_mesh,
            "default_dimension_axis": default_axis,
        }

    # Functional parts (including functional vehicle brackets) route to parametric CAD, NOT Pixal3D/TRELLIS.2.
    if is_functional and (not is_artistic or is_vehicle):
        return {
            "method": "parametric_cad",
            "backend": "build123d",
            "reason": (
                "Functional part with dimensional/interface requirements; using editable parametric CAD"
                + (" guided by reference." if has_ref else ".")
            ),
            "requires_neural_inference": False,
            "default_dimension_axis": default_axis,
        }

    if has_ref:
        return {
            "method": "generative_image_to_3d",
            "backend": "trellis2",
            "reason": "Artistic/organic design with reference image; routing to TRELLIS.2 image-to-3D (Pixal3D also supported).",
            "requires_neural_inference": True,
            "default_dimension_axis": default_axis,
        }

    if is_artistic or not is_functional:
        return {
            "method": "generative_text_to_3d",
            "backend": "flux2_klein+trellis2",
            "reason": "Artistic design from text description; routing to local FLUX.2 Klein 4B + TRELLIS.2.",
            "requires_neural_inference": True,
            "default_dimension_axis": default_axis,
        }

    return {
        "method": "parametric_cad",
        "backend": "build123d",
        "reason": "Defaulting to editable parametric CAD.",
        "requires_neural_inference": False,
        "default_dimension_axis": default_axis,
    }


def classify_revision(instruction: str, *, project_type: str = "cad") -> dict[str, Any]:
    """Classify a conversational revision to apply the least disruptive reliable change."""
    text = instruction.lower()
    if _has_kw(text, ("nozzle", "support", "supports", "orientation", "infill", "material", "pla", "petg", "abs", "slice", "filament")):
        return {
            "kind": "manufacturing_change",
            "scope": "manufacturing_only",
            "reruns_neural_inference": False,
            "reason": "Manufacturing/slicing setting change; existing geometry is preserved.",
        }
    if project_type == "hybrid" and _has_kw(text, ("base", "hole", "pin", "slot", "mount", "clearance", "cradle", "wider")):
        return {
            "kind": "parametric_change",
            "scope": "cad_interface_only",
            "reruns_neural_inference": False,
            "reason": "Hybrid CAD interface revision; artistic mesh is preserved unchanged.",
        }
    if project_type in {"generative", "mesh"} and _has_kw(
        text, ("expression", "armor", "wings", "pose", "style", "horn", "horns", "face", "tail", "wheels")
    ):
        return {
            "kind": "artistic_change",
            "scope": "artistic_reference_edit",
            "reruns_neural_inference": True,
            "reason": "Artistic geometry/feature change; requires reference image edit and 3D regeneration.",
        }
    if _has_kw(text, ("resize", "height", "taller", "shorter", "scale", "rotate", "flatten base")):
        return {
            "kind": "deterministic_mesh_change" if project_type in {"generative", "mesh"} else "parametric_change",
            "scope": "dimensions_or_pose",
            "reruns_neural_inference": False,
            "reason": "Deterministic scale/pose/parameter change; neural inference is not rerun.",
        }
    return {
        "kind": "parametric_change" if project_type == "cad" else "deterministic_mesh_change",
        "scope": "local_parameters",
        "reruns_neural_inference": False,
        "reason": "Modifying local parameters while preserving unrelated features.",
    }
