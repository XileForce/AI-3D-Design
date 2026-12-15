"""Design objects produced by a project's src/design.py.

Dimensions are millimeters. A design file exposes `params` and `build(params)`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class Parameters:
    """Named, JSON-friendly design inputs.

    Numeric sizes are stored as floats. Missing names raise AttributeError
    so a typo cannot silently become zero.
    """

    def __init__(self, **values: Any) -> None:
        self._values: dict[str, Any] = {}
        for key, value in values.items():
            if isinstance(value, bool):
                self._values[key] = value
            elif isinstance(value, (int, float)):
                self._values[key] = float(value)
            else:
                self._values[key] = value

    def __getattr__(self, name: str) -> Any:
        try:
            return self._values[name]
        except KeyError as exc:
            raise AttributeError(
                f"Parameter '{name}' is not defined. Defined parameters: "
                + ", ".join(sorted(self._values))
            ) from exc

    def __getitem__(self, name: str) -> Any:
        return getattr(self, name)

    def as_dict(self) -> dict[str, Any]:
        return dict(self._values)

    def keys(self) -> list[str]:
        return sorted(self._values)


@dataclass
class Component:
    """One solid in a design.

    `expected_size_mm` is the overall axis-aligned size the solid should have
    after modeling. The validator compares it with the real bounding box.
    """

    name: str
    shape: Any
    material: str
    color: str = "#3D7A9A"
    role: str = "primary"
    printable: bool = True
    expected_size_mm: tuple[float, float, float] | None = None
    min_wall_mm: float | None = None
    notes: list[str] = field(default_factory=list)
    # Degrees about X, then Y, then Z, applied only for print checks and the
    # optional print STL. The assembly STEP stays in design coordinates.
    print_rotation_deg: tuple[float, float, float] = (0.0, 0.0, 0.0)
    # Set when a part is intentionally more than one body, such as a chain link pair.
    allow_separate_bodies: bool = False

    def __post_init__(self) -> None:
        self.name = sanitize_name(self.name)


@dataclass
class Design:
    """A complete, reproducible model."""

    name: str
    parts: list[Component]
    description: str = ""
    parameters: dict[str, Any] = field(default_factory=dict)
    print_orientation: str = "Largest flat face on the bed, Z up."
    recommended_material: str = "pla"
    structural: bool = False
    section: bool = True
    exploded_mm: dict[str, tuple[float, float, float]] = field(default_factory=dict)
    min_clearance_mm: float | None = None
    assumptions: list[str] = field(default_factory=list)
    usage: str = ""
    project_type: str = "parametric"
    # Pairs that are allowed to touch or overlap up to contact_overlap_mm3.
    intentional_contacts: list[tuple[str, str]] = field(default_factory=list)
    contact_overlap_mm3: float = 5.0

    def printable_parts(self) -> list[Component]:
        return [part for part in self.parts if part.printable]

    def material_keys(self) -> list[str]:
        keys: list[str] = []
        for part in self.printable_parts():
            if part.material not in keys:
                keys.append(part.material)
        return keys


def sanitize_name(name: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in name.strip())
    cleaned = cleaned.strip("_")
    if not cleaned:
        raise ValueError("A part name cannot be empty.")
    return cleaned
