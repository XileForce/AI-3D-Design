"""Functional checks whose expected values are supplied, not measured off the finished solid.

Each requirement names the part and the size or point the design is supposed to
have. The check then asks the CAD solid whether that statement is true.
Clearance belongs to one named interface. An intended contact is not reported
as an accidental interference.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from studio.design import Design


@dataclass(frozen=True)
class HoleRequirement:
    part: str
    diameter: float
    center: tuple[float, float, float]
    name: str = "hole"
    axis: tuple[float, float, float] = (0.0, 0.0, 1.0)
    tolerance_mm: float = 0.2


@dataclass(frozen=True)
class MountingPattern:
    part: str
    diameter: float
    centers: tuple[tuple[float, float, float], ...]
    name: str = "mounting_pattern"
    axis: tuple[float, float, float] = (0.0, 0.0, 1.0)
    tolerance_mm: float = 0.2


@dataclass(frozen=True)
class SocketRequirement:
    part: str
    origin: tuple[float, float, float]
    size: tuple[float, float, float]
    name: str = "socket"
    wall_mm: float | None = None


@dataclass(frozen=True)
class InterfaceClearance:
    """Sliding or assembly gap for one pair. It does not apply to other pairs."""

    part_a: str
    part_b: str
    clearance_mm: float
    name: str
    tolerance_mm: float = 0.05


@dataclass(frozen=True)
class IntendedContact:
    part_a: str
    part_b: str
    max_overlap_mm3: float
    name: str


@dataclass(frozen=True)
class UnintendedInterference:
    part_a: str
    part_b: str
    name: str = "interference"
    max_overlap_mm3: float = 0.01


@dataclass(frozen=True)
class MatingAlignment:
    pin_part: str
    socket_part: str
    pin_point: tuple[float, float, float]
    socket_point: tuple[float, float, float]
    max_offset_mm: float
    name: str = "alignment"


@dataclass(frozen=True)
class InsertionDirection:
    moving_part: str
    receiving_part: str
    direction: tuple[float, float, float]
    entry: tuple[float, float, float]
    seated: tuple[float, float, float]
    name: str = "insertion"


@dataclass(frozen=True)
class Connectivity:
    """Named parts that must be joined by a clearance, contact, or alignment requirement."""

    name: str
    parts: tuple[str, ...]


def check_functional_requirements(design: Design, report: Any) -> None:
    requirements = tuple(getattr(design, "functional_requirements", ()) or ())
    if not requirements:
        return
    shapes = {part.name: part.shape for part in design.parts}
    for requirement in requirements:
        _check_one(requirement, requirements, shapes, report)


def _check_one(requirement: Any, requirements: tuple[Any, ...], shapes: dict[str, Any], report: Any) -> None:
    if isinstance(requirement, HoleRequirement):
        _hole(requirement, shapes, report, requirement.name)
    elif isinstance(requirement, MountingPattern):
        if len(requirement.centers) < 2:
            report.add(f"functional:{requirement.name}", "fail", "verified", "A mounting pattern needs at least two hole centers.", critical=True)
            return
        for index, center in enumerate(requirement.centers, start=1):
            _hole(
                HoleRequirement(
                    requirement.part,
                    requirement.diameter,
                    center,
                    axis=requirement.axis,
                    tolerance_mm=requirement.tolerance_mm,
                ),
                shapes,
                report,
                f"{requirement.name}:{index}",
            )
    elif isinstance(requirement, SocketRequirement):
        _socket(requirement, shapes, report)
    elif isinstance(requirement, InterfaceClearance):
        _clearance(requirement, requirements, shapes, report)
    elif isinstance(requirement, IntendedContact):
        _contact(requirement, shapes, report)
    elif isinstance(requirement, UnintendedInterference):
        _interference(requirement, shapes, report)
    elif isinstance(requirement, MatingAlignment):
        _alignment(requirement, shapes, report)
    elif isinstance(requirement, InsertionDirection):
        _insertion(requirement, shapes, report)
    elif isinstance(requirement, Connectivity):
        _connectivity(requirement, requirements, shapes, report)
    else:
        report.add(
            "functional:unknown",
            "fail",
            "verified",
            f"{type(requirement).__name__} is not a functional requirement.",
            critical=True,
        )


def _shape(shapes: dict[str, Any], part: str, report: Any, name: str) -> Any | None:
    shape = shapes.get(part)
    if shape is None:
        known = ", ".join(sorted(shapes)) or "(none)"
        report.add(
            f"functional:{name}",
            "fail",
            "verified",
            f"Part '{part}' is not in this design. Parts: {known}.",
            critical=True,
        )
    return shape


def _hole(requirement: HoleRequirement, shapes: dict[str, Any], report: Any, name: str) -> None:
    shape = _shape(shapes, requirement.part, report, name)
    if shape is None:
        return
    if requirement.diameter <= 0 or requirement.tolerance_mm <= 0 or requirement.tolerance_mm >= requirement.diameter / 2:
        report.add(
            f"functional:{name}",
            "fail",
            "verified",
            "Hole diameter must be positive and the tolerance must be smaller than the radius.",
            critical=True,
        )
        return
    try:
        radial = _perpendicular(requirement.axis)
    except ValueError as exc:
        report.add(f"functional:{name}", "fail", "verified", str(exc), critical=True)
        return
    radius = requirement.diameter / 2.0
    center = requirement.center
    inner = _add(center, _scale(radial, radius - requirement.tolerance_mm))
    outer = _add(center, _scale(radial, radius + requirement.tolerance_mm))
    open_center = not _contains(shape, center)
    open_inner = not _contains(shape, inner)
    wall = _contains(shape, outer)
    if open_center and open_inner and wall:
        report.add(
            f"functional:{name}",
            "pass",
            "verified",
            (
                f"{requirement.part} is open at { _fmt(center) } through diameter {requirement.diameter:g} mm "
                f"and solid {requirement.tolerance_mm:g} mm outside that radius. "
                "The expected center and diameter were supplied, not measured from the solid."
            ),
        )
        return
    report.add(
        f"functional:{name}",
        "fail",
        "verified",
        (
            f"{requirement.part} does not have a {requirement.diameter:g} mm hole at { _fmt(center) }. "
            f"Center open={open_center}, inner open={open_inner}, wall present={wall}."
        ),
        critical=True,
    )


def _socket(requirement: SocketRequirement, shapes: dict[str, Any], report: Any) -> None:
    shape = _shape(shapes, requirement.part, report, requirement.name)
    if shape is None:
        return
    if any(value <= 0 for value in requirement.size):
        report.add(f"functional:{requirement.name}", "fail", "verified", "Socket size must be positive on every axis.", critical=True)
        return
    origin = requirement.origin
    size = requirement.size
    center = _add(origin, _scale(size, 0.5))
    inset = 0.15
    samples = [center]
    for axis in range(3):
        toward_min = list(center)
        toward_max = list(center)
        toward_min[axis] = origin[axis] + inset
        toward_max[axis] = origin[axis] + size[axis] - inset
        samples.append(tuple(toward_min))
        samples.append(tuple(toward_max))
    blocked = [point for point in samples if _contains(shape, point)]
    if blocked:
        report.add(
            f"functional:{requirement.name}",
            "fail",
            "verified",
            f"The stated {size[0]:g} x {size[1]:g} x {size[2]:g} mm socket on {requirement.part} is blocked at { _fmt(blocked[0]) }.",
            critical=True,
        )
        return
    if requirement.wall_mm is not None and requirement.wall_mm > 0:
        missing = []
        for axis in range(3):
            for sign, face in ((-1, origin[axis] - requirement.wall_mm * 0.5), (1, origin[axis] + size[axis] + requirement.wall_mm * 0.5)):
                point = list(center)
                point[axis] = face
                if not _contains(shape, tuple(point)):
                    missing.append(tuple(point))
                del sign
        if missing:
            report.add(
                f"functional:{requirement.name}",
                "fail",
                "verified",
                f"The socket wall is missing at { _fmt(missing[0]) }. The stated socket is larger than the solid around it.",
                critical=True,
            )
            return
    report.add(
        f"functional:{requirement.name}",
        "pass",
        "verified",
        f"{requirement.part} is empty across the stated socket {size[0]:g} x {size[1]:g} x {size[2]:g} mm at { _fmt(origin) }.",
    )


def _clearance(requirement: InterfaceClearance, requirements: tuple[Any, ...], shapes: dict[str, Any], report: Any) -> None:
    if _pair_has(requirements, IntendedContact, requirement.part_a, requirement.part_b):
        report.add(
            f"functional:{requirement.name}",
            "fail",
            "verified",
            f"{requirement.name} declares both a clearance and an intended contact. Use one relationship for this pair.",
            critical=True,
        )
        return
    left = _shape(shapes, requirement.part_a, report, requirement.name)
    right = _shape(shapes, requirement.part_b, report, requirement.name)
    if left is None or right is None:
        return
    overlap = _overlap(left, right)
    if overlap is None:
        report.add(f"functional:{requirement.name}", "skipped", "skipped", "Exact intersection could not be computed. This was not treated as a pass.", critical=True)
        return
    if overlap > 0.01:
        report.add(
            f"functional:{requirement.name}",
            "fail",
            "verified",
            (
                f"{requirement.part_a} and {requirement.part_b} overlap by {overlap:.3f} mm^3. "
                f"Interface '{requirement.name}' requires {requirement.clearance_mm:g} mm clearance, not contact."
            ),
            critical=True,
        )
        return
    gap = float(left.distance(right))
    if gap + requirement.tolerance_mm < requirement.clearance_mm:
        report.add(
            f"functional:{requirement.name}",
            "fail",
            "verified",
            (
                f"Interface '{requirement.name}' measures {gap:.3f} mm between {requirement.part_a} and {requirement.part_b}. "
                f"That interface requires {requirement.clearance_mm:g} mm. Other interfaces are not part of this check."
            ),
            critical=True,
        )
        return
    report.add(
        f"functional:{requirement.name}",
        "pass",
        "verified",
        f"Interface '{requirement.name}' gap is {gap:.3f} mm; required {requirement.clearance_mm:g} mm.",
    )


def _contact(requirement: IntendedContact, shapes: dict[str, Any], report: Any) -> None:
    left = _shape(shapes, requirement.part_a, report, requirement.name)
    right = _shape(shapes, requirement.part_b, report, requirement.name)
    if left is None or right is None:
        return
    overlap = _overlap(left, right)
    if overlap is None:
        report.add(f"functional:{requirement.name}", "skipped", "skipped", "Exact contact volume could not be computed. This was not treated as a pass.", critical=True)
        return
    if overlap > requirement.max_overlap_mm3:
        report.add(
            f"functional:{requirement.name}",
            "fail",
            "verified",
            (
                f"Intended contact '{requirement.name}' overlaps {overlap:.3f} mm^3, "
                f"above the stated allowance {requirement.max_overlap_mm3:g} mm^3."
            ),
            critical=True,
        )
        return
    if overlap <= 0 and float(left.distance(right)) > 0.05:
        report.add(
            f"functional:{requirement.name}",
            "warn",
            "verified",
            f"Intended contact '{requirement.name}' is not touching. The gap is {float(left.distance(right)):.3f} mm.",
        )
        return
    report.add(
        f"functional:{requirement.name}",
        "pass",
        "verified",
        f"Intended contact '{requirement.name}' overlaps {overlap:.3f} mm^3, within {requirement.max_overlap_mm3:g} mm^3. This is not an accidental interference.",
    )


def _interference(requirement: UnintendedInterference, shapes: dict[str, Any], report: Any) -> None:
    left = _shape(shapes, requirement.part_a, report, requirement.name)
    right = _shape(shapes, requirement.part_b, report, requirement.name)
    if left is None or right is None:
        return
    overlap = _overlap(left, right)
    if overlap is None:
        report.add(f"functional:{requirement.name}", "skipped", "skipped", "Exact interference could not be computed. This was not treated as a pass.", critical=True)
        return
    if overlap > requirement.max_overlap_mm3:
        report.add(
            f"functional:{requirement.name}",
            "fail",
            "verified",
            f"Unintended interference between {requirement.part_a} and {requirement.part_b} is {overlap:.3f} mm^3.",
            critical=True,
        )
        return
    report.add(
        f"functional:{requirement.name}",
        "pass",
        "verified",
        f"No unintended interference between {requirement.part_a} and {requirement.part_b} ({overlap:.3f} mm^3).",
    )


def _alignment(requirement: MatingAlignment, shapes: dict[str, Any], report: Any) -> None:
    pin = _shape(shapes, requirement.pin_part, report, requirement.name)
    socket = _shape(shapes, requirement.socket_part, report, requirement.name)
    if pin is None or socket is None:
        return
    offset = _length(_sub(requirement.pin_point, requirement.socket_point))
    pin_ok = _contains(pin, requirement.pin_point)
    socket_open = not _contains(socket, requirement.socket_point)
    aligned = offset <= requirement.max_offset_mm
    if pin_ok and socket_open and aligned:
        report.add(
            f"functional:{requirement.name}",
            "pass",
            "verified",
            f"Pin point is inside {requirement.pin_part}, socket point is open, and the offset is {offset:.3f} mm.",
        )
        return
    report.add(
        f"functional:{requirement.name}",
        "fail",
        "verified",
        (
            f"Alignment '{requirement.name}' failed. Pin material={pin_ok}, socket open={socket_open}, "
            f"offset {offset:.3f} mm versus {requirement.max_offset_mm:g} mm."
        ),
        critical=True,
    )


def _insertion(requirement: InsertionDirection, shapes: dict[str, Any], report: Any) -> None:
    moving = _shape(shapes, requirement.moving_part, report, requirement.name)
    receiving = _shape(shapes, requirement.receiving_part, report, requirement.name)
    if moving is None or receiving is None:
        return
    try:
        direction = _unit(requirement.direction)
    except ValueError:
        report.add(f"functional:{requirement.name}", "fail", "verified", "Insertion direction must be a non-zero vector.", critical=True)
        return
    travel = _sub(requirement.seated, requirement.entry)
    try:
        travel_hat = _unit(travel)
    except ValueError:
        report.add(f"functional:{requirement.name}", "fail", "verified", "Entry and seated points must be different.", critical=True)
        return
    if _dot(direction, travel_hat) < 0.99:
        report.add(
            f"functional:{requirement.name}",
            "fail",
            "verified",
            "The stated insertion direction does not point from the entry point to the seated point.",
            critical=True,
        )
        return
    midpoint = _add(requirement.entry, _scale(travel, 0.5))
    entry_clear = not _contains(receiving, requirement.entry)
    path_clear = not _contains(receiving, midpoint)
    seated_open = not _contains(receiving, requirement.seated)
    moving_arrives = _contains(moving, requirement.seated)
    if entry_clear and path_clear and seated_open and moving_arrives:
        report.add(
            f"functional:{requirement.name}",
            "pass",
            "verified",
            f"{requirement.moving_part} can follow the stated direction into an open seat in {requirement.receiving_part}.",
        )
        return
    report.add(
        f"functional:{requirement.name}",
        "fail",
        "verified",
        (
            f"Insertion path is blocked or does not arrive. Entry clear={entry_clear}, midpoint clear={path_clear}, "
            f"seat open={seated_open}, moving part at seat={moving_arrives}."
        ),
        critical=True,
    )


def _connectivity(requirement: Connectivity, requirements: tuple[Any, ...], shapes: dict[str, Any], report: Any) -> None:
    if len(requirement.parts) < 2:
        report.add(f"functional:{requirement.name}", "fail", "verified", "A connection needs at least two parts.", critical=True)
        return
    missing_parts = [part for part in requirement.parts if part not in shapes]
    if missing_parts:
        report.add(
            f"functional:{requirement.name}",
            "fail",
            "verified",
            f"Connection '{requirement.name}' names missing parts: {', '.join(missing_parts)}.",
            critical=True,
        )
        return
    gaps = []
    for left, right in zip(requirement.parts, requirement.parts[1:]):
        linked = any(
            _pair_has(requirements, kind, left, right)
            for kind in (InterfaceClearance, IntendedContact, MatingAlignment)
        )
        if not linked:
            gaps.append(f"{left} and {right}")
    if gaps:
        report.add(
            f"functional:{requirement.name}",
            "fail",
            "verified",
            "Connection '{name}' has no clearance, contact, or alignment requirement for {pairs}.".format(
                name=requirement.name,
                pairs=", ".join(gaps),
            ),
            critical=True,
        )
        return
    report.add(
        f"functional:{requirement.name}",
        "pass",
        "verified",
        f"Connection '{requirement.name}' has a separate requirement for each joined pair.",
    )


def _pair_has(requirements: tuple[Any, ...], kind: type, left: str, right: str) -> bool:
    wanted = {left, right}
    for item in requirements:
        if not isinstance(item, kind):
            continue
        if {getattr(item, "part_a", getattr(item, "pin_part", None)), getattr(item, "part_b", getattr(item, "socket_part", None))} == wanted:
            return True
    return False


def _overlap(left: Any, right: Any) -> float | None:
    try:
        common = left.intersect(right)
    except Exception:
        return None
    if common is None or (hasattr(common, "__len__") and len(common) == 0):
        return 0.0
    try:
        return abs(float(common.volume))
    except Exception:
        solids = list(getattr(common, "solids", lambda: [])())
        if not solids:
            return 0.0
        try:
            return abs(sum(float(solid.volume) for solid in solids))
        except Exception:
            return None


def _contains(shape: Any, point: tuple[float, float, float]) -> bool:
    try:
        return bool(shape.is_inside(point))
    except Exception:
        return any(bool(solid.is_inside(point)) for solid in shape.solids())


def _perpendicular(axis: tuple[float, float, float]) -> tuple[float, float, float]:
    unit = _unit(axis)
    helper = (1.0, 0.0, 0.0) if abs(unit[2]) > 0.9 else (0.0, 0.0, 1.0)
    return _unit(_cross(unit, helper))


def _unit(vector: tuple[float, float, float]) -> tuple[float, float, float]:
    length = _length(vector)
    if length < 1e-9:
        raise ValueError("Direction vector must be non-zero.")
    return _scale(vector, 1.0 / length)


def _length(vector: tuple[float, float, float]) -> float:
    return math.sqrt(_dot(vector, vector))


def _dot(left: tuple[float, float, float], right: tuple[float, float, float]) -> float:
    return left[0] * right[0] + left[1] * right[1] + left[2] * right[2]


def _cross(left: tuple[float, float, float], right: tuple[float, float, float]) -> tuple[float, float, float]:
    return (
        left[1] * right[2] - left[2] * right[1],
        left[2] * right[0] - left[0] * right[2],
        left[0] * right[1] - left[1] * right[0],
    )


def _add(left: tuple[float, float, float], right: tuple[float, float, float]) -> tuple[float, float, float]:
    return (left[0] + right[0], left[1] + right[1], left[2] + right[2])


def _sub(left: tuple[float, float, float], right: tuple[float, float, float]) -> tuple[float, float, float]:
    return (left[0] - right[0], left[1] - right[1], left[2] - right[2])


def _scale(vector: tuple[float, float, float], factor: float) -> tuple[float, float, float]:
    return (vector[0] * factor, vector[1] * factor, vector[2] * factor)


def _fmt(point: tuple[float, float, float]) -> str:
    return f"({point[0]:.2f}, {point[1]:.2f}, {point[2]:.2f})"
