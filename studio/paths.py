"""Workspace locations. All paths are absolute and Windows-safe."""

from __future__ import annotations

from pathlib import Path


def workspace_root() -> Path:
    return Path(__file__).resolve().parents[1]


def projects_dir() -> Path:
    return workspace_root() / "projects"


def samples_dir() -> Path:
    return projects_dir() / "samples"


def printer_dir() -> Path:
    return workspace_root() / "printer"


def components_dir() -> Path:
    return workspace_root() / "components"


def static_dir() -> Path:
    return Path(__file__).resolve().parent / "static"


def _is_project(path: Path) -> bool:
    return (path / "src" / "design.py").is_file() or (path / "project.json").is_file()


def resolve_project(name_or_path: str) -> Path:
    """Find a design project by slug or path.

    Search order: exact path, projects/<name>, projects/samples/<name>.
    """
    raw = Path(name_or_path)
    if raw.is_absolute() and _is_project(raw):
        return raw
    root = workspace_root()
    candidates = [
        root / raw,
        projects_dir() / name_or_path,
        samples_dir() / name_or_path,
        (root / raw).resolve() if not raw.is_absolute() else raw,
    ]
    for candidate in candidates:
        if _is_project(candidate):
            return candidate.resolve()
    searched = ", ".join(str(c) for c in candidates[:3])
    raise FileNotFoundError(
        f"No design.py for '{name_or_path}'. Looked in: {searched}. "
        "Create one with: python -m studio.cli new <name>"
    )


def ensure_project_dirs(project: Path) -> None:
    for relative in (
        "src",
        "references",
        "previews",
        "exports/step",
        "exports/stl",
        "exports/3mf",
        "exports/obj",
        "exports/glb",
        "meshes/original",
        "meshes/processed",
        "generations",
        "reports",
        "archive",
        ".cache",
    ):
        (project / relative).mkdir(parents=True, exist_ok=True)
