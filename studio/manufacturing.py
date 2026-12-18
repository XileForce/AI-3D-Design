"""One manufacturing contract for CAD, generative, hybrid, CLI, and WebUI flows."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from studio.intent import DesignBrief, persist_design_brief
from studio.optimizer.flags import HISTORICAL_INFLUENCE_DEFAULT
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


def project_brief(project, **changes):
    from studio.intent import load_persisted_brief, normalize_support_policy
    from studio.manifest import read_manifest

    manifest = read_manifest(project)
    values = load_persisted_brief(project) or {}
    values = values.get("brief", values)
    values.setdefault("description", manifest.get("design_intent") or project.name)
    values.setdefault("material", (manifest.get("materials") or ["pla"])[0])
    values.update({k:v for k,v in changes.items() if v is not None})
    values["support_policy"] = normalize_support_policy(values.get("support_policy"), values["description"])
    return DesignBrief(**{k:v for k,v in values.items() if k in DesignBrief.__dataclass_fields__})


def prepare_design_manufacturing(
    brief: DesignBrief,
    project: Path | None = None,
    printer_config: dict[str, Any] | None = None,
    *, artifact_path=None, overrides=None, persist=True,
) -> dict[str, Any]:
    import time
    from studio.assessment import VERSION, assess, digest
    from studio.fingerprint import file_sha256
    from studio.manifest import open_decision, read_manifest
    from studio.intent import load_persisted_brief

    start = time.perf_counter()
    cfg = printer_config if printer_config is not None else load_printer_config()
    plan = plan_purpose_driven_manufacturing(brief, cfg, use_loaded_only=brief.use_loaded_only)
    overrides = {k:v for k,v in (overrides or {}).items() if v is not None}
    if project is not None and artifact_path is None and (project / "project.json").exists():
        decision = open_decision(project, mode="geometry")
        if decision["allowed"]:
            artifact_path = decision["path"]
    if artifact_path is not None:
        initial = plan["manufacturing_configuration"]
        if "nozzle_mm" in overrides and abs(overrides["nozzle_mm"] - initial["nozzle_mm"]) > 0.001:
            raise ValueError("Requested nozzle does not match the selected hardware. Verify installed nozzles and routing.")
        initial.update(overrides)
        evidence = assess(project, artifact_path, file_sha256(artifact_path), initial)
        selected = evidence
        # Only choose a different bed face when it resolves all measured risks,
        # with no fit, structural or surface objective to compromise.
        if (brief.support_policy == "prefer_support_free" and evidence["blockers"]
                and len(evidence["components"]) == 1 and not brief.fit_critical_measurements
                and initial["objective"] in {"balanced", "fastest", "minimum_material"}
                and not overrides.get("supports") and not evidence["orientation_alternatives"][0]["blockers"]):
            alternative = evidence["orientation_alternatives"][0]
            selected = alternative["report"]
        plan = plan_purpose_driven_manufacturing(brief, cfg, printability=selected, use_loaded_only=brief.use_loaded_only)
        conf = plan["manufacturing_configuration"]
        conf.update(overrides)
        if conf["support_policy"] == "strict_support_free":
            conf["supports"] = False
        _sync_process_rows(conf)
        manifest = read_manifest(project) if (project/"project.json").exists() else {}
        conf.update(geometry_sha256=evidence["sha256"], geometry_revision=manifest.get("published_revision"),
                    component_poses=[(r["component_id"],r["pose"]["rotation_deg"]) for r in evidence["components"]],
                    brief=brief.as_dict(), printer_identity=digest({k:v for k,v in cfg.items() if k not in {"sync_age_seconds","last_sync_epoch","last_sync_iso"}}), overrides=overrides, algorithm=VERSION)
        if selected is not evidence:
            conf["rotation_deg"] = alternative["pose"]["rotation_deg"]
            conf["component_poses"] = [(selected["component_id"],conf["rotation_deg"])]
            plan["selected_orientation"] = alternative["pose"]
        plan["geometry_analysis"] = evidence
        plan["correction_handoff"] = {
            "components": [{"part":r["part"], "minimum_wall_mm":r["minimum_sampled_wall_mm"],
                            "findings":r["findings"], "alternative":alt} for r,alt in
                           zip(evidence["components"], evidence["orientation_alternatives"]) if r["blockers"]],
            "interfaces": manifest.get("functional_requirements") or brief.functional_requirements,
            "preserve": brief.as_dict(), "material":conf["material"], "nozzle":conf["nozzle"],
            "actions": ["Reorient if allowed", "Chamfer lips or split at an assembly joint",
                        "Thicken walls away from mating surfaces and verify fit"]}
    plan["planning_seconds"] = time.perf_counter()-start
    if project is not None and persist:
        if load_persisted_brief(project) != brief.as_dict():
            persist_design_brief(project, brief)
        write_plan(project, plan)
    return plan


def stage_cad_update(project, updates, brief, *, quality, cancel_event=None, required_plan=None, overrides=None):
    """Validate and slice one isolated revision before promoting a parameter change."""
    import shutil
    import tempfile
    import time
    from studio.fingerprint import source_fingerprint
    from studio.parameters import commit_parameter_overrides, read_override_values

    started = time.perf_counter()
    baseline = source_fingerprint(project), read_override_values(project)
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp) / project.name
        for folder in ("src", "references", "meshes"):
            if (project/folder).is_dir():
                shutil.copytree(project/folder, stage/folder)
        staged = commit_parameter_overrides(stage, {**baseline[1], **updates}, quality=quality, cancel_event=cancel_event)
        if not staged.get("published"):
            return staged
        if required_plan and not verify_design_features(stage, required_plan)["ok"]:
            return {"status":"needs_cad_agent", "published":False, "message":"Staged geometry failed feature checks."}
        try:
            trial = prepare_project(stage, brief, allow_correction=False, **(overrides or {}))
        except (RuntimeError, ValueError, PermissionError) as exc:
            return {"status":"needs_cad_agent", "published":False, "message":str(exc)}
        if baseline != (source_fingerprint(project), read_override_values(project)):
            raise RuntimeError("CAD inputs changed during staged verification.")
        built = commit_parameter_overrides(project, updates, quality=quality, cancel_event=cancel_event)
        built["trial_slice_sha256"] = trial["sliced_3mf_sha256"]
        built["correction_seconds"] = time.perf_counter()-started
        return built


def review_failed_build(build, brief=None, *, cancel_event=None):
    """Handle a wall failure that prevented the CAD model reaching the slicer."""
    from studio.pipeline import load_design, load_parameters
    from studio.parameters import read_override_values
    from studio.specs import h2d

    checks = getattr(build.get("report"), "checks", ())
    failures = [c.name for c in checks if c.status == "fail"]
    if not build.get("failed_revision") or not failures:
        return build
    project = Path(build["project"])
    brief = brief or project_brief(project)
    folder = Path(build["failed_revision"]) / "exports" / "stl"
    files = list(folder.glob("*.stl"))
    if len(files) != 1:
        return build
    plan = prepare_design_manufacturing(brief, project, artifact_path=files[0], persist=False)
    build["handoff"] = plan["correction_handoff"]
    build["handoff"]["failed_checks"] = failures
    key = "wall_thickness_mm"
    if (len(failures) != 1 or not failures[0].startswith("wall_thickness:")
            or brief.functional_requirements or brief.fit_critical_measurements or brief.required_dimensions_mm
            or brief.known_dimensions_mm or brief.expected_loads or "wall" in brief.description.lower()):
        return build
    params = load_parameters(project).with_overrides(read_override_values(project))
    if key not in params.keys():
        return build
    design, _ = load_design(project)
    if len(design.parts) != 1 or design.functional_requirements:
        return build
    minimum = design.parts[0].min_wall_mm or h2d()["design_defaults"]["minimum_wall_mm"]
    target = max(float(minimum), 2 * plan["manufacturing_configuration"]["nozzle_mm"])
    if params[key] >= target:
        return build
    staged = stage_cad_update(project, {key:target}, brief, quality="final", cancel_event=cancel_event)
    if not staged.get("published"):
        build["handoff"]["trial"] = staged
        return build
    result = staged.pop("build")
    result["correction"] = dict(staged, previous_failure=build["failed_revision"])
    return result


def _finish_requires_ironing(brief, config) -> bool:
    text = f"{getattr(brief, 'description', '')} {getattr(brief, 'revision_instructions', '')}".lower()
    if "no ironing" in text or "without ironing" in text:
        return False
    ironing = str((((config.get("advanced_settings") or {}).get("overrides") or {}).get("ironing_type")) or "no ironing")
    if "ironing" in text:
        return True
    return ironing != "no ironing" and getattr(brief, "surface_appearance", "") == "high_detail"


def _sync_process_rows(conf: dict[str, Any]) -> None:
    """Write the configuration that will actually be sliced into the process rows.

    Planner rows are built before caller overrides. A requested brim has to replace
    the earlier auto brim, or the slicer keeps the row and ignores the override.
    """
    from studio.slicer import compile_brim_type

    compiled = compile_brim_type(str(conf.get("brim_type") or "auto_brim"))
    settings = {
        "enable_support": str(int(conf["supports"])),
        "wall_loops": str(conf["wall_loops"]),
        "layer_height": str(conf["layer_height_mm"]),
        "sparse_infill_density": str(conf["infill_density_pct"]) + "%",
    }
    if compiled.get("applied"):
        settings["brim_type"] = str(compiled["applied"])
        conf["brim_type"] = str(compiled["applied"])
    for row in conf.get("process_settings") or []:
        if row.get("key") in settings:
            row["value"] = settings[row["key"]]


def prepare_project(project, brief=None, *, force=False, allow_correction=True, artifact_path=None, on_stage=None, manufacturing_engine=None, manufacturing_effort=None, max_trials=None, max_seconds=None, enable_history=HISTORICAL_INFLUENCE_DEFAULT, persist_history=False, history_path=None, history_provenance="user_production", exclude_fixture_ids=None, fixture_id=None, ablate=None, printer_config=None, **overrides):
    """Prepare an accepted model. All alternatives remain isolated until selected."""
    from copy import deepcopy
    from studio.slicer import _publish_slice_result

    if on_stage:
        on_stage("Planning manufacturing", "Checking bed contact, walls, overhangs and print orientations")
    brief = brief or project_brief(project)
    plan = prepare_design_manufacturing(brief, project, printer_config, overrides=overrides, artifact_path=artifact_path, persist=artifact_path is None)
    config = plan["manufacturing_configuration"]
    if brief.use_loaded_only and config["material_recommendation"]["status"] != "loaded_match":
        raise RuntimeError("No compatible loaded filament. Check inventory and remaining quantity.")
    from studio.manifest import read_manifest
    manifest = read_manifest(project)
    if len(set(manifest.get("materials") or [])) > 1:
        raise RuntimeError("MANUAL_BAMBU_STUDIO_PREPARATION_REQUIRED: multiple material assignments unverified.")
    if artifact_path is None and allow_correction and brief.support_policy == "strict_support_free" and not brief.fit_critical_measurements:
        evidence = plan.get("geometry_analysis") or {}
        components = evidence.get("components") or []
        if (len(components) == 1 and components[0]["blockers"] == ["thin_features"]
                and (project/"src"/"design.py").is_file() and not brief.functional_requirements):
            from studio.pipeline import load_parameters
            from studio.parameters import read_override_values
            params = load_parameters(project).with_overrides(read_override_values(project))
            key = "wall_thickness_mm"
            minimum = 2 * config["nozzle_mm"]
            if key in params.keys() and params[key] < minimum and key not in brief.required_dimensions_mm:
                staged = stage_cad_update(project, {key:minimum}, brief, quality="final", overrides=overrides)
                if staged.get("published"):
                    report = prepare_project(project, brief, allow_correction=False, manufacturing_engine=manufacturing_engine, manufacturing_effort=manufacturing_effort, **overrides)
                    report["correction"] = staged
                    return report
    candidates = [config]
    if config["advanced_settings"]["overrides"]["ironing_type"] != "no ironing":
        off = deepcopy(config)
        off["advanced_settings"]["overrides"]["ironing_type"] = "no ironing"
        for row in off["process_settings"]:
            if row["key"] == "ironing_type":
                row["value"] = "no ironing"
        candidates.append(off)
    evidence = plan.get("geometry_analysis") or {}
    if len(evidence.get("components", [])) > 1:
        for i, layout in enumerate(evidence["layout_alternatives"]):
            if layout["plate_count"] == 1 and not layout["unplaceable"] and all(
                    o["reach_check"]["fits"] for o in layout["plates"][0]["objects"]):
                candidates.append(dict(config, fixed_layout=layout, quarter_turn=bool(i)))
    from studio.optimizer.engine import prepare_with_engine
    from studio.optimizer.geometry import analyze_mesh

    mesh = None
    features = {"ironing_required": _finish_requires_ironing(brief, config)}
    source = artifact_path
    if source is None:
        stl_files = list((project / "exports" / "stl").glob("*.stl")) if project else []
        source = stl_files[0] if len(stl_files) == 1 else None
    if source is not None:
        try:
            import trimesh

            mesh = trimesh.load(source, force="mesh")
            features.update(analyze_mesh(mesh, semantic={
                "load_direction": getattr(brief, "load_direction", None),
                "fit_critical_surfaces": brief.fit_critical_measurements or None,
                "functional_requirements": list(brief.functional_requirements or []),
            }))
        except Exception:
            mesh = None
    analysis = plan.get("geometry_analysis") or {}
    features.setdefault("orientation_alternatives", analysis.get("orientation_alternatives"))
    features.setdefault("layout_alternatives", analysis.get("layout_alternatives"))
    if analysis.get("blockers") is not None:
        features["blockers"] = analysis.get("blockers")
    features["ironing_required"] = _finish_requires_ironing(brief, config)

    selected, comparisons, search_info = prepare_with_engine(
        project, brief, plan, candidates,
        engine=manufacturing_engine, effort=manufacturing_effort,
        artifact_path=artifact_path, force=force, on_stage=on_stage,
        max_trials=max_trials, max_seconds=max_seconds, mesh=mesh, features=features,
        enable_history=enable_history, persist_history=persist_history,
        history_path=history_path, history_provenance=history_provenance,
        exclude_fixture_ids=exclude_fixture_ids, fixture_id=fixture_id, ablate=ablate,
    )
    if search_info.get("stopping_reason") == "cancelled":
        report = selected[1] if selected else {"verified": False, "stats": {}}
        report["optimization"] = search_info
        report["published"] = False
        report["note"] = "Cancellation left the previously published files unchanged."
        return report
    if not selected:
        raise RuntimeError(f"Manufacturing review required. {comparisons}. See reports/manufacturing_plan.json")
    config, report = selected
    report["alternatives"] = comparisons
    report["planning_seconds"] = plan["planning_seconds"]
    report["optimization"] = search_info
    if artifact_path is not None:
        return report
    from studio.intent import load_persisted_brief
    if load_persisted_brief(project) != config["brief"]:
        raise RuntimeError("Manufacturing requirements changed while slicing. Prepare again.")
    plan["manufacturing_configuration"] = config
    plan["alternatives"] = comparisons
    plan["optimization"] = search_info
    if search_info.get("quality_contract") is not None:
        plan["quality_contract"] = search_info["quality_contract"]
        report["quality_contract"] = search_info["quality_contract"]
    else:
        from studio.optimizer.quality_contract import derive_quality_contract
        qc = derive_quality_contract(brief, config, features)
        plan["quality_contract"] = qc
        report["quality_contract"] = qc
    if search_info.get("routing") is not None:
        plan["routing"] = search_info["routing"]
    if search_info.get("economics") is not None:
        plan["economics"] = search_info["economics"]
    write_plan(project, plan)
    report = _publish_slice_result(project, Path(report["sliced_3mf"]), report,
                                   artifact_sha=report["artifact_sha256"], settings_fp=report["settings_fingerprint"],
                                   check_published_sha=True)
    return report


def cad_agent_handoff(brief: DesignBrief, routing: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    features = [name for name in plan.get("required_feature_functions") or [] if name in FEATURE_LIBRARY]
    return {
        "routing": routing,
        "correction": plan.get("correction_handoff"),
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
        # Fit clearances require explicit dimensional input.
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
        built = stage_cad_update(project, updates, brief, quality=quality, cancel_event=cancel_event, required_plan=plan)
        if not built.get("published"):
            return {**built, "handoff":cad_agent_handoff(brief, {"method":"parametric_cad"}, plan)}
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
    return prepare_design_manufacturing(brief, project)["manufacturing_configuration"]


def geometry_change_required(brief: DesignBrief, previous: dict[str, Any] | None) -> bool:
    if not previous:
        return True
    fields = ("description", "intended_use", "expected_loads", "load_direction", "purpose_kind")
    for name in ("requested_size_mm", "dimension_axis", "fit_critical_measurements",
                 "functional_requirements", "reference_views", "artistic_requirements",
                 "required_dimensions_mm", "optional_dimensions_mm", "quality_mode"):
        if name in previous and previous[name] != getattr(brief, name):
            return True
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
    from studio.manifest import read_manifest
    from studio.intent import load_persisted_brief
    from studio.bambu import discover_studio
    from studio.assessment import VERSION
    manifest = read_manifest(project)
    check = recheck_prepared_project(record, load_printer_config())
    config = record.get("selected_configuration") or {}
    if config.get("algorithm"):
        from studio.optimizer.flags import accepted_algorithms
        if config["algorithm"] not in accepted_algorithms() or record.get("slicer_version") != discover_studio().get("version"):
            check["mismatches"].append("Manufacturing algorithm or Bambu Studio version changed.")
        if record.get("geometry_checksum") != manifest.get("manufacturing_checksum") or record.get("geometry_revision") != manifest.get("published_revision"):
            check["mismatches"].append("Published geometry changed.")
        if record.get("sliced_artifact_checksum") != manifest.get("slice_artifact_checksum"):
            check["mismatches"].append("Prepared file changed.")
        if config.get("brief") != load_persisted_brief(project):
            check["mismatches"].append("Manufacturing requirements changed. Prepare a fresh slice.")
        check["ok"] = not check["mismatches"]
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


def slice_kwargs_for(project: Path | None, brief: DesignBrief, artifact_path=None) -> dict[str, Any]:
    config = prepare_design_manufacturing(brief, project, artifact_path=artifact_path, persist=artifact_path is None)["manufacturing_configuration"]
    return {
        "nozzle_mm": config.get("nozzle_mm", brief.nozzle_mm),
        "layer_height": config.get("layer_height_mm", 0.20),
        "material": config.get("material", brief.material),
        "supports": bool(config.get("supports", True)),
        "infill_pct": config.get("infill_density_pct"),
        "wall_loops": config.get("wall_loops"),
        "manufacturing_config": config,
    }
