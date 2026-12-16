"""Load a design, export it, validate it, and render it."""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
import traceback
from pathlib import Path
from typing import Any

from studio.assembly import export_print_oriented_stls, record_component_revisions, write_assembly_manifest
from studio.design import Design
from studio.exporting import export_all
from studio.fingerprint import (
    checksums,
    checksums_match,
    geometry_fingerprint,
    manufacturing_fingerprint,
    preview_fingerprint,
    source_fingerprint,
)
from studio.paths import ensure_project_dirs, resolve_project, workspace_root
from studio.preview import render_design
from studio.readiness import meaning
from studio.reports import write_assembly_instructions, write_dimensions, write_print_sheet
from studio.revisions import archive_published, keep_failed_staging, new_revision_id, publish_staging
from studio.serve import write_viewer_files
from studio.validate import validate_design, write_report

QUALITY = {
    "draft": {"linear": 0.08, "angular": 0.3, "image": (960, 720), "samples": 250},
    "balanced": {"linear": 0.04, "angular": 0.2, "image": (1200, 900), "samples": 450},
    "final": {"linear": 0.01, "angular": 0.1, "image": (1400, 1050), "samples": 700},
}
QUALITY_ALIASES = {"fast": "draft", "maximum": "final"}


def _load_design_module(project: Path) -> Any:
    root = str(workspace_root())
    if root not in sys.path:
        sys.path.insert(0, root)
    source = project / "src" / "design.py"
    spec = importlib.util.spec_from_file_location(f"design_{project.name}_{id(project)}", source)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load {source}")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception as exc:
        raise RuntimeError(
            f"The design file failed before it produced a model.\n{source}\n{exc}\n{traceback.format_exc()}"
        ) from exc
    if not hasattr(module, "params") or not hasattr(module, "build"):
        raise RuntimeError(f"{source} must define params and build(params).")
    return module


def load_parameters(project: Path) -> Any:
    """Return the design's Parameters object without building a solid."""
    from studio.parameters import Parameters

    module = _load_design_module(project)
    if not isinstance(module.params, Parameters):
        raise RuntimeError(f"{project / 'src' / 'design.py'} must set params to a studio.design.Parameters object.")
    return module.params


def load_design(project: Path, *, overrides: dict[str, Any] | None = None) -> tuple[Design, list[str]]:
    """Build the design. Stored overrides apply unless ``overrides`` replaces that map."""
    from studio.fingerprint import file_sha256
    from studio.parameters import ParameterError, read_override_document

    module = _load_design_module(project)
    source = project / "src" / "design.py"
    params = module.params
    warnings = list(getattr(module, "WARNINGS", []))
    document = None if overrides is not None else read_override_document(project)
    chosen = overrides if overrides is not None else ((document or {}).get("overrides") or {})
    if chosen:
        params = params.with_overrides(dict(chosen))
        errors = params.validation_errors()
        if errors:
            raise ParameterError(errors)
    elif overrides is not None:
        errors = params.with_overrides({}).validation_errors()
        if errors:
            raise ParameterError(errors)
    if document and document.get("source_sha256") and source.is_file():
        if document["source_sha256"] != file_sha256(source):
            warnings.append(
                "Parameter overrides were saved for a different design.py checksum. "
                "They still apply because the parameter names validate."
            )
    try:
        design = module.build(params)
    except Exception as exc:
        raise RuntimeError(
            f"build() failed for {source}.\n{exc}\n{traceback.format_exc()}"
        ) from exc
    if not isinstance(design, Design):
        raise RuntimeError(f"build() in {source} must return a studio.design.Design.")
    design.parameters = params.as_dict()
    design.parameter_schema = params.schema()
    design.parameter_overrides = params.override_map()
    return design, warnings


def _manifest(design: Design, stamp: str, readiness: str) -> dict[str, Any]:
    parts = []
    for part in design.printable_parts():
        shift = design.exploded_mm.get(part.name, (0.0, 0.0, 0.0))
        parts.append(
            {
                "component_id": part.component_id,
                "name": part.name,
                "stl": f"/models/{part.name}.stl",
                "color": part.color,
                "material": part.material,
                "explode": list(shift),
                "print_rotation_deg": [float(v) for v in part.print_rotation_deg],
            }
        )
    return {
        "name": design.name,
        "stamp": stamp,
        "readiness": readiness,
        "readiness_meaning": meaning(readiness),
        "parts": parts,
    }


def _read_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _write_project_manifest(
    project: Path,
    design: Design,
    *,
    quality: str,
    readiness: str,
    revision: str,
    published_revision: str | None,
    published_readiness: str | None,
    source_fp: str,
    published_source_fp: str | None,
    geometry_fp: str,
    manufacturing_fp: str | None = None,
    component_revisions: dict[str, Any] | None = None,
    assembled_dimensions_mm: list[float] | None = None,
    printable_dimensions_mm: dict[str, list[float]] | None = None,
) -> None:
    published_source = published_source_fp or ""
    existing = _read_json(project / "project.json") or {}
    body = {
        "manifest_version": 1,
        "project_type": design.project_type,
        "name": design.name,
        "design_intent": design.description,
        "usage": design.usage,
        "latest_readiness": readiness,
        "latest_readiness_meaning": meaning(readiness),
        "published_readiness": published_readiness,
        "published_revision": published_revision,
        "latest_revision": revision,
        "current_source_fingerprint": source_fp,
        "published_source_fingerprint": published_source_fp,
        "published_manufacturing_fingerprint": manufacturing_fp or existing.get("published_manufacturing_fingerprint"),
        "stale": bool(published_source_fp) and published_source != source_fp,
        "geometry_fingerprint": geometry_fp,
        "quality": quality,
        "materials": design.material_keys(),
        "print_orientation": design.print_orientation,
        "parameters": design.parameters,
        "backend": "build123d",
        "validation": "reports/validation.json",
        "failed_revision": existing.get("failed_revision") if readiness == "VALIDATION_FAILED" else None,
        "component_revisions": component_revisions if component_revisions is not None else existing.get("component_revisions"),
        "assembled_dimensions_mm": (
            assembled_dimensions_mm if assembled_dimensions_mm is not None else existing.get("assembled_dimensions_mm")
        ),
        "printable_dimensions_mm": (
            printable_dimensions_mm if printable_dimensions_mm is not None else existing.get("printable_dimensions_mm")
        ),
    }
    artifact = project / "exports" / "3mf" / f"{design.name}.3mf"
    same_publication = published_revision and published_revision == existing.get("published_revision")
    if same_publication and existing.get("manufacturing_artifact"):
        body["manufacturing_artifact"] = existing.get("manufacturing_artifact")
        body["manufacturing_checksum"] = existing.get("manufacturing_checksum")
    elif artifact.is_file() and published_revision == revision:
        from studio.fingerprint import file_sha256

        body["manufacturing_artifact"] = artifact.relative_to(project).as_posix()
        body["manufacturing_checksum"] = file_sha256(artifact)
    (project / "project.json").write_text(json.dumps(body, indent=2), encoding="utf-8")


def publication_status(project: Path) -> dict[str, Any]:
    """Compare the published files with the current source without rebuilding."""
    manifest = _read_json(project / "project.json") or {}
    current = source_fingerprint(project)
    published = manifest.get("published_source_fingerprint") or ""
    return {
        "project": str(project),
        "published_readiness": manifest.get("published_readiness"),
        "latest_readiness": manifest.get("latest_readiness"),
        "stale": bool(published) and published != current,
        "published_revision": manifest.get("published_revision"),
    }


def _summary(
    project: Path,
    design_name: str,
    quality: str,
    *,
    geometry_fp: str,
    readiness: str,
    cached: bool,
    revision: str,
    stale: bool,
) -> dict[str, Any]:
    stl_dir = project / "exports" / "stl"
    stl = {path.stem: str(path) for path in sorted(stl_dir.glob("*.stl"))} if stl_dir.is_dir() else {}
    return {
        "project": str(project),
        "design": design_name,
        "quality": quality,
        "hash": geometry_fp,
        "geometry_fingerprint": geometry_fp,
        "result": "fail" if readiness == "VALIDATION_FAILED" else "pass",
        "readiness": readiness,
        "stale": stale,
        "cached": cached,
        "revision": revision,
        "step": str(project / "exports" / "step" / f"{design_name}.step"),
        "threemf": str(project / "exports" / "3mf" / f"{design_name}.3mf"),
        "stl": stl,
        "previews": [str(path) for path in sorted((project / "previews").glob("*.png"))],
        "validation": str(project / "reports" / "validation.json"),
        "viewer_manifest": str(project / "previews" / "manifest.json"),
    }


def build_project(name_or_path: str, *, quality: str = "final", force: bool = False, cancel_event: Any = None) -> dict[str, Any]:
    from studio.jobs import JobCancelledError

    if cancel_event is not None and cancel_event.is_set():
        raise JobCancelledError("CAD build cancelled before start.")
    quality = QUALITY_ALIASES.get(quality, quality)
    if quality not in QUALITY:
        raise ValueError(f"Quality must be one of: {', '.join(QUALITY)}.")
    project = resolve_project(name_or_path)
    if not (project / "src" / "design.py").is_file():
        raise FileNotFoundError(f"{project} has no src/design.py. Parametric build needs that file.")
    ensure_project_dirs(project)
    settings = QUALITY[quality]
    source_fp = source_fingerprint(project)
    geometry_fp = geometry_fingerprint(project, quality, {"linear": settings["linear"], "angular": settings["angular"], "samples": settings["samples"]})
    manufacturing_fp = manufacturing_fingerprint()
    preview_fp = preview_fingerprint(quality, settings["image"])
    cache_path = project / ".cache" / "build.json"
    cached = _read_json(cache_path)
    published_ok = cached is not None and checksums_match(project, cached.get("checksums") or {})
    if (
        not force
        and cached
        and published_ok
        and cached.get("geometry_fingerprint") == geometry_fp
        and cached.get("manufacturing_fingerprint") == manufacturing_fp
        and cached.get("result") == "pass"
    ):
        if cached.get("preview_fingerprint") != preview_fp:
            design, _warnings = load_design(project)
            stl_paths = {name: Path(path) for name, path in cached.get("stl", {}).items()}
            render_design(
                design,
                stl_paths,
                project / "previews",
                image_size=settings["image"],
                linear=settings["linear"],
                angular=settings["angular"],
            )
            cached["preview_fingerprint"] = preview_fp
            cache_path.write_text(json.dumps({key: value for key, value in cached.items() if key != "report"}, indent=2), encoding="utf-8")
        # Recover manifest & viewer if a previous failed build (e.g., B failed) left failure metadata.
        existing_manifest = _read_json(project / "project.json") or {}
        if (
            existing_manifest.get("latest_readiness") != cached.get("readiness")
            or existing_manifest.get("published_source_fingerprint") != source_fp
            or existing_manifest.get("failed_revision")
        ):
            design, _warnings = load_design(project)
            _write_project_manifest(
                project,
                design,
                quality=quality,
                readiness=cached["readiness"],
                revision=str(cached.get("revision") or ""),
                published_revision=cached.get("revision"),
                published_readiness=cached["readiness"],
                source_fp=source_fp,
                published_source_fp=source_fp,
                geometry_fp=geometry_fp,
                manufacturing_fp=manufacturing_fp,
            )
            write_viewer_files(project, _manifest(design, str(cached.get("revision") or ""), cached["readiness"]), str(cached.get("revision") or ""))
        cached["cached"] = True
        cached["stale"] = False
        return cached

    if (
        not force
        and cached
        and published_ok
        and cached.get("geometry_fingerprint") == geometry_fp
        and (
            cached.get("manufacturing_fingerprint") != manufacturing_fp
            or cached.get("result") != "pass"
        )
    ):
        design, warnings = load_design(project)
        stl_paths = {name: Path(path) for name, path in cached.get("stl", {}).items()}
        report = validate_design(
            design,
            stl_paths,
            modeling_warnings=warnings,
            samples=settings["samples"],
            mesh_tolerance_mm=settings["linear"],
        )
        if report.publishable:
            write_report(report, project / "reports" / "validation.json")
            write_dimensions(design, report, project / "reports" / "dimensions.md")
            write_print_sheet(design, report, project / "reports" / "print_sheet.md")
            cached["manufacturing_fingerprint"] = manufacturing_fp
            cached["readiness"] = report.readiness
            cached["result"] = "pass"
            cached["cached"] = False
            cache_path.write_text(json.dumps(cached, indent=2), encoding="utf-8")
            _write_project_manifest(
                project,
                design,
                quality=quality,
                readiness=report.readiness,
                revision=cached.get("revision") or "",
                published_revision=cached.get("revision"),
                published_readiness=report.readiness,
                source_fp=source_fp,
                published_source_fp=source_fp,
                geometry_fp=geometry_fp,
                manufacturing_fp=manufacturing_fp,
            )
            cached["report"] = report
            return cached
        (project / "reports" / "last_failure.json").write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
        kept = cached.get("result") == "pass"
        _write_project_manifest(
            project,
            design,
            quality=quality,
            readiness="VALIDATION_FAILED",
            revision=cached.get("revision") or "",
            published_revision=cached.get("revision") if kept else None,
            published_readiness=cached.get("readiness") if kept else None,
            source_fp=source_fp,
            published_source_fp=cached.get("source_fingerprint") if kept else None,
            geometry_fp=geometry_fp,
        )
        cached["result"] = "fail"
        cached["readiness"] = "VALIDATION_FAILED"
        cached["manufacturing_fingerprint"] = manufacturing_fp
        cache_path.write_text(json.dumps({key: value for key, value in cached.items() if key != "report"}, indent=2), encoding="utf-8")
        summary = _summary(
            project,
            design.name,
            quality,
            geometry_fp=geometry_fp,
            readiness="VALIDATION_FAILED",
            cached=False,
            revision=str(cached.get("revision") or ""),
            stale=False,
        )
        summary["report"] = report
        return summary

    design, warnings = load_design(project)
    revision = new_revision_id(geometry_fp)
    staging = project / ".cache" / "staging" / revision
    if staging.exists():
        shutil.rmtree(staging)
    ensure_project_dirs(staging)
    previous = cached or {}
    existing_manifest = _read_json(project / "project.json") or {}
    comp_revs: dict[str, Any] = {}
    try:
        stl_paths = export_all(design, staging, linear=settings["linear"], angular=settings["angular"])
        export_print_oriented_stls(design, staging / "exports" / "stl", linear=settings["linear"], angular=settings["angular"])
        report = validate_design(
            design,
            stl_paths,
            modeling_warnings=warnings,
            samples=settings["samples"],
            mesh_tolerance_mm=settings["linear"],
        )
        comp_revs = record_component_revisions(
            project,
            design,
            revision,
            stl_paths=stl_paths,
            previous=existing_manifest.get("component_revisions"),
        )
        write_report(report, staging / "reports" / "validation.json")
        (staging / "reports" / "printability.json").write_text(
            json.dumps(
                {
                    "design": design.name,
                    "toolpath_verified": False,
                    "findings": report.printability_findings,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        write_dimensions(design, report, staging / "reports" / "dimensions.md")
        write_print_sheet(design, report, staging / "reports" / "print_sheet.md")
        write_assembly_instructions(design, report, staging / "reports" / "assembly_instructions.md")
        write_assembly_manifest(
            staging,
            design,
            assembled_dimensions_mm=report.assembled_dimensions_mm,
            printable_dimensions_mm=report.printable_dimensions_mm,
            component_revisions=comp_revs,
            artistic_mesh_sha256=existing_manifest.get("artistic_mesh_sha256"),
        )
        render_design(
            design,
            stl_paths,
            staging / "previews",
            image_size=settings["image"],
            linear=settings["linear"],
            angular=settings["angular"],
        )
        write_viewer_files(staging, _manifest(design, revision, report.readiness), revision)
    except Exception:
        if staging.exists():
            keep_failed_staging(staging, project, revision, "Export or preview failed before publication.")
        _write_project_manifest(
            project,
            design,
            quality=quality,
            readiness="VALIDATION_FAILED",
            revision=revision,
            published_revision=previous.get("revision"),
            published_readiness=previous.get("readiness") if previous.get("result") == "pass" else None,
            source_fp=source_fp,
            published_source_fp=previous.get("source_fingerprint") if previous.get("result") == "pass" else None,
            geometry_fp=geometry_fp,
        )
        raise

    if report.publishable:
        publish_staging(staging, project, commit_gate=cancel_event)
        archive_published(
            project,
            revision,
            summary=f"Published {design.name} at {quality} quality. Readiness {report.readiness}.",
            parameters=design.parameters,
        )
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        artifact_hashes = checksums(project)
        summary = _summary(
            project,
            design.name,
            quality,
            geometry_fp=geometry_fp,
            readiness=report.readiness,
            cached=False,
            revision=revision,
            stale=False,
        )
        stored = dict(summary)
        stored.update(
            {
                "source_fingerprint": source_fp,
                "manufacturing_fingerprint": manufacturing_fp,
                "preview_fingerprint": preview_fp,
                "checksums": artifact_hashes,
            }
        )
        cache_path.write_text(json.dumps(stored, indent=2), encoding="utf-8")
        _write_project_manifest(
            project,
            design,
            quality=quality,
            readiness=report.readiness,
            revision=revision,
            published_revision=revision,
            published_readiness=report.readiness,
            source_fp=source_fp,
            published_source_fp=source_fp,
            geometry_fp=geometry_fp,
            manufacturing_fp=manufacturing_fp,
            component_revisions=comp_revs,
            assembled_dimensions_mm=report.assembled_dimensions_mm,
            printable_dimensions_mm=report.printable_dimensions_mm,
        )
        summary["report"] = report
        summary["component_revisions"] = comp_revs
        summary["assembled_dimensions_mm"] = report.assembled_dimensions_mm
        summary["printable_dimensions_mm"] = report.printable_dimensions_mm
        return summary

    failure_note = (
        f"Validation did not pass ({report.readiness}). "
        "Published files from the last success were not replaced."
    )
    keep_failed_staging(staging, project, revision, failure_note)
    (project / "reports").mkdir(parents=True, exist_ok=True)
    (project / "reports" / "last_failure.json").write_text(
        json.dumps(report.to_dict(), indent=2),
        encoding="utf-8",
    )
    published_readiness = previous.get("readiness") if previous.get("result") == "pass" else None
    published_source = previous.get("source_fingerprint") if previous.get("result") == "pass" else None
    _write_project_manifest(
        project,
        design,
        quality=quality,
        readiness="VALIDATION_FAILED",
        revision=revision,
        published_revision=previous.get("revision") if previous.get("result") == "pass" else None,
        published_readiness=published_readiness,
        source_fp=source_fp,
        published_source_fp=published_source,
        geometry_fp=geometry_fp,
    )
    summary = _summary(
        project,
        design.name,
        quality,
        geometry_fp=geometry_fp,
        readiness="VALIDATION_FAILED",
        cached=False,
        revision=revision,
        stale=bool(published_source) and published_source != source_fp,
    )
    summary["report"] = report
    summary["failed_revision"] = str(project / "archive" / "failed" / revision)
    return summary


def review_cad_project(
    name_or_path: str,
    *,
    description: str | None = None,
    base_url: str | None = None,
    model: str | None = None,
    require_gpu: bool = True,
) -> dict[str, Any]:
    """Run visual critic review on an existing CAD project's published STL geometry."""
    from studio.critic import build_acceptance_criteria, evaluate_candidate_visually
    from studio.manifest import read_manifest

    project = resolve_project(name_or_path)
    man = read_manifest(project)
    stl_files = sorted((project / "exports" / "stl").glob("*.stl"))
    if not stl_files:
        raise FileNotFoundError(f"No exported STL files found in {project / 'exports' / 'stl'}.")
    primary_stl = stl_files[0]
    desc = description or str(man.get("description") or man.get("name") or project.name)
    criteria = build_acceptance_criteria(desc, routing_method="parametric_cad")
    review = evaluate_candidate_visually(
        primary_stl,
        candidate_id=str(man.get("published_revision") or project.name),
        criteria=criteria,
        eval_dir=project / "previews" / "eval_views",
        cache_dir=project / ".cache" / "vision",
        revision_id=man.get("published_revision"),
        base_url=base_url,
        model=model,
        require_gpu=require_gpu,
    )
    (project / "reports").mkdir(parents=True, exist_ok=True)
    (project / "reports" / "visual_review.json").write_text(json.dumps(review, indent=2), encoding="utf-8")
    return review
