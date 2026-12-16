"""Fit features with explicit millimeters, clearances, and evidence labels.

Primitives that already live in ``components.features`` stay there. This module
adds the features those primitives do not cover and wraps the existing gusset
with bounds and an evidence label. Dimensions are millimeters. Fit-critical
sizes are arguments: this module does not pick a universal insert, nut, or
screw. Snap force, hinge life, and load ratings are not calculated. A later
structural check can sit beside ``evidence_class``; it must not turn a
geometric feature into a load rating.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import build123d as bd

from components.features import reinforcing_gusset
from studio.geometry import safe_fillet

MIN_STRUCTURAL_WALL_MM = 1.2
DEFAULT_WALL_MM = 2.4
DEFAULT_SLIDING_CLEARANCE_MM = 0.25
SUPPORT_LIMIT_FROM_HORIZONTAL_DEG = 40.0

_STARTING_CLEARANCE = (
    "0.25 mm per side is a starting sliding clearance for PLA, not a measured fit on this filament."
)
_NO_LOAD = "This is geometric reinforcement only. It is not a load rating."
_UNVERIFIED_STRENGTH = (
    "Strength, fatigue life, and retention are unverified until a physical test or an engineering calculation.",
)

FEATURE_PARAMETERS: dict[str, tuple[str, ...]] = {
    "heat_set_insert_boss": ("insert_hole_diameter", "insert_length"),
    "captive_hex_nut_pocket": ("across_flats", "thickness"),
    "counterbored_hole": ("through_diameter", "counterbore_diameter", "counterbore_depth", "hole_depth"),
    "countersunk_hole": ("through_diameter", "head_diameter", "head_angle_deg", "hole_depth"),
    "sliding_dovetail": ("neck_width", "height", "flank_angle_deg", "length"),
    "keyed_alignment_pin": ("pin_diameter", "pin_length", "key_width", "key_height", "key_length"),
    "keyed_alignment_socket": ("pin_diameter", "pin_length", "key_width", "key_height", "key_length"),
    "structural_rib": ("length", "height", "thickness"),
    "structural_gusset": ("length", "height", "thickness"),
    "support_conscious_chamfer": ("horizontal_run", "vertical_rise", "thickness"),
    "removable_enclosure_lid": ("opening_length", "opening_width", "wall", "lid_thickness", "lip_height"),
    "snap_fit_connector": ("beam_length", "beam_width", "beam_thickness", "hook_length", "hook_depth"),
    "modular_assembly_interface": (
        "pin_diameter",
        "pin_length",
        "key_width",
        "key_height",
        "key_length",
        "pitch",
        "count",
        "plate_thickness",
    ),
}


@dataclass(frozen=True)
class FeatureResult:
    """One constructed feature plus the assumptions a caller must keep visible."""

    name: str
    shape: Any
    role: str
    units: str
    dimensions_mm: dict[str, float]
    clearances_mm: dict[str, float]
    parameter_bounds: dict[str, str]
    manufacturing_assumptions: tuple[str, ...]
    unverified: tuple[str, ...]
    example: str
    mates: dict[str, Any] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()
    clearance_source: str = "caller"
    evidence_class: str = "geometric"
    load_rating: str = "none"

    def __post_init__(self) -> None:
        if self.units != "mm":
            raise ValueError("Feature dimensions are millimeters.")
        if self.evidence_class == "geometric" and self.load_rating != "none":
            raise ValueError("A geometric feature cannot carry a load rating.")
        if self.role not in {"solid", "cutter", "pair"}:
            raise ValueError("role must be solid, cutter, or pair.")


def _positive(name: str, value: float, *, minimum: float = 0.0) -> float:
    number = float(value)
    if not math.isfinite(number) or number <= minimum:
        raise ValueError(f"{name} must be greater than {minimum:g} mm.")
    return number


def _non_negative(name: str, value: float) -> float:
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"{name} cannot be negative.")
    return number


def _wall(name: str, value: float) -> float:
    number = _positive(name, value)
    if number < MIN_STRUCTURAL_WALL_MM - 1e-9:
        raise ValueError(
            f"{name} is {number:.2f} mm. Anything that has to hold together needs at least {MIN_STRUCTURAL_WALL_MM:.1f} mm."
        )
    return number


def _clearance(name: str, value: float | None) -> tuple[float, str, tuple[str, ...]]:
    if value is None:
        return DEFAULT_SLIDING_CLEARANCE_MM, "starting_assumption", (_STARTING_CLEARANCE,)
    number = _non_negative(name, value)
    note = "Caller supplied this clearance. It is still a starting value until a test print confirms the fit."
    if number == 0:
        note = "Zero clearance will not slide on an FDM print. Confirm this interference on a test piece."
    return number, "caller", (note,)


def _result(
    name: str,
    shape: Any,
    *,
    role: str,
    dimensions: dict[str, float],
    clearances: dict[str, float],
    bounds: dict[str, str],
    assumptions: tuple[str, ...],
    unverified: tuple[str, ...],
    example: str,
    mates: dict[str, Any] | None = None,
    warnings: list[str] | None = None,
    clearance_source: str = "caller",
) -> FeatureResult:
    return FeatureResult(
        name=name,
        shape=shape,
        role=role,
        units="mm",
        dimensions_mm={key: float(value) for key, value in dimensions.items()},
        clearances_mm={key: float(value) for key, value in clearances.items()},
        parameter_bounds=bounds,
        manufacturing_assumptions=assumptions,
        unverified=unverified,
        example=example,
        mates=dict(mates or {}),
        warnings=tuple(warnings or ()),
        clearance_source=clearance_source,
    )


def _span(shape: Any) -> tuple[float, float, float]:
    size = shape.bounding_box().size
    return (float(size.X), float(size.Y), float(size.Z))


def _extruded_polygon(points: list[tuple[float, float]], length: float, *, plane: Any) -> bd.Shape:
    with bd.BuildPart() as part:
        with bd.BuildSketch(plane):
            with bd.BuildLine():
                bd.Polyline(*points, close=True)
            bd.make_face()
        bd.extrude(amount=length)
    return part.part


def heat_set_insert_boss(
    insert_hole_diameter: float,
    insert_length: float,
    *,
    wall_thickness: float = DEFAULT_WALL_MM,
    floor_thickness: float = MIN_STRUCTURAL_WALL_MM,
    lead_in: float = 0.0,
) -> FeatureResult:
    """Blind boss for a heat-set insert. The hole diameter comes from the insert maker.

    Example::

        heat_set_insert_boss(insert_hole_diameter=4.0, insert_length=5.8, wall_thickness=2.4)
    """
    hole = _positive("insert_hole_diameter", insert_hole_diameter)
    length = _positive("insert_length", insert_length)
    wall = _wall("wall_thickness", wall_thickness)
    floor = _wall("floor_thickness", floor_thickness)
    lead = _non_negative("lead_in", lead_in)
    if lead >= length:
        raise ValueError("lead_in must be shorter than insert_length.")
    outer = hole + 2.0 * wall
    height = length + floor
    boss = bd.Cylinder(outer / 2.0, height, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    bore = bd.Pos(0, 0, floor) * bd.Cylinder(
        hole / 2.0,
        length + 0.05,
        align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
    )
    shape = boss - bore
    if lead > 0:
        flare = bd.Pos(0, 0, height - lead) * bd.Cone(
            hole / 2.0,
            hole / 2.0 + lead,
            lead,
            align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
        )
        shape = shape - flare
    return _result(
        "heat_set_insert_boss",
        shape,
        role="solid",
        dimensions={
            "insert_hole_diameter": hole,
            "insert_length": length,
            "wall_thickness": wall,
            "floor_thickness": floor,
            "outer_diameter": outer,
            "height": height,
            "lead_in": lead,
        },
        clearances={},
        bounds={
            "insert_hole_diameter": "required, from the insert manufacturer; no universal size is assumed",
            "insert_length": "required, from the insert manufacturer",
            "wall_thickness": f">= {MIN_STRUCTURAL_WALL_MM:.1f} mm",
            "floor_thickness": f">= {MIN_STRUCTURAL_WALL_MM:.1f} mm",
        },
        assumptions=(
            "Print the boss axis vertical. The hole is the maker's recommended printed diameter, with no extra allowance added here.",
            "A lead-in only guides the iron. It does not change the recommended hole.",
        ),
        unverified=("Pull-out and torque strength are unverified until a physical test.",),
        example="heat_set_insert_boss(insert_hole_diameter=4.0, insert_length=5.8, wall_thickness=2.4)",
    )


def captive_hex_nut_pocket(
    across_flats: float,
    thickness: float,
    *,
    clearance_per_side: float | None = None,
    side_entry: bool = True,
) -> FeatureResult:
    """Hex cavity sized from the nut in hand. Subtract ``shape`` from the host wall.

    Example::

        captive_hex_nut_pocket(across_flats=5.5, thickness=2.4, clearance_per_side=0.25)
    """
    flats = _positive("across_flats", across_flats)
    thick = _positive("thickness", thickness)
    clearance, source, notes = _clearance("clearance_per_side", clearance_per_side)
    pocket_flats = flats + 2.0 * clearance
    depth = thick + clearance
    with bd.BuildPart() as pocket:
        with bd.BuildSketch(bd.Plane.XY):
            bd.RegularPolygon(radius=pocket_flats / 2.0, side_count=6, major_radius=False)
        bd.extrude(amount=depth)
    shape = pocket.part
    if side_entry:
        slot = bd.Pos(0, pocket_flats / 4.0, 0) * bd.Box(
            pocket_flats,
            pocket_flats / 2.0 + clearance,
            depth,
            align=(bd.Align.CENTER, bd.Align.MIN, bd.Align.MIN),
        )
        shape = shape + slot
    return _result(
        "captive_hex_nut_pocket",
        shape,
        role="cutter",
        dimensions={"across_flats": flats, "thickness": thick, "pocket_across_flats": pocket_flats, "depth": depth},
        clearances={"clearance_per_side": clearance, "axial_clearance": clearance},
        bounds={
            "across_flats": "required measurement of the actual nut; no ISO size is assumed",
            "thickness": "required nut thickness",
            "clearance_per_side": ">= 0 mm; 0.25 mm is only a starting assumption",
        },
        assumptions=notes + ("The pocket is a cutter. Side entry lets the nut slide in before the bolt closes it.",),
        unverified=("Nut retention under vibration is unverified until a physical test.",),
        example="captive_hex_nut_pocket(across_flats=5.5, thickness=2.4, clearance_per_side=0.25)",
        clearance_source=source,
    )


def counterbored_hole(
    through_diameter: float,
    counterbore_diameter: float,
    counterbore_depth: float,
    hole_depth: float,
) -> FeatureResult:
    """Cutter for a counterbored hole. Place Z=0 at the bottom of the hole.

    Example::

        counterbored_hole(through_diameter=3.4, counterbore_diameter=6.5, counterbore_depth=3.2, hole_depth=8.0)
    """
    through = _positive("through_diameter", through_diameter)
    counter = _positive("counterbore_diameter", counterbore_diameter)
    cb_depth = _positive("counterbore_depth", counterbore_depth)
    depth = _positive("hole_depth", hole_depth)
    if counter <= through:
        raise ValueError("counterbore_diameter must be larger than through_diameter.")
    if cb_depth >= depth:
        raise ValueError("counterbore_depth must be shorter than hole_depth so a through section remains.")
    stem = bd.Cylinder(through / 2.0, depth, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    head = bd.Pos(0, 0, depth - cb_depth) * bd.Cylinder(
        counter / 2.0,
        cb_depth,
        align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
    )
    return _result(
        "counterbored_hole",
        stem + head,
        role="cutter",
        dimensions={
            "through_diameter": through,
            "counterbore_diameter": counter,
            "counterbore_depth": cb_depth,
            "hole_depth": depth,
        },
        clearances={},
        bounds={
            "through_diameter": "required; use a printed clearance, not a machined chart, if the hole is FDM",
            "counterbore_diameter": "must be larger than through_diameter",
            "counterbore_depth": "shorter than hole_depth",
        },
        assumptions=(
            "Vertical holes hold size better than horizontal holes.",
            "No screw size is assumed. Both diameters are the caller's.",
        ),
        unverified=("Clamp load and screw-head seating are unverified until a physical test.",),
        example="counterbored_hole(through_diameter=3.4, counterbore_diameter=6.5, counterbore_depth=3.2, hole_depth=8.0)",
    )


def countersunk_hole(
    through_diameter: float,
    head_diameter: float,
    head_angle_deg: float,
    hole_depth: float,
) -> FeatureResult:
    """Cutter for a countersunk hole. ``head_angle_deg`` is the included angle.

    Example::

        countersunk_hole(through_diameter=3.4, head_diameter=6.5, head_angle_deg=90, hole_depth=8.0)
    """
    through = _positive("through_diameter", through_diameter)
    head = _positive("head_diameter", head_diameter)
    depth = _positive("hole_depth", hole_depth)
    angle = float(head_angle_deg)
    if not math.isfinite(angle) or angle <= 20.0 or angle >= 160.0:
        raise ValueError("head_angle_deg must be the fastener's included angle, between 20 and 160 degrees.")
    if head <= through:
        raise ValueError("head_diameter must be larger than through_diameter.")
    cone_height = ((head - through) / 2.0) / math.tan(math.radians(angle) / 2.0)
    if cone_height >= depth:
        raise ValueError(
            f"The {angle:g} degree head needs {cone_height:.2f} mm of depth, which is not shorter than hole_depth {depth:.2f} mm."
        )
    stem_length = depth - cone_height
    stem = bd.Cylinder(through / 2.0, stem_length, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    cone = bd.Pos(0, 0, stem_length) * bd.Cone(
        through / 2.0,
        head / 2.0,
        cone_height,
        align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
    )
    return _result(
        "countersunk_hole",
        stem + cone,
        role="cutter",
        dimensions={
            "through_diameter": through,
            "head_diameter": head,
            "head_angle_deg": angle,
            "hole_depth": depth,
            "cone_height": cone_height,
        },
        clearances={},
        bounds={
            "head_angle_deg": "required included angle from the fastener; 82 and 90 are not assumed",
            "head_diameter": "must be larger than through_diameter",
        },
        assumptions=("No countersink angle is assumed. Vertical orientation holds the through hole more closely.",),
        unverified=("Head seating and clamp load are unverified until a physical test.",),
        example="countersunk_hole(through_diameter=3.4, head_diameter=6.5, head_angle_deg=90, hole_depth=8.0)",
    )


def _dovetail_profile(neck: float, height: float, flank_deg: float, width_grow: float) -> tuple[list[tuple[float, float]], float]:
    extra = height * math.tan(math.radians(flank_deg))
    base = neck + 2.0 * extra + width_grow
    top = neck + width_grow
    points = [(-base / 2.0, 0.0), (base / 2.0, 0.0), (top / 2.0, height), (-top / 2.0, height)]
    return points, base


def sliding_dovetail(
    neck_width: float,
    height: float,
    flank_angle_deg: float,
    length: float,
    *,
    clearance_per_side: float | None = None,
) -> FeatureResult:
    """Male slide plus a wider female cutter. The slide axis is the sketch normal.

    Example::

        sliding_dovetail(neck_width=8.0, height=4.0, flank_angle_deg=15, length=30.0, clearance_per_side=0.25)
    """
    neck = _positive("neck_width", neck_width)
    tall = _positive("height", height)
    length_mm = _positive("length", length)
    flank = float(flank_angle_deg)
    if not math.isfinite(flank) or flank <= 1.0 or flank >= 60.0:
        raise ValueError("flank_angle_deg must be between 1 and 60 degrees from vertical so the slide stays trapped.")
    clearance, source, notes = _clearance("clearance_per_side", clearance_per_side)
    male_pts, male_base = _dovetail_profile(neck, tall, flank, 0.0)
    female_pts, female_base = _dovetail_profile(neck, tall, flank, 2.0 * clearance)
    male = _extruded_polygon(male_pts, length_mm, plane=bd.Plane.XZ)
    female = _extruded_polygon(female_pts, length_mm + 2.0 * clearance, plane=bd.Plane.XZ)
    female_box = female.bounding_box()
    shift = -clearance - float(female_box.min.Y)
    female = bd.Pos(0, shift, 0) * female
    return _result(
        "sliding_dovetail",
        male,
        role="pair",
        dimensions={
            "neck_width": neck,
            "height": tall,
            "flank_angle_deg": flank,
            "length": length_mm,
            "male_base_width": male_base,
            "female_base_width": female_base,
        },
        clearances={"clearance_per_side": clearance, "end_clearance": clearance},
        bounds={
            "flank_angle_deg": "1 to 60 degrees from vertical",
            "clearance_per_side": ">= 0 mm across the width; 0.25 mm is only a starting assumption",
        },
        assumptions=notes
        + (
            "Print the slide axis vertical so the flanks are walls. A horizontal dovetail traps overhangs and needs a support plan.",
            "The female cutter is wider by the per-side clearance. That is not a measured fit.",
        ),
        unverified=(_UNVERIFIED_STRENGTH,),
        example="sliding_dovetail(neck_width=8.0, height=4.0, flank_angle_deg=15, length=30.0, clearance_per_side=0.25)",
        mates={"female_cutter": female},
        clearance_source=source,
    )


def _keyed_shapes(
    pin_diameter: float,
    pin_length: float,
    key_width: float,
    key_height: float,
    key_length: float,
    radial_clearance: float,
    axial_extra: float,
) -> tuple[bd.Shape, bd.Shape]:
    pin = bd.Cylinder(pin_diameter / 2.0, pin_length, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    key = bd.Pos(0, pin_diameter / 2.0 - 0.2, 0) * bd.Box(
        key_width,
        key_height + 0.2,
        key_length,
        align=(bd.Align.CENTER, bd.Align.MIN, bd.Align.MIN),
    )
    male = pin + key
    hole = bd.Cylinder(
        pin_diameter / 2.0 + radial_clearance,
        pin_length + axial_extra,
        align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
    )
    slot = bd.Pos(0, pin_diameter / 2.0 - 0.2, 0) * bd.Box(
        key_width + 2.0 * radial_clearance,
        key_height + radial_clearance + 0.2,
        pin_length + axial_extra,
        align=(bd.Align.CENTER, bd.Align.MIN, bd.Align.MIN),
    )
    return male, hole + slot


def keyed_alignment_pin(
    pin_diameter: float,
    pin_length: float,
    key_width: float,
    key_height: float,
    key_length: float,
    *,
    clearance_per_side: float | None = None,
) -> FeatureResult:
    """Round pin with one radial key. The socket cutter is ``mates['socket_cutter']``.

    Example::

        keyed_alignment_pin(pin_diameter=6, pin_length=8, key_width=2, key_height=1.2, key_length=6, clearance_per_side=0.25)
    """
    diameter = _positive("pin_diameter", pin_diameter)
    length = _positive("pin_length", pin_length)
    width = _positive("key_width", key_width)
    height = _positive("key_height", key_height)
    key_len = _positive("key_length", key_length)
    if key_len > length:
        raise ValueError("key_length cannot be longer than pin_length.")
    if width >= math.pi * diameter:
        raise ValueError("key_width must be narrower than the pin circumference.")
    clearance, source, notes = _clearance("clearance_per_side", clearance_per_side)
    male, cutter = _keyed_shapes(diameter, length, width, height, key_len, clearance, clearance)
    return _result(
        "keyed_alignment_pin",
        male,
        role="pair",
        dimensions={
            "pin_diameter": diameter,
            "pin_length": length,
            "key_width": width,
            "key_height": height,
            "key_length": key_len,
        },
        clearances={"clearance_per_side": clearance},
        bounds={
            "pin_diameter": "required",
            "key_width": "required, narrower than the pin circumference",
            "key_length": "required, no longer than pin_length",
        },
        assumptions=notes + ("Print the pin axis vertical. The key is a radial rib fused 0.2 mm into the pin.",),
        unverified=(_UNVERIFIED_STRENGTH,),
        example="keyed_alignment_pin(pin_diameter=6, pin_length=8, key_width=2, key_height=1.2, key_length=6, clearance_per_side=0.25)",
        mates={"socket_cutter": cutter},
        clearance_source=source,
    )


def keyed_alignment_socket(
    pin_diameter: float,
    pin_length: float,
    key_width: float,
    key_height: float,
    key_length: float,
    *,
    clearance_per_side: float | None = None,
) -> FeatureResult:
    """Cutter matching :func:`keyed_alignment_pin`.

    Example::

        keyed_alignment_socket(pin_diameter=6, pin_length=8, key_width=2, key_height=1.2, key_length=6)
    """
    pin = keyed_alignment_pin(
        pin_diameter,
        pin_length,
        key_width,
        key_height,
        key_length,
        clearance_per_side=clearance_per_side,
    )
    return _result(
        "keyed_alignment_socket",
        pin.mates["socket_cutter"],
        role="cutter",
        dimensions=dict(pin.dimensions_mm),
        clearances=dict(pin.clearances_mm),
        bounds=dict(pin.parameter_bounds),
        assumptions=pin.manufacturing_assumptions,
        unverified=pin.unverified,
        example="keyed_alignment_socket(pin_diameter=6, pin_length=8, key_width=2, key_height=1.2, key_length=6)",
        clearance_source=pin.clearance_source,
    )


def structural_rib(length: float, height: float, thickness: float, *, fillet_radius: float = 0.0) -> FeatureResult:
    """Straight wall rib on Z=0. A fillet is applied only when the kernel accepts it.

    Example::

        structural_rib(length=20, height=12, thickness=2.4, fillet_radius=0.8)
    """
    long = _positive("length", length)
    tall = _positive("height", height)
    thick = _wall("thickness", thickness)
    radius = _non_negative("fillet_radius", fillet_radius)
    shape = bd.Box(long, thick, tall, align=(bd.Align.MIN, bd.Align.CENTER, bd.Align.MIN))
    warnings: list[str] = []
    if radius > 0:
        shape = safe_fillet(shape, shape.edges().filter_by(bd.Axis.Z), radius, warnings, "structural rib")
    return _result(
        "structural_rib",
        shape,
        role="solid",
        dimensions={"length": long, "height": tall, "thickness": thick, "fillet_radius": radius},
        clearances={},
        bounds={"thickness": f">= {MIN_STRUCTURAL_WALL_MM:.1f} mm", "fillet_radius": ">= 0 mm"},
        assumptions=("Run the rib across the load path. Do not treat a thicker rib as a measured strength gain.",),
        unverified=(_NO_LOAD,),
        example="structural_rib(length=20, height=12, thickness=2.4, fillet_radius=0.8)",
        warnings=warnings,
    )


def structural_gusset(length: float, height: float, thickness: float) -> FeatureResult:
    """Right-triangular gusset wrapping the existing ``reinforcing_gusset`` primitive.

    Example::

        structural_gusset(length=16, height=12, thickness=2.4)
    """
    long = _positive("length", length)
    tall = _positive("height", height)
    thick = _wall("thickness", thickness)
    shape = reinforcing_gusset(long, tall, thick)
    return _result(
        "structural_gusset",
        shape,
        role="solid",
        dimensions={"length": long, "height": tall, "thickness": thick},
        clearances={},
        bounds={"thickness": f">= {MIN_STRUCTURAL_WALL_MM:.1f} mm"},
        assumptions=("The gusset sits on Z=0 and extends along +X and +Z. Place it where the wall meets the base.",),
        unverified=(_NO_LOAD,),
        example="structural_gusset(length=16, height=12, thickness=2.4)",
    )


def support_conscious_chamfer(horizontal_run: float, vertical_rise: float, thickness: float) -> FeatureResult:
    """Wedge that replaces a square corner with a face at least 40 degrees from horizontal.

    Example::

        support_conscious_chamfer(horizontal_run=6, vertical_rise=6, thickness=10)
    """
    run = _positive("horizontal_run", horizontal_run)
    rise = _positive("vertical_rise", vertical_rise)
    thick = _wall("thickness", thickness)
    angle = math.degrees(math.atan2(rise, run))
    if angle < SUPPORT_LIMIT_FROM_HORIZONTAL_DEG - 1e-6:
        raise ValueError(
            f"This face is {angle:.1f} degrees from horizontal. Faces under "
            f"{SUPPORT_LIMIT_FROM_HORIZONTAL_DEG:.0f} degrees need a support plan. Increase the rise or shorten the run."
        )
    shape = _extruded_polygon([(0.0, 0.0), (run, 0.0), (0.0, rise)], thick, plane=bd.Plane.XZ)
    return _result(
        "support_conscious_chamfer",
        shape,
        role="solid",
        dimensions={"horizontal_run": run, "vertical_rise": rise, "thickness": thick, "angle_from_horizontal_deg": angle},
        clearances={},
        bounds={"angle_from_horizontal_deg": f">= {SUPPORT_LIMIT_FROM_HORIZONTAL_DEG:.0f} degrees"},
        assumptions=(
            "The wedge is geometry that keeps the modeled face at or above the support threshold.",
            "It does not prove the sliced toolpath is support-free.",
        ),
        unverified=("Surface quality on the sloped face is unverified until a print.",),
        example="support_conscious_chamfer(horizontal_run=6, vertical_rise=6, thickness=10)",
    )


def removable_enclosure_lid(
    opening_length: float,
    opening_width: float,
    wall: float,
    lid_thickness: float,
    lip_height: float,
    *,
    clearance_per_side: float | None = None,
) -> FeatureResult:
    """Drop-in lid. The lip is smaller than the opening by the clearance. No snap is implied.

    Example::

        removable_enclosure_lid(opening_length=80, opening_width=50, wall=2.4, lid_thickness=2.4, lip_height=4, clearance_per_side=0.25)
    """
    opening_l = _positive("opening_length", opening_length)
    opening_w = _positive("opening_width", opening_width)
    wall_mm = _wall("wall", wall)
    lid_t = _wall("lid_thickness", lid_thickness)
    lip = _positive("lip_height", lip_height)
    clearance, source, notes = _clearance("clearance_per_side", clearance_per_side)
    if 2.0 * clearance >= min(opening_l, opening_w):
        raise ValueError("clearance_per_side consumes the opening. Reduce the clearance or enlarge the opening.")
    flange_l = opening_l + 2.0 * wall_mm
    flange_w = opening_w + 2.0 * wall_mm
    lip_l = opening_l - 2.0 * clearance
    lip_w = opening_w - 2.0 * clearance
    flange = bd.Box(flange_l, flange_w, lid_t, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    skirt = bd.Pos(0, 0, -lip) * bd.Box(lip_l, lip_w, lip, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    opening = bd.Pos(0, 0, -lip) * bd.Box(
        opening_l,
        opening_w,
        lip,
        align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN),
    )
    return _result(
        "removable_enclosure_lid",
        flange + skirt,
        role="pair",
        dimensions={
            "opening_length": opening_l,
            "opening_width": opening_w,
            "wall": wall_mm,
            "lid_thickness": lid_t,
            "lip_height": lip,
            "flange_length": flange_l,
            "flange_width": flange_w,
            "lip_length": lip_l,
            "lip_width": lip_w,
        },
        clearances={"clearance_per_side": clearance},
        bounds={
            "wall": f">= {MIN_STRUCTURAL_WALL_MM:.1f} mm",
            "clearance_per_side": "must leave a positive lip",
        },
        assumptions=notes
        + (
            "The flange sits on the wall. The lip drops into the opening. Retention is gravity or a separate fastener, not a snap.",
            "mates['opening_cutter'] is the opening the body should subtract.",
        ),
        unverified=("Lid retention and seam appearance are unverified until a physical test.",),
        example="removable_enclosure_lid(opening_length=80, opening_width=50, wall=2.4, lid_thickness=2.4, lip_height=4, clearance_per_side=0.25)",
        mates={"opening_cutter": opening},
        clearance_source=source,
    )


def snap_fit_connector(
    beam_length: float,
    beam_width: float,
    beam_thickness: float,
    hook_length: float,
    hook_depth: float,
    *,
    clearance_per_side: float | None = None,
) -> FeatureResult:
    """Cantilever hook and a keeper window. Force and cycle life are not calculated.

    Example::

        snap_fit_connector(beam_length=16, beam_width=6, beam_thickness=1.6, hook_length=3, hook_depth=1.2)
    """
    length = _positive("beam_length", beam_length)
    width = _positive("beam_width", beam_width)
    thick = _wall("beam_thickness", beam_thickness)
    hook_l = _positive("hook_length", hook_length)
    hook_d = _positive("hook_depth", hook_depth)
    if hook_l >= length:
        raise ValueError("hook_length must be shorter than beam_length so the beam can flex.")
    clearance, source, notes = _clearance("clearance_per_side", clearance_per_side)
    beam = bd.Box(length, width, thick, align=(bd.Align.MIN, bd.Align.CENTER, bd.Align.MIN))
    hook = _extruded_polygon(
        [
            (length - hook_l, thick),
            (length - hook_l, thick + hook_d),
            (length, thick),
        ],
        width,
        plane=bd.Plane.XZ,
    )
    # The profile extrude follows the sketch normal. Center it on the beam width.
    hook_box = hook.bounding_box()
    hook = bd.Pos(0, -float(hook_box.min.Y) - width / 2.0, 0) * hook
    window_w = width + 2.0 * clearance
    window_h = thick + 2.0 * clearance
    plate_t = max(DEFAULT_WALL_MM, hook_d)
    plate = bd.Pos(length + clearance, 0, -clearance) * bd.Box(
        plate_t,
        window_w + 2.0 * DEFAULT_WALL_MM,
        window_h + 2.0 * DEFAULT_WALL_MM,
        align=(bd.Align.MIN, bd.Align.CENTER, bd.Align.MIN),
    )
    window = bd.Pos(length + clearance - 0.05, 0, -clearance) * bd.Box(
        plate_t + 0.1,
        window_w,
        window_h,
        align=(bd.Align.MIN, bd.Align.CENTER, bd.Align.MIN),
    )
    return _result(
        "snap_fit_connector",
        beam + hook,
        role="pair",
        dimensions={
            "beam_length": length,
            "beam_width": width,
            "beam_thickness": thick,
            "hook_length": hook_l,
            "hook_depth": hook_d,
            "keeper_thickness": plate_t,
        },
        clearances={"clearance_per_side": clearance},
        bounds={"beam_thickness": f">= {MIN_STRUCTURAL_WALL_MM:.1f} mm", "hook_length": "shorter than beam_length"},
        assumptions=notes
        + (
            "The hook ramps on the free end and keeps a vertical face at the catch.",
            "mates['keeper'] is a window the beam can pass. It is not a measured retention force.",
        ),
        unverified=(
            "Snap force is not calculated.",
            "Cycle life and retention are unverified until a physical test.",
        ),
        example="snap_fit_connector(beam_length=16, beam_width=6, beam_thickness=1.6, hook_length=3, hook_depth=1.2)",
        mates={"keeper": plate - window},
        clearance_source=source,
    )


def modular_assembly_interface(
    pin_diameter: float,
    pin_length: float,
    key_width: float,
    key_height: float,
    key_length: float,
    pitch: float,
    count: int,
    plate_thickness: float,
    *,
    margin: float = DEFAULT_WALL_MM,
    clearance_per_side: float | None = None,
) -> FeatureResult:
    """Repeatable keyed pins on a plate, with a mating plate that has matching sockets.

    Example::

        modular_assembly_interface(pin_diameter=5, pin_length=4, key_width=1.6, key_height=1.2, key_length=3, pitch=16, count=2, plate_thickness=6)
    """
    copies = int(count)
    if copies < 1:
        raise ValueError("count must be at least 1.")
    spacing = _positive("pitch", pitch) if copies > 1 else _non_negative("pitch", pitch)
    if copies > 1 and spacing <= pin_diameter:
        raise ValueError("pitch must be larger than pin_diameter so neighboring pins do not overlap.")
    plate_t = _wall("plate_thickness", plate_thickness)
    edge = _wall("margin", margin)
    pin_length_mm = _positive("pin_length", pin_length)
    if plate_t < pin_length_mm + MIN_STRUCTURAL_WALL_MM:
        raise ValueError(
            f"plate_thickness must be at least pin_length + {MIN_STRUCTURAL_WALL_MM:.1f} mm so each socket keeps a floor."
        )
    pin = keyed_alignment_pin(
        pin_diameter,
        pin_length,
        key_width,
        key_height,
        key_length,
        clearance_per_side=clearance_per_side,
    )
    span = spacing * (copies - 1)
    plate_length = span + pin.dimensions_mm["pin_diameter"] + 2.0 * edge
    plate_width = pin.dimensions_mm["pin_diameter"] + 2.0 * pin.dimensions_mm["key_height"] + 2.0 * edge
    male_plate = bd.Box(plate_length, plate_width, plate_t, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    female_plate = bd.Box(plate_length, plate_width, plate_t, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    origin = -span / 2.0
    for index in range(copies):
        x_pos = origin + index * spacing
        placed_pin = bd.Pos(x_pos, 0, plate_t) * pin.shape
        placed_socket = bd.Pos(x_pos, 0, plate_t - pin_length_mm) * pin.mates["socket_cutter"]
        male_plate = male_plate + placed_pin
        female_plate = female_plate - placed_socket
    return _result(
        "modular_assembly_interface",
        male_plate,
        role="pair",
        dimensions={
            **pin.dimensions_mm,
            "pitch": spacing,
            "count": float(copies),
            "plate_thickness": plate_t,
            "margin": edge,
            "plate_length": plate_length,
            "plate_width": plate_width,
        },
        clearances=dict(pin.clearances_mm),
        bounds={
            "count": ">= 1",
            "pitch": "larger than pin_diameter when count > 1",
            "plate_thickness": f">= pin_length + {MIN_STRUCTURAL_WALL_MM:.1f} mm",
        },
        assumptions=pin.manufacturing_assumptions
        + ("Pins are spaced on one row along X. mates['female_plate'] carries the matching sockets.",),
        unverified=pin.unverified,
        example=(
            "modular_assembly_interface(pin_diameter=5, pin_length=4, key_width=1.6, key_height=1.2, "
            "key_length=3, pitch=16, count=2, plate_thickness=6)"
        ),
        mates={"female_plate": female_plate},
        clearance_source=pin.clearance_source,
    )
