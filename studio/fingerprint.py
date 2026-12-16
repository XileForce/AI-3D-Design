"""Fingerprints for source, geometry, manufacturing data, and previews.

A preview or report change must not force a new tessellation. A printer-profile
change must not be ignored. Cached files are reused only when their bytes match
the checksums recorded at publish time.
"""

from __future__ import annotations

import hashlib
import json
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from studio import STUDIO_VERSION
from studio.paths import components_dir, printer_dir, workspace_root

# These modules change the solid or the mesh. Editing them invalidates geometry.
GEOMETRY_MODULES = (
    "design.py",
    "geometry.py",
    "exporting.py",
    "validate.py",
    "specs.py",
    "pipeline.py",
)

# These change pictures and the print sheet, not the mesh.
PREVIEW_MODULES = ("preview.py", "reports.py")

PACKAGES = ("build123d", "trimesh", "manifold3d", "numpy", "cadquery-ocp-novtk", "pyvista")


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _update_file(digest: hashlib._Hash, path: Path, label: str) -> None:
    digest.update(label.encode("utf-8"))
    digest.update(b"\0")
    if path.is_file():
        digest.update(path.read_bytes())
    digest.update(b"\0")


def _package_versions() -> str:
    parts: list[str] = []
    for name in PACKAGES:
        try:
            parts.append(f"{name}=={version(name)}")
        except PackageNotFoundError:
            parts.append(f"{name}==missing")
    return "\n".join(parts)


def _hash_tree(digest: hashlib._Hash, root: Path, pattern: str) -> None:
    if not root.is_dir():
        return
    for path in sorted(root.glob(pattern)):
        if path.is_file():
            _update_file(digest, path, str(path.relative_to(root)))


def source_fingerprint(project: Path) -> str:
    """Design source, shared components, and referenced input files."""
    digest = hashlib.sha256()
    digest.update(b"source\0")
    digest.update(STUDIO_VERSION.encode())
    src = project / "src"
    _hash_tree(digest, src, "**/*.py")
    # project.json is written by the pipeline. Hashing it would make every
    # successful publish look stale on the next build.
    _hash_tree(digest, project / "references", "**/*")
    _hash_tree(digest, project / "meshes" / "original", "**/*")
    _hash_tree(digest, components_dir(), "*.py")
    return digest.hexdigest()


def _hash_parameter_overrides(digest: hashlib._Hash, project: Path) -> None:
    """Hash the override values only, so stamping a revision id does not rebuild."""
    path = project / "parameter_overrides.json"
    digest.update(b"parameter_overrides\0")
    if not path.is_file():
        digest.update(b"\0")
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        payload = data.get("overrides", {}) if isinstance(data, dict) else data
        encoded = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    except (OSError, json.JSONDecodeError, TypeError):
        encoded = path.read_bytes()
    digest.update(encoded)
    digest.update(b"\0")


def geometry_fingerprint(project: Path, quality: str, settings: dict) -> str:
    """Everything that changes the exported mesh, including mesh quality."""
    digest = hashlib.sha256()
    digest.update(b"geometry\0")
    digest.update(source_fingerprint(project).encode())
    _hash_parameter_overrides(digest, project)
    digest.update(quality.encode())
    digest.update(repr(sorted(settings.items())).encode())
    studio = workspace_root() / "studio"
    for name in GEOMETRY_MODULES:
        _update_file(digest, studio / name, name)
    digest.update(_package_versions().encode())
    return digest.hexdigest()


def manufacturing_fingerprint() -> str:
    """Printer and material data. Independent of the tessellation."""
    digest = hashlib.sha256()
    digest.update(b"manufacturing\0")
    digest.update(STUDIO_VERSION.encode())
    for name in ("h2d.json", "material_profiles.json", "DESIGN_GUIDELINES.md"):
        _update_file(digest, printer_dir() / name, name)
    return digest.hexdigest()


def preview_fingerprint(quality: str, image_size: tuple[int, int]) -> str:
    digest = hashlib.sha256()
    digest.update(b"preview\0")
    digest.update(STUDIO_VERSION.encode())
    digest.update(quality.encode())
    digest.update(repr(image_size).encode())
    studio = workspace_root() / "studio"
    for name in PREVIEW_MODULES:
        _update_file(digest, studio / name, name)
    return digest.hexdigest()


def checksums(project: Path, relative_paths: list[str] | None = None) -> dict[str, str]:
    """Hash published artifacts. Missing files are reported as empty strings."""
    if relative_paths is None:
        found: list[Path] = []
        for folder in ("exports/step", "exports/stl", "exports/3mf", "exports/obj", "exports/glb"):
            root = project / folder
            if root.is_dir():
                found.extend(path for path in root.rglob("*") if path.is_file())
        relative_paths = [path.relative_to(project).as_posix() for path in found]
    result: dict[str, str] = {}
    for relative in sorted(relative_paths):
        path = project / relative
        result[relative] = file_sha256(path) if path.is_file() else ""
    return result


def checksums_match(project: Path, recorded: dict[str, str]) -> bool:
    if not recorded:
        return False
    current = checksums(project, list(recorded))
    return current == recorded
