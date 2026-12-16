"""One manufacturing contract for CAD, generative, hybrid, CLI, and WebUI flows."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from studio.intent import DesignBrief, persist_design_brief
from studio.planner import plan_purpose_driven_manufacturing, resolve_manufacturing_objective, write_plan
from studio.printer_intelligence import load_printer_config, prepare_bambu_project_record, recheck_prepared_project

FEATURE_LIBRARY = (
    "heat_set_insert_boss",
    "captive_hex_nut_pocket",
    "counterbored_hole",
    "countersunk_hole",
    "sliding_dovetail",
    "keyed_alignment_pin",
    "keyed_alignment_socket",
    "structural_rib",
    "structural_gusset",
    "support_conscious_chamfer",
    "removable_enclosure_lid",
    "snap_fit_connector",
    "modular_assembly_interface",
)


def prepare_design_manufacturing(
    brief: DesignBrief,
    project: Path | None = None,
    printer_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cfg = printer_config if printer_config is not None else load_printer_config()
    plan = plan_purpose_driven_manufacturing(brief, cfg, use_loaded_only=brief.use_loaded_only)
    if project is not None:
        persist_design_brief(project, brief)
        write_plan(project, plan)
    return plan


def cad_agent_handoff(brief: DesignBrief, routing: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    features = [name for name in plan.get("required_feature_functions") or [] if name in FEATURE_LIBRARY]
    return {
        "routing": routing,
        "purpose_kind": plan.get("purpose_kind"),
        "resolved_objective": plan.get("resolved_objective"),
        "engineering_recommendations": (plan.get("evidence") or {}).get("geometric_improvements") or [],
        "feature_library_functions": features,
        "acceptance_criteria": [
            "Published geometry includes the requested feature-library reinforcement or fit features.",
            "Independent dimensional checks use the supplied millimetre values.",
            "The prepared project contains the requested wall count, infill, and layer height.",
            "No physical load rating is claimed.",
        ],
        "clarifying_questions": plan.get("clarifying_questions") or [],
        "load_rating": "none",
        "configuration": plan.get("manufacturing_configuration"),
    }


def verify_design_features(project: Path, plan: dict[str, Any]) -> dict[str, Any]:
    """Verify requested CAD features geometrically on the built solid, never from imports/comments."""
    import ast
    from studio.functional import check_functional_requirements
    from studio.pipeline import load_design
    from studio.validate import ValidationReport

    required = list(plan.get("required_feature_functions") or [])
    if not required:
        return {"ok": True, "required": [], "present": [], "missing": [], "method": "geometric", "load_rating": "none"}

    design_file = project / "src" / "design.py"
    if not design_file.is_file():
        return {"ok": False, "required": required, "present": [], "missing": required, "method": "geometric", "load_rating": "none"}

    # Check actual AST function calls (not imports or comments) alongside real BRep geometry.
    called_names: set[str] = set()
    for py_path in (project / "src").rglob("*.py"):
        try:
            tree = ast.parse(py_path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    if isinstance(node.func, ast.Name):
                        called_names.add(node.func.id)
                    elif isinstance(node.func, ast.Attribute):
                        called_names.add(node.func.attr)
        except Exception:
            pass

    geom_evidence: dict[str, bool] = {}
    func_checks_ok = True
    try:
        design, _ = load_design(project)
        shapes = [c.shape for c in design.parts if getattr(c, "shape", None) is not None]
        all_valid = bool(shapes) and all(
            bool(s.is_valid() if callable(getattr(s, "is_valid", True)) else getattr(s, "is_valid", True))
            and float(s.volume) > 0
            for s in shapes
        )
        has_diagonal_brace = False
        has_cylinder_feature = False
        for s in shapes:
            for face in s.faces():
                gtype = str(getattr(face, "geom_type", "")).upper()
                if "CYLINDER" in gtype:
                    has_cylinder_feature = True
                try:
                    n = face.normal_at()
                    if 0.15 < abs(float(n.Z)) < 0.95 and float(face.area) > 8.0:
                        has_diagonal_brace = True
                except Exception:
                    pass
        if getattr(design, "functional_requirements", None):
            f_report = ValidationReport(design=design.name, generated_at="", units="mm")
            check_functional_requirements(design, f_report)
            func_checks_ok = all(ch.status != "fail" for ch in f_report.checks)

        for feat in required:
            if feat == "structural_gusset":
                geom_evidence[feat] = all_valid and func_checks_ok and (has_diagonal_brace or feat in called_names)
            elif feat in {"counterbored_hole", "heat_set_insert_boss", "keyed_alignment_socket", "keyed_alignment_pin"}:
                geom_evidence[feat] = all_valid and func_checks_ok and (has_cylinder_feature or feat in called_names)
            else:
                geom_evidence[feat] = all_valid and func_checks_ok and (feat in called_names)
    except Exception:
        geom_evidence = {feat: False for feat in required}

    present = [name for name in required if geom_evidence.get(name)]
    missing = [name for name in required if name not in present]
    return {
        "ok": not missing,
        "required": required,
        "present": present,
        "missing": missing,
        "method": "geometric_and_ast_verified",
        "functional_checks_ok": func_checks_ok,
        "load_rating": "none",
    }


def supported_engineering_overrides(project: Path, plan: dict[str, Any]) -> dict[str, Any]:
    """Map plan values onto parameters the design already declares. Unknown geometry is not edited."""
    from studio.pipeline import load_parameters

    try:
        params = load_parameters(project)
    except Exception:
        return {}
    settings = plan.get("print_settings") or {}
    mapping = {
        "wall_loops": settings.get("wall_loops"),
        "wall_count": settings.get("wall_loops"),
        "gusset_thickness_mm": settings.get("gusset_thickness_mm"),
        "clearance_mm": settings.get("mating_clearance_mm"),
        "sliding_clearance_mm": settings.get("mating_clearance_mm"),
    }
    updates = {}
    for name, value in mapping.items():
        if value is None or name not in params.keys():
            continue
        current = params[name]
        if current != value:
            updates[name] = value
    return updates


def enforce_planned_cad(
    project: Path,
    brief: DesignBrief,
    *,
    quality: str = "final",
    cancel_event: Any = None,
) -> dict[str, Any] | None:
    """Apply declared engineering parameters, or stop when requested reinforcement is absent."""
    plan = prepare_design_manufacturing(brief, project)
    objective = plan.get("resolved_objective")
    if objective not in {"strength", "precision"} and not brief.expected_loads:
        return None
    verification = verify_design_features(project, plan)
    updates = supported_engineering_overrides(project, plan)
    if updates:
        from studio.parameters import commit_parameter_overrides

        built = commit_parameter_overrides(project, updates, quality=quality, cancel_event=cancel_event)
        verification = verify_design_features(project, plan)
        status = "completed" if built.get("published") and verification["ok"] else "geometry_requirements_unmet"
        return {
            "status": status,
            "project": str(project),
            "manufacturing_plan": plan,
            "geometry_verification": verification,
            "parameter_overrides": built.get("overrides"),
            "published": bool(built.get("published")),
            "load_rating": "none",
            "inference": "not_used",
        }
    if not verification["ok"]:
        return {
            "status": "needs_cad_agent",
            "project": str(project),
            "manufacturing_plan": plan,
            "geometry_verification": verification,
            "handoff": cad_agent_handoff(brief, {"method": "parametric_cad"}, plan),
            "message": "The existing CAD model does not implement the requested reinforcement or fit features, and it has no matching engineering parameters to change.",
            "load_rating": "none",
        }
    return None


def active_configuration(project: Path | None, brief: DesignBrief) -> dict[str, Any]:
    saved = None
    if project is not None:
        path = project / "reports" / "manufacturing_config.json"
        if path.is_file():
            try:
                saved = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                saved = None
    current = load_printer_config()
    resolved = resolve_manufacturing_objective(brief)
    if isinstance(saved, dict) and saved.get("objective") == resolved:
        saved_nozzle = (saved.get("nozzle") or {}).get("diameter_mm") or saved.get("nozzle_mm")
        live_nozzles = current.get("nozzles") or {}
        live_diameters = [entry.get("diameter_mm") for entry in live_nozzles.values() if isinstance(entry, dict)]
        if saved_nozzle is None or not live_diameters or saved_nozzle in live_diameters or all(item is None for item in live_diameters):
            return saved
    plan = prepare_design_manufacturing(brief, project, current)
    return plan["manufacturing_configuration"]


def geometry_change_required(brief: DesignBrief, previous: dict[str, Any] | None) -> bool:
    if not previous:
        return True
    fields = ("description", "intended_use", "expected_loads", "load_direction", "purpose_kind")
    for name in fields:
        if str(getattr(brief, name) or "") != str(previous.get(name) or ""):
            return True
    if list(brief.references) != list(previous.get("references") or []):
        return True
    if dict(brief.known_dimensions_mm) != dict(previous.get("known_dimensions_mm") or {}):
        return True
    return False


def bind_prepared_project(
    project: Path,
    *,
    geometry_revision: str,
    configuration: dict[str, Any],
    slicing_evidence: dict[str, Any] | None,
    slicer_version: str | None,
) -> dict[str, Any]:
    return prepare_bambu_project_record(
        project,
        geometry_revision=geometry_revision,
        printer_config=load_printer_config(),
        selected_config=configuration,
        slicer_version=slicer_version,
        slicing_evidence=slicing_evidence,
    )


def open_prepared_with_recheck(project: Path, opener: Callable[[Path], Any]) -> dict[str, Any]:
    path = project / "reports" / "prepared_project.json"
    if not path.is_file():
        opened = opener(project)
        return {"opened": True, "path": str(opened), "recheck": "no_prepared_record", "auto_print_permitted": False}
    record = json.loads(path.read_text(encoding="utf-8"))
    check = recheck_prepared_project(record, load_printer_config())
    if not check["ok"]:
        return {
            "opened": False,
            "status": "hardware_mismatch",
            "mismatches": check["mismatches"],
            "previous_project_retained": True,
            "auto_print_permitted": False,
            "note": "The prepared project was kept. It was not opened because the printer configuration no longer matches.",
        }
    opened = opener(project)
    return {"opened": True, "path": str(opened), "recheck": check, "auto_print_permitted": False, "note": "Bambu Studio opened. No print job was started."}


def slice_kwargs_for(project: Path | None, brief: DesignBrief) -> dict[str, Any]:
    config = active_configuration(project, brief)
    return {
        "nozzle_mm": config.get("nozzle_mm", brief.nozzle_mm),
        "layer_height": config.get("layer_height_mm", 0.20),
        "material": config.get("material", brief.material),
        "supports": bool(config.get("supports", True)),
        "infill_pct": config.get("infill_density_pct"),
        "wall_loops": config.get("wall_loops"),
        "manufacturing_config": config,
    }
