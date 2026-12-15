"""Load a design, export it, validate it, and render it."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import sys
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any

from studio import STUDIO_VERSION
from studio.design import Design
from studio.exporting import export_all
from studio.paths import components_dir, ensure_project_dirs, resolve_project, workspace_root
from studio.preview import render_design
from studio.reports import write_dimensions, write_print_sheet
from studio.serve import write_viewer_files
from studio.validate import validate_design, write_report

QUALITY = {
    "draft": {"linear": 0.08, "angular": 0.3, "image": (960, 720), "samples": 250},
    "final": {"linear": 0.01, "angular": 0.1, "image": (1400, 1050), "samples": 700},
}


def load_design(project: Path) -> tuple[Design, list[str]]:
    root = str(workspace_root())
    if root not in sys.path:
        sys.path.insert(0, root)
    source = project / "src" / "design.py"
    spec = importlib.util.spec_from_file_location(f"design_{project.name}", source)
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
    try:
        design = module.build(module.params)
    except Exception as exc:
        raise RuntimeError(
            f"build() failed for {source}.\n{exc}\n{traceback.format_exc()}"
        ) from exc
    if not isinstance(design, Design):
        raise RuntimeError(f"build() in {source} must return a studio.design.Design.")
    design.parameters = module.params.as_dict()
    warnings = list(getattr(module, "WARNINGS", []))
    return design, warnings


def _hash_sources(project: Path, quality: str) -> str:
    digest = hashlib.sha256()
    digest.update(STUDIO_VERSION.encode())
    digest.update(quality.encode())
    files = [project / "src" / "design.py"]
    files.extend(sorted(components_dir().glob("*.py")))
    files.extend(sorted((workspace_root() / "studio").glob("*.py")))
    for path in files:
        digest.update(path.read_bytes())
    return digest.hexdigest()


def _archive_previous(project: Path) -> None:
    exports = project / "exports"
    if not any(exports.rglob("*.*")):
        return
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    destination = project / "archive" / stamp
    destination.mkdir(parents=True, exist_ok=True)
    for folder in ("step", "stl", "3mf"):
        source = exports / folder
        if source.is_dir() and any(source.iterdir()):
            shutil.copytree(source, destination / folder, dirs_exist_ok=True)
    report = project / "reports" / "validation.json"
    if report.is_file():
        shutil.copy2(report, destination / "validation.json")


def _manifest(design: Design, stamp: str) -> dict[str, Any]:
    parts = []
    for part in design.printable_parts():
        shift = design.exploded_mm.get(part.name, (0.0, 0.0, 0.0))
        parts.append(
            {
                "name": part.name,
                "stl": f"/models/{part.name}.stl",
                "color": part.color,
                "material": part.material,
                "explode": list(shift),
            }
        )
    return {"name": design.name, "stamp": stamp, "parts": parts}


def build_project(name_or_path: str, *, quality: str = "final", force: bool = False) -> dict[str, Any]:
    if quality not in QUALITY:
        raise ValueError(f"Quality must be one of: {', '.join(QUALITY)}.")
    project = resolve_project(name_or_path)
    ensure_project_dirs(project)
    settings = QUALITY[quality]
    digest = _hash_sources(project, quality)
    cache_path = project / ".cache" / "build.json"
    outputs_ready = (project / "reports" / "validation.json").is_file() and (project / "exports" / "3mf").exists()
    if not force and cache_path.is_file() and outputs_ready:
        cached = json.loads(cache_path.read_text(encoding="utf-8"))
        if cached.get("hash") == digest and cached.get("result") == "pass":
            cached["cached"] = True
            return cached

    design, warnings = load_design(project)
    if cache_path.is_file():
        previous = json.loads(cache_path.read_text(encoding="utf-8"))
        if previous.get("hash") != digest:
            _archive_previous(project)

    stl_paths = export_all(
        design,
        project,
        linear=settings["linear"],
        angular=settings["angular"],
    )
    report = validate_design(
        design,
        stl_paths,
        modeling_warnings=warnings,
        samples=settings["samples"],
        mesh_tolerance_mm=settings["linear"],
    )
    write_report(report, project / "reports" / "validation.json")
    write_dimensions(design, report, project / "reports" / "dimensions.md")
    write_print_sheet(design, report, project / "reports" / "print_sheet.md")
    images = render_design(
        design,
        stl_paths,
        project / "previews",
        image_size=settings["image"],
        linear=settings["linear"],
        angular=settings["angular"],
    )
    stamp = digest[:12]
    write_viewer_files(project, _manifest(design, stamp), stamp)
    summary = {
        "project": str(project),
        "design": design.name,
        "quality": quality,
        "hash": digest,
        "result": "fail" if report.failed else "pass",
        "cached": False,
        "step": str(project / "exports" / "step" / f"{design.name}.step"),
        "threemf": str(project / "exports" / "3mf" / f"{design.name}.3mf"),
        "stl": {name: str(path) for name, path in stl_paths.items()},
        "previews": [str(path) for path in images],
        "validation": str(project / "reports" / "validation.json"),
        "viewer_manifest": str(project / "previews" / "manifest.json"),
    }
    cache_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    summary["report"] = report
    return summary
