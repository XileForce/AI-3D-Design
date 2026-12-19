"""Capability-scoped source dependency manifests and source compatibility checks."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from studio.evidence.findings import Finding
from studio.evidence.predicates import is_strict_str
from studio.evidence.provenance import git_dirty_files, git_revision, sha256_file


@dataclass(frozen=True)
class SourceDependencyManifest:
    """Relevant executable-source scope for one capability or a whole registry.

    ``capability_sources`` is the registry-wide mapping. ``capability`` and
    ``source_paths`` are optional conveniences for a single scoped dependency
    record; both forms intentionally exclude documentation-only changes.
    """

    capability_sources: dict[str, tuple[str, ...]] = field(default_factory=dict)
    excluded_prefixes: tuple[str, ...] = ("docs/", "README.md", "AGENTS.md")
    capability: str | None = None
    source_paths: tuple[str, ...] = ()

    def paths_for(self, capability: str) -> tuple[str, ...]:
        if self.capability == capability and self.source_paths:
            return self.source_paths
        return self.capability_sources.get(capability, ())


DEFAULT_CAPABILITY_SOURCES: dict[str, tuple[str, ...]] = {
    "evidence_integrity": ("studio/evidence/",),
    "evidence_provenance": ("studio/evidence/",),
    "negative_acceptance": ("studio/evidence/", "benchmarks/track8c1/negative_acceptance.py"),
    "observer_lifecycle": ("studio/observation/", "studio/evidence/"),
    "live_camera": ("studio/observation/", "studio/inspection/"),
    "live_telemetry": ("studio/observation/",),
    "real_camera_acquisition": ("studio/observation/",),
    "valid_image_decoding": ("studio/inspection/", "studio/observation/"),
    "persistent_camera_storage": ("studio/observation/",),
    "frame_occurrence_association": ("studio/observation/",),
    "inspection_queue_durability": ("studio/observation/", "studio/inspection/"),
    "gaming_deferral": ("studio/observation/",),
    "vision_inference": ("studio/inspection/", "studio/observation/"),
    "vision_model_discovery": ("studio/inspection/",),
    "vision_model_execution": ("studio/inspection/",),
    "vision_structured_output": ("studio/inspection/",),
    "vision_camera_inference": ("studio/inspection/", "studio/observation/"),
    "vision_automatic_observer_inspection": ("studio/inspection/", "studio/observation/"),
    "vision_temporal_inspection": ("studio/inspection/", "studio/observation/"),
    "vision_calibrated_detection": ("studio/inspection/", "studio/experience/"),
    "http_physical_feedback": ("studio/experience/", "studio/serve.py", "studio/static/", "studio/observation/"),
    "browser_workflow": ("studio/serve.py", "studio/static/", "studio/experience/", "studio/observation/"),
    "physical_experience_isolation": ("studio/experience/", "studio/observation/"),
    "optimizer_generators": ("studio/optimizer/",),
    "optimizer_hybrid_reference": ("studio/optimizer/",),
    "optimizer_matched_trials": ("studio/optimizer/",),
    "optimizer_matched_expense": ("studio/optimizer/",),
    "optimizer_quantity": ("studio/optimizer/",),
    "optimizer_confirmation_6000": ("studio/optimizer/",),
    "historical_7d3_qualification": ("studio/optimizer/", "studio/slicer.py", "benchmarks/track7d3/"),
    "real_slicing_pairwise": ("studio/optimizer/", "studio/slicer.py"),
    "real_slicing_smoke": ("studio/optimizer/", "studio/slicer.py"),
    "effective_settings_verification": ("studio/slicer.py", "studio/optimizer/"),
    "contoured_handle_regression": ("studio/slicer.py", "studio/optimizer/"),
    "f1_typed_rejection": ("studio/slicer.py", "studio/optimizer/"),
    "bed_arrangement": ("studio/slicer.py", "studio/layout.py"),
    "advanced_settings": ("studio/slicer.py", "studio/optimizer/"),
    "production_safety_defaults": ("studio/optimizer/", "studio/observation/"),
    "real_physical_print_lifecycle": ("studio/observation/", "studio/experience/"),
}


def _normalize_repo_path(path: str) -> str:
    return path.replace("\\", "/").lstrip("./")


def _is_excluded(path: str) -> bool:
    norm = _normalize_repo_path(path)
    return norm == "README.md" or norm == "AGENTS.md" or norm.startswith("docs/")


def _is_executable_source(path: str) -> bool:
    return Path(path).suffix.lower() in {".py", ".js", ".ts", ".tsx", ".html", ".css"}


def _matches_scope(path: str, scopes: tuple[str, ...]) -> bool:
    norm = _normalize_repo_path(path)
    if _is_excluded(norm):
        return False
    for scope in scopes:
        scope_norm = _normalize_repo_path(scope)
        if scope_norm.endswith("/") and norm.startswith(scope_norm):
            return _is_executable_source(norm)
        if scope_norm.endswith("*"):
            prefix = scope_norm[:-1]
            if norm.startswith(prefix):
                return _is_executable_source(norm)
        if norm == scope_norm:
            return True
    return False


def _iter_scope_files(repo_root: Path, scopes: tuple[str, ...]) -> list[Path]:
    files: set[Path] = set()
    for scope in scopes:
        clean = scope.rstrip("*")
        target = repo_root / clean
        if target.is_file() and _matches_scope(clean, scopes):
            files.add(target.resolve())
        elif target.is_dir():
            for child in target.rglob("*"):
                if not child.is_file():
                    continue
                rel = _normalize_repo_path(str(child.relative_to(repo_root)))
                if _matches_scope(rel, scopes):
                    files.add(child.resolve())
    # Handle wildcard prefixes such as studio/web* even when no exact directory exists.
    for scope in scopes:
        if not scope.endswith("*"):
            continue
        prefix = scope[:-1]
        parent = repo_root / str(Path(prefix).parent)
        if parent.is_dir():
            for child in parent.iterdir():
                if child.name.startswith(Path(prefix).name):
                    candidates = [child] if child.is_file() else list(child.rglob("*"))
                    for candidate in candidates:
                        if candidate.is_file():
                            rel = _normalize_repo_path(str(candidate.relative_to(repo_root)))
                            if _matches_scope(rel, scopes):
                                files.add(candidate.resolve())
    return sorted(files)


def compute_scoped_source_fingerprint(
    capability: str,
    *,
    repo_root: Path,
    include_dirty_relevant: bool = True,
) -> dict[str, Any]:
    """Hash only executable sources relevant to a capability, ignoring unrelated docs."""
    if capability not in DEFAULT_CAPABILITY_SOURCES:
        raise ValueError(f"No scoped source dependency manifest exists for capability {capability!r}")
    scopes = DEFAULT_CAPABILITY_SOURCES[capability]
    root = repo_root.resolve()
    files = _iter_scope_files(root, scopes)
    dirty = [_normalize_repo_path(p) for p in git_dirty_files(root)]
    relevant_dirty = sorted(p for p in dirty if _matches_scope(p, scopes))
    ignored_dirty = sorted(p for p in dirty if not _matches_scope(p, scopes))

    h = hashlib.sha256()
    h.update(f"capability:{capability}\n".encode("utf-8"))
    file_rows = []
    for path in files:
        rel = _normalize_repo_path(str(path.relative_to(root)))
        digest = sha256_file(path)
        file_rows.append({"path": rel, "sha256": digest})
        h.update(f"file:{rel}:{digest}\n".encode("utf-8"))
    if include_dirty_relevant:
        for path in relevant_dirty:
            h.update(f"dirty:{path}\n".encode("utf-8"))
    return {
        "capability": capability,
        "algorithm": "scoped-source-sha256-v1",
        "fingerprint": h.hexdigest(),
        "source_fingerprint": h.hexdigest(),
        "source_revision": git_revision(root),
        "files": file_rows,
        "file_count": len(file_rows),
        "dirty_relevant_files": relevant_dirty if include_dirty_relevant else [],
        "ignored_dirty_files": ignored_dirty,
        "excluded_prefixes": ["docs/", "README.md", "AGENTS.md"],
    }


def check_source_compatibility(
    receipt_fp: str,
    expected_fp: str,
    *,
    dirty_relevant_files: list[str] | None = None,
) -> tuple[bool, Finding | None]:
    """Compare exact scoped source fingerprints without crediting unrelated edits."""
    if not is_strict_str(receipt_fp) or not receipt_fp.strip() or not is_strict_str(expected_fp) or not expected_fp.strip():
        return False, Finding(
            code="SOURCE_FINGERPRINT_INVALID",
            severity="ERROR",
            message="Receipt or expected capability-scoped source fingerprint is empty or not a string",
            field="source_fingerprint",
            expected="nonempty fingerprint strings",
            actual={"receipt": receipt_fp, "expected": expected_fp},
        )
    if receipt_fp != expected_fp:
        return False, Finding(
            code="SOURCE_FINGERPRINT_MISMATCH",
            severity="ERROR",
            message="Capability-scoped source fingerprint does not match expected executable source state",
            field="source_fingerprint",
            expected=expected_fp,
            actual=receipt_fp,
        )
    if dirty_relevant_files:
        return True, Finding(
            code="SOURCE_DIRTY_RELEVANT_FILES_DISCLOSED",
            severity="WARNING",
            message="Fingerprint matches, but relevant source files were dirty and were part of the scoped fingerprint input",
            field="source_fingerprint",
            actual=list(dirty_relevant_files),
        )
    return True, None
