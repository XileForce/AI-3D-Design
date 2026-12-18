"""Interfaces for a future local vision inspector. No model is loaded or downloaded."""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class InspectionRequest:
    image_ids: list[str] = field(default_factory=list)
    component_id: str | None = None
    manufacturing_snapshot: dict[str, Any] | None = None
    geometry_metadata: dict[str, Any] | None = None
    annotations: list[dict[str, Any]] = field(default_factory=list)
    inspection_areas: list[dict[str, Any]] = field(default_factory=list)
    reference_renders: list[str] = field(default_factory=list)


@dataclass
class InspectionResult:
    observations: list[dict[str, Any]] = field(default_factory=list)
    candidate_regions: list[dict[str, Any]] = field(default_factory=list)
    classifications: list[dict[str, Any]] = field(default_factory=list)
    supporting_evidence: list[str] = field(default_factory=list)
    confidence_class: str = "INSUFFICIENT_EVIDENCE"
    image_quality_limitations: list[str] = field(default_factory=list)
    alternative_explanations: list[str] = field(default_factory=list)
    capture_recommendations: list[str] = field(default_factory=list)
    model_provenance: dict[str, Any] = field(default_factory=dict)
    autonomous_diagnosis: bool = False

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class LocalVisionAdapter:
    """Placeholder inspector. It reports image limits and never invents a defect."""

    name = "track8a-local-unavailable"

    def inspect(self, request: InspectionRequest) -> InspectionResult:
        return InspectionResult(
            confidence_class="INSUFFICIENT_EVIDENCE",
            alternative_explanations=["No local inspection model is installed."],
            capture_recommendations=["Keep the photograph and any marks you added. A later model can read them."],
            model_provenance={
                "adapter": self.name,
                "weights": None,
                "executed": False,
                "downloaded": False,
                "transmitted_externally": False,
            },
            autonomous_diagnosis=False,
            supporting_evidence=[f"{len(request.image_ids)} local image id(s) were accepted."],
        )


def dataset_group(record: dict[str, Any]) -> str:
    family = record.get("geometry_family") or record.get("geometry_sha256") or record.get("physical_print_id")
    return str(family)


def assign_splits(records: list[dict[str, Any]], *, validation_fraction: float = 0.2) -> dict[str, list[dict[str, Any]]]:
    """Keep every photo of a print, and every print of a geometry family, in one split."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        groups.setdefault(dataset_group(record), []).append(record)
    train: list[dict[str, Any]] = []
    validation: list[dict[str, Any]] = []
    for key, rows in groups.items():
        digest = hashlib.sha256(key.encode("utf-8")).digest()[0] / 255
        bucket = validation if digest < validation_fraction else train
        for row in rows:
            stored = dict(row)
            stored["split"] = "validation" if bucket is validation else "train"
            bucket.append(stored)
    return {"train": train, "validation": validation, "group_count": len(groups)}


def separate_ground_truth(record: dict[str, Any], prediction: dict[str, Any]) -> dict[str, Any]:
    ground = list(record.get("ground_truth") or [])
    return {
        "ground_truth": ground,
        "model_predictions": list(record.get("model_predictions") or []) + [prediction],
    }
