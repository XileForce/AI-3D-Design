"""Unified design intent, intelligent modeling routing, and revision classification."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
import re
import time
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
    fit_critical_measurements: dict[str, float] = field(default_factory=dict)
    functional_requirements: list[str] = field(default_factory=list)
    slice_after: bool = True
    manufacturing_objective: str = "automatic"
    manufacturing_objectives: str = ""
    intended_use: str = ""
    purpose_kind: str = "auto"
    expected_loads: str = ""
    load_direction: str = ""
    operating_temp_c: float | None = None
    outdoor_exposure: bool = False
    impact_resistance: str = "standard"
    required_flexibility: str = "rigid"
    dimensional_accuracy: str = "standard"
    surface_appearance: str = "standard"
    expected_lifespan: str = "medium"
    material_preferences: list[str] = field(default_factory=list)
    color_preferences: list[str] = field(default_factory=list)
    time_constraint_hours: float | None = None
    material_limit_grams: float | None = None
    estimated_filament_grams: float | None = None
    use_loaded_only: bool = False
    hardware_changes_acceptable: bool = False
    reference_views: list[dict[str, Any]] = field(default_factory=list)
    known_dimensions_mm: dict[str, float] = field(default_factory=dict)
    support_policy: str | None = None
    manufacturing_effort: str = "standard"
    manufacturing_engine: str = ""
    print_quantity: int = 1
    requested_part_count: int | None = None
    expected_production_quantity: int | None = None
    expected_repeat_jobs: int | None = None
    fill_plate: bool = False
    filament_cost_per_kg: float | None = None
    preparation_urgency: str = "balanced"

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class DesignBrief:
    description: str
    intended_use: str = ""
    functional_requirements: list[str] = field(default_factory=list)
    artistic_requirements: list[str] = field(default_factory=list)
    references: list[str] = field(default_factory=list)
    requested_size_mm: float | None = None
    dimension_axis: str = "height"
    required_dimensions_mm: dict[str, float] = field(default_factory=dict)
    optional_dimensions_mm: dict[str, float] = field(default_factory=dict)
    fit_critical_measurements: dict[str, float] = field(default_factory=dict)
    material: str = "pla"
    nozzle_mm: float = 0.4
    quality_mode: str = "standard"
    priorities: list[str] = field(default_factory=list)
    revision_instructions: str = ""
    # Purpose-driven design & manufacturing fields
    purpose_kind: str = "auto"  # functional | decorative | precision | hybrid | auto
    expected_loads: str = ""
    load_direction: str = ""
    operating_temp_c: float | None = None
    outdoor_exposure: bool = False
    impact_resistance: str = "standard"  # low | standard | high
    required_flexibility: str = "rigid"  # rigid | semi_flexible | flexible
    dimensional_accuracy: str = "standard"  # standard | tight | precision
    surface_appearance: str = "standard"  # functional | smooth | high_detail
    expected_lifespan: str = "medium"  # short | medium | long
    material_preferences: list[str] = field(default_factory=list)
    time_constraint_hours: float | None = None
    material_limit_grams: float | None = None
    estimated_filament_grams: float | None = None
    manufacturing_objective: str = "automatic"
    color_preferences: list[str] = field(default_factory=list)
    use_loaded_only: bool = False
    hardware_changes_acceptable: bool = False
    reference_views: list[dict[str, Any]] = field(default_factory=list)
    known_dimensions_mm: dict[str, float] = field(default_factory=dict)
    support_policy: str = "automatic"
    manufacturing_effort: str = "standard"
    manufacturing_engine: str = ""
    print_quantity: int = 1
    requested_part_count: int | None = None
    expected_production_quantity: int | None = None
    expected_repeat_jobs: int | None = None
    fill_plate: bool = False
    filament_cost_per_kg: float | None = None
    preparation_urgency: str = "balanced"

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def brief_from_request(request: DesignRequest) -> DesignBrief:
    """Copy every intended-use field from a request into the canonical brief.

    Natural-language hour and gram limits fill the structured constraints only
    when the request did not already set them.
    """
    from studio.slicer import parse_manufacturing_objectives

    parsed = parse_manufacturing_objectives(request.manufacturing_objectives or "")
    hard = parsed.get("hard_constraints") or {}
    hours = request.time_constraint_hours
    if hours is None and hard.get("max_hours") is not None:
        hours = float(hard["max_hours"])
    grams = request.material_limit_grams
    if grams is None and hard.get("max_grams") is not None:
        grams = float(hard["max_grams"])
    known = {str(k): float(v) for k, v in (request.known_dimensions_mm or {}).items()}
    combined_text = f"{request.description} {request.intended_use} {request.manufacturing_objectives}"
    qty_info = interpret_quantity_intent(
        combined_text,
        print_quantity=request.print_quantity,
        requested_part_count=request.requested_part_count,
        expected_production_quantity=request.expected_production_quantity,
        expected_repeat_jobs=request.expected_repeat_jobs,
        fill_plate=request.fill_plate,
    )
    return DesignBrief(
        description=request.description,
        intended_use=request.intended_use,
        references=list(request.references),
        requested_size_mm=request.size_mm,
        dimension_axis=request.dimension_axis,
        fit_critical_measurements=dict(request.fit_critical_measurements),
        functional_requirements=list(request.functional_requirements),
        required_dimensions_mm=dict(known),
        material=request.material,
        nozzle_mm=request.nozzle_mm,
        quality_mode=request.quality_mode,
        purpose_kind=request.purpose_kind,
        expected_loads=request.expected_loads,
        load_direction=request.load_direction,
        operating_temp_c=request.operating_temp_c,
        outdoor_exposure=bool(request.outdoor_exposure),
        impact_resistance=request.impact_resistance,
        required_flexibility=request.required_flexibility,
        dimensional_accuracy=request.dimensional_accuracy,
        surface_appearance=request.surface_appearance,
        expected_lifespan=request.expected_lifespan,
        material_preferences=list(request.material_preferences),
        color_preferences=list(request.color_preferences),
        time_constraint_hours=hours,
        material_limit_grams=grams,
        estimated_filament_grams=request.estimated_filament_grams,
        manufacturing_objective=request.manufacturing_objective,
        use_loaded_only=bool(request.use_loaded_only),
        hardware_changes_acceptable=bool(request.hardware_changes_acceptable),
        reference_views=list(request.reference_views),
        known_dimensions_mm=known,
        support_policy=normalize_support_policy(request.support_policy, f"{request.description} {request.manufacturing_objectives}"),
        manufacturing_effort=normalize_manufacturing_effort(request.manufacturing_effort, f"{request.description} {request.manufacturing_objectives}"),
        manufacturing_engine=normalize_manufacturing_engine(request.manufacturing_engine, f"{request.description} {request.manufacturing_objectives}"),
        print_quantity=qty_info["print_quantity"],
        requested_part_count=qty_info["requested_part_count"],
        expected_production_quantity=qty_info["expected_production_quantity"],
        expected_repeat_jobs=qty_info["expected_repeat_jobs"],
        fill_plate=qty_info["fill_plate"],
        filament_cost_per_kg=request.filament_cost_per_kg,
        preparation_urgency=normalize_preparation_urgency(request.preparation_urgency, combined_text),
    )


VALID_SUPPORT_POLICIES = (
    "automatic",
    "prefer_support_free",
    "strict_support_free",
    "dedicated_support_material",
)


def normalize_support_policy(policy: str | None = None, text: str = "") -> str:
    """Resolve canonical support policy from explicit field or natural-language requirements."""
    raw = str(policy or "").strip().lower()
    if raw in VALID_SUPPORT_POLICIES:
        return raw
    low = (text or "").lower()
    if any(kw in low for kw in ("minimize supports", "minimal supports", "prefer support-free", "prefer support free", "prefer no supports", "support-free if possible", "prefer_support_free")):
        return "prefer_support_free"
    if any(
        kw in low
        for kw in (
            "no supports",
            "no support",
            "without supports",
            "without support",
            "support-free",
            "support free",
            "strict_support_free",
        )
    ):
        return "strict_support_free"
    if any(kw in low for kw in ("dedicated support", "soluble support", "support interface", "breakaway support", "dedicated_support_material")):
        return "dedicated_support_material"
    return raw if raw in VALID_SUPPORT_POLICIES else "automatic"


def design_brief_path(project: Path) -> Path:
    return project / "reports" / "design_brief.json"


def load_persisted_brief(project: Path) -> dict[str, Any] | None:
    path = design_brief_path(project)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def persist_design_brief(project: Path, brief: DesignBrief) -> Path:
    """Write the complete brief. The previous brief stays in a history folder."""
    path = design_brief_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        history = path.parent / "design_brief_history"
        history.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%dT%H%M%S")
        (history / f"{stamp}.json").write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    path.write_text(json.dumps(brief.as_dict(), indent=2), encoding="utf-8")
    return path


def infer_purpose_kind(brief: DesignBrief) -> str:
    """Infer functional vs decorative vs precision vs hybrid from the brief."""
    explicit = str(brief.purpose_kind or "auto").strip().lower()
    if explicit in {"functional", "decorative", "precision", "hybrid"}:
        return explicit
    text = f"{brief.description} {brief.intended_use}".lower()
    if any(w in text for w in ("tolerance", "clearance", "fit", "mating", "bearing", "shaft", "gear", "dovetail", "enclosure", "pcb")):
        return "precision"
    if _has_kw(text, HYBRID_KEYWORDS):
        return "hybrid"
    if _has_kw(text, ARTISTIC_KEYWORDS) and not _has_kw(text, FUNCTIONAL_KEYWORDS):
        return "decorative"
    if _has_kw(text, FUNCTIONAL_KEYWORDS):
        return "functional"
    return "functional" if brief.functional_requirements else "decorative"


def assess_brief_questions(brief: DesignBrief) -> list[str]:
    """Return only missing questions that materially change geometry or material."""
    questions: list[str] = []
    kind = infer_purpose_kind(brief)
    text = f"{brief.description} {brief.intended_use}".lower()
    if kind in {"functional", "precision"}:
        if not brief.fit_critical_measurements and not brief.required_dimensions_mm:
            if any(w in text for w in ("mount", "bracket", "enclosure", "stand", "holder", "insert", "clamp")):
                questions.append("What are the fit-critical mounting or mating dimensions (in mm)?")
        if any(w in text for w in ("load", "heavy", "shelf", "hang", "bracket")) and not brief.expected_loads:
            questions.append("What expected load and load direction will this part carry?")
        if any(w in text for w in ("outdoor", "sun", "car", "engine", "hot", "heat")) and brief.operating_temp_c is None:
            questions.append("What is the maximum operating temperature (C) or outdoor exposure?")
    return questions


MANUFACTURING_OBJECTIVES = (
    "automatic",
    "strength",
    "visual_quality",
    "precision",
    "balanced",
    "fastest",
    "minimum_material",
)

_OBJECTIVE_ALIASES = {
    "maximum_practical_strength": "strength",
    "maximum_visual_quality": "visual_quality",
    "dimensional_precision": "precision",
    "fastest_acceptable": "fastest",
    "minimum_material_consumption": "minimum_material",
    "min_material": "minimum_material",
}


def normalize_manufacturing_effort(value: str | None = None, text: str = "") -> str:
    """A phrase in the request wins over the default standard effort."""
    low = (text or "").lower()
    if "exceptional manufacturing" in low:
        return "exceptional"
    if "quick manufacturing" in low:
        return "quick"
    raw = str(value or "").strip().lower()
    if raw in {"automatic", "auto", "quick", "standard", "exceptional"}:
        return "automatic" if raw == "auto" else raw
    return "standard"


def normalize_manufacturing_engine(value: str | None = None, text: str = "") -> str:
    raw = str(value or "").strip().lower().replace("-", "_")
    if raw in {"hybrid", "ahm", "adaptive_hybrid", "adaptive_hybrid_manufacturing"}:
        return "hybrid"
    if raw in {"apms", "adaptive", "adaptive_pareto"}:
        return "apms"
    if raw in {"track6c", "6c", "legacy", "baseline"}:
        return "track6c"
    low = (text or "").lower()
    if "adaptive hybrid" in low or "hybrid manufacturing" in low:
        return "hybrid"
    if "adaptive pareto" in low or "adaptive manufacturing" in low:
        return "apms"
    if not raw:
        return ""
    return "track6c"


VALID_PREPARATION_URGENCIES = ("immediate", "balanced", "background")

_WORD_NUMBERS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "twelve": 12, "fifteen": 15, "twenty": 20, "twenty-five": 25,
    "fifty": 50, "hundred": 100,
}


def normalize_preparation_urgency(value: str | None = None, text: str = "") -> str:
    raw = str(value or "").strip().lower()
    if raw in VALID_PREPARATION_URGENCIES and raw != "balanced":
        return raw
    low = (text or "").lower()
    if any(tok in low for tok in ("immediately", "right away", "asap", "urgent", "quick prep")):
        return "immediate"
    if any(tok in low for tok in ("background", "overnight", "take your time", "no rush", "thorough")):
        return "background"
    return raw if raw in VALID_PREPARATION_URGENCIES else "balanced"


def interpret_quantity_intent(
    text: str = "",
    *,
    print_quantity: int | None = None,
    requested_part_count: int | None = None,
    expected_production_quantity: int | None = None,
    expected_repeat_jobs: int | None = None,
    fill_plate: bool = False,
) -> dict[str, Any]:
    """Interpret requested part count, repeat production quantity, and fill-plate intent."""
    low = (text or "").lower()
    fill = bool(fill_plate) or any(tok in low for tok in ("fill the plate", "fill plate", "as many as possible"))

    parsed_qty: int | None = None
    m = re.search(r"\b(\d+)\s+(?:identical\s+)?(?:copies|parts|clips|brackets|pieces|units|prints)\b", low)
    if not m:
        m = re.search(r"\bprint\s+(\d+)\s+(?:copies|times|of)\b", low)
    if not m:
        m = re.search(r"\b(?:need|make|design)\s+(?:me\s+)?(\d+)\b", low)
    if m:
        parsed_qty = max(1, int(m.group(1)))
    else:
        for word, val in _WORD_NUMBERS.items():
            if re.search(rf"\b{re.escape(word)}\s+(?:identical\s+)?(?:copies|parts|clips|brackets|pieces|units|prints)\b", low):
                parsed_qty = val
                break

    repeat_hint = any(tok in low for tok in ("repeatedly", "repeat", "small-scale production", "small scale production", "batch production", "production run"))

    req_parts = requested_part_count
    exp_prod = expected_production_quantity
    exp_rep = expected_repeat_jobs
    eff_qty = int(print_quantity or 1)
    if eff_qty <= 1 and parsed_qty is not None and parsed_qty > 1:
        eff_qty = parsed_qty
    if req_parts is None and parsed_qty is not None and "copies" not in low and "repeat" not in low:
        req_parts = parsed_qty
    if exp_prod is None:
        exp_prod = max(eff_qty, int(req_parts or 1))
    if exp_rep is None and repeat_hint and exp_prod <= 1:
        exp_prod = 10
        eff_qty = 10
    if exp_rep is None:
        exp_rep = max(1, int(exp_prod))

    return {
        "print_quantity": max(1, int(eff_qty)),
        "requested_part_count": int(req_parts) if req_parts is not None else None,
        "expected_production_quantity": max(1, int(exp_prod)),
        "expected_repeat_jobs": max(1, int(exp_rep)),
        "fill_plate": fill,
    }


def normalize_manufacturing_objective(value: str | None) -> str:
    key = (value or "automatic").strip().lower().replace("-", "_").replace(" ", "_")
    key = _OBJECTIVE_ALIASES.get(key, key)
    if key not in MANUFACTURING_OBJECTIVES:
        allowed = ", ".join(MANUFACTURING_OBJECTIVES)
        raise ValueError(f"Manufacturing objective must be one of: {allowed}.")
    return key


def manufacturing_objective_preferences(objective: str | None) -> list[str]:
    """Soft slicer preferences for an independent manufacturing objective."""
    key = normalize_manufacturing_objective(objective)
    return {
        "strength": ["strength"],
        "visual_quality": ["preserve_visible_surfaces", "maximize_detail"],
        "precision": ["preserve_visible_surfaces"],
        "fastest": ["fastest"],
        "minimum_material": ["min_supports"],
    }.get(key, [])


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

    if has_cad and not is_artistic:
        return {
            "method": "parametric_cad",
            "backend": "build123d",
            "reason": "Existing parametric CAD project (src/design.py present); routing to build123d.",
            "requires_neural_inference": False,
            "default_dimension_axis": default_axis,
        }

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


_COMPONENT_NOUNS = (
    "base", "wings", "wing", "wheels", "wheel", "tail", "horn", "horns",
    "head", "face", "arm", "arms", "leg", "legs", "handle", "bracket",
    "flange", "tab", "slot", "hole", "holes", "rim", "grille", "spoiler",
    "roof", "hood", "door", "doors", "fins", "fin", "ears", "ear",
)


def parse_revision_instruction(
    instruction: str,
    *,
    current_dims: dict[str, float] | None = None,
    default_axis: str = "height",
    project_type: str = "cad",
) -> dict[str, Any]:
    """Parse a natural-language revision instruction into structured semantics.

    Distinguishes absolute dimensions, relative deltas, percentage/ratio scaling,
    component-specific CAD edits, localized artistic edits, and ambiguous requests.
    """
    text = instruction.strip()
    low = text.lower()
    cls = classify_revision(text, project_type=project_type)

    # Detect component-specific or localized artistic cues first so we never
    # treat "make the wings shorter" or "make only the base wider" as whole-object scaling.
    mentioned_components = [c for c in _COMPONENT_NOUNS if re.search(r"\b" + re.escape(c) + r"\b", low)]
    is_localized = bool(mentioned_components) or bool(re.search(r"\bonly\s+the\b", low))

    if cls["kind"] == "manufacturing_change":
        return {
            "classification": cls,
            "mode": "manufacturing",
            "is_whole_object_scale": False,
            "needs_clarification": False,
            "valid": True,
            "interpretation": f"Manufacturing-only revision: {text}",
        }

    if is_localized:
        comp = mentioned_components[0] if mentioned_components else "component"
        if project_type == "cad" or (project_type == "hybrid" and comp in {"base", "bracket", "flange", "tab", "slot", "hole", "holes", "handle"}):
            return {
                "classification": {
                    "kind": "parametric_change",
                    "scope": "component_only",
                    "reruns_neural_inference": False,
                    "reason": f"Component-level CAD revision targeting '{comp}'.",
                },
                "mode": "component_parametric",
                "component": comp,
                "is_whole_object_scale": False,
                "needs_clarification": False,
                "valid": True,
                "interpretation": f"Modify only '{comp}' ({text}); preserve all other components.",
            }
        return {
            "classification": {
                "kind": "artistic_change",
                "scope": "artistic_localized",
                "reruns_neural_inference": True,
                "reason": f"Localized artistic revision targeting '{comp}'.",
            },
            "mode": "artistic_localized",
            "component": comp,
            "is_whole_object_scale": False,
            "needs_clarification": False,
            "valid": True,
            "interpretation": f"Localized artistic revision to '{comp}' ({text}); do not rescale whole model.",
        }

    # Determine physical axis
    axis = default_axis
    if re.search(r"\b(long|length|longer|shorter\s+front\s+to\s+back)\b", low):
        axis = "length"
    elif re.search(r"\b(wide|width|wider|narrower)\b", low):
        axis = "width"
    elif re.search(r"\b(tall|height|taller|shorter)\b", low):
        axis = "height" if default_axis != "length" or "height" in low or "tall" in low else default_axis

    dims = current_dims or {}
    current_val: float | None = None
    if axis == "length":
        if "x" in dims and "y" in dims:
            current_val = float(max(dims["x"], dims["y"]))
        elif "length" in dims:
            current_val = float(dims["length"])
    elif axis == "width":
        if "x" in dims and "y" in dims:
            current_val = float(min(dims["x"], dims["y"]))
        elif "width" in dims:
            current_val = float(dims["width"])
    else:
        if "z" in dims:
            current_val = float(dims["z"])
        elif "actual_height_mm" in dims:
            current_val = float(dims["actual_height_mm"])
        elif "height" in dims:
            current_val = float(dims["height"])

    def _validate_target(target: float | None) -> tuple[bool, str | None]:
        if target is None:
            return True, None
        if target < 5.0 or target > 350.0:
            return False, f"Resulting {axis} ({target:.2f} mm) is outside the Bambu H2D printable range (5.0 - 350.0 mm)."
        return True, None

    # 1. Percentage scaling: "10% larger", "increase by 15%", "20% smaller"
    m_pct = re.search(r"(\d+(?:\.\d+)?)\s*%", low)
    if m_pct:
        pct = float(m_pct.group(1))
        if re.search(r"\b(smaller|reduce|decrease|shrink|less|shorter|narrower)\b", low):
            factor = max(0.01, 1.0 - pct / 100.0)
            verb = f"Scale down by {pct:.1f}% (x{factor:.3f})"
        else:
            factor = 1.0 + pct / 100.0
            verb = f"Scale up by {pct:.1f}% (x{factor:.3f})"
        target = round(current_val * factor, 2) if current_val is not None else None
        ok, err = _validate_target(target)
        return {
            "classification": cls,
            "mode": "scale_factor",
            "axis": axis,
            "factor": round(factor, 4),
            "current_mm": current_val,
            "target_mm": target,
            "is_whole_object_scale": True,
            "needs_clarification": False,
            "valid": ok,
            "validation_error": err,
            "interpretation": f"{verb}; preserve proportions." + (f" ({axis}: {current_val:.1f} mm -> {target:.1f} mm)" if target else ""),
        }

    # 2. Ratio phrases: "half as large", "twice as large", "double the size"
    if re.search(r"\b(half\s+as\s+(large|big)|half\s+the\s+size)\b", low):
        factor = 0.5
        target = round(current_val * factor, 2) if current_val is not None else None
        ok, err = _validate_target(target)
        return {
            "classification": cls,
            "mode": "scale_factor",
            "axis": axis,
            "factor": factor,
            "current_mm": current_val,
            "target_mm": target,
            "is_whole_object_scale": True,
            "needs_clarification": False,
            "valid": ok,
            "validation_error": err,
            "interpretation": "Uniform scale x0.50 (half size); preserve proportions." + (f" ({axis}: {current_val:.1f} mm -> {target:.1f} mm)" if target else ""),
        }
    if re.search(r"\b(twice\s+as\s+(large|big)|double\s+the\s+size)\b", low):
        factor = 2.0
        target = round(current_val * factor, 2) if current_val is not None else None
        ok, err = _validate_target(target)
        return {
            "classification": cls,
            "mode": "scale_factor",
            "axis": axis,
            "factor": factor,
            "current_mm": current_val,
            "target_mm": target,
            "is_whole_object_scale": True,
            "needs_clarification": False,
            "valid": ok,
            "validation_error": err,
            "interpretation": "Uniform scale x2.00 (double size); preserve proportions." + (f" ({axis}: {current_val:.1f} mm -> {target:.1f} mm)" if target else ""),
        }

    # 3. Relative delta in mm: "20 mm longer", "reduce its height by 10 mm", "add 15 mm to length"
    m_mm = re.search(r"(\d+(?:\.\d+)?)\s*mm\b", low)
    is_increase = bool(re.search(r"\b(longer|taller|wider|larger|bigger|increase|add|extend|grow|more)\b", low))
    is_decrease = bool(re.search(r"\b(shorter|narrower|smaller|reduce|decrease|subtract|shrink|less)\b", low))
    if m_mm and (is_increase or is_decrease):
        delta = float(m_mm.group(1)) * (-1.0 if is_decrease else 1.0)
        if current_val is None:
            return {
                "classification": cls,
                "mode": "relative_delta",
                "axis": axis,
                "delta_mm": delta,
                "current_mm": None,
                "target_mm": None,
                "is_whole_object_scale": True,
                "needs_clarification": True,
                "valid": False,
                "clarification_question": f"Current {axis} is unknown; please specify the target {axis} in mm.",
                "interpretation": f"Relative {axis} change ({delta:+.1f} mm), but current {axis} is unknown.",
            }
        target = round(current_val + delta, 2)
        ok, err = _validate_target(target)
        direction = "Increase" if delta >= 0 else "Decrease"
        return {
            "classification": cls,
            "mode": "relative_delta",
            "axis": axis,
            "delta_mm": delta,
            "current_mm": current_val,
            "target_mm": target,
            "is_whole_object_scale": True,
            "needs_clarification": False,
            "valid": ok,
            "validation_error": err,
            "interpretation": f"{direction} overall {axis} from {current_val:.1f} mm to {target:.1f} mm; preserve proportions.",
        }

    # 4. Absolute dimension in mm: "Make it 200 mm long", "Set height to 120 mm"
    if m_mm:
        target = float(m_mm.group(1))
        ok, err = _validate_target(target)
        return {
            "classification": cls,
            "mode": "absolute",
            "axis": axis,
            "current_mm": current_val,
            "target_mm": target,
            "is_whole_object_scale": True,
            "needs_clarification": False,
            "valid": ok,
            "validation_error": err,
            "interpretation": f"Set overall {axis} to {target:.1f} mm; preserve proportions.",
        }

    # 5. Ambiguous size request without number/unit
    if re.search(r"\b(bigger|smaller|larger|longer|shorter|taller|wider|resize|rescale|scale)\b", low):
        return {
            "classification": cls,
            "mode": "ambiguous",
            "axis": axis,
            "is_whole_object_scale": False,
            "needs_clarification": True,
            "valid": False,
            "clarification_question": "By how many millimeters or what percentage should the size change?",
            "interpretation": f"Ambiguous size revision ('{text}'); exact mm or % needed.",
        }

    return {
        "classification": cls,
        "mode": "unparsed",
        "is_whole_object_scale": False,
        "needs_clarification": False,
        "valid": True,
        "interpretation": f"Revision requires Cursor CAD/design agent ({cls['reason']}).",
    }
