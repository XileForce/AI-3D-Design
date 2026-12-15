"""Small build123d helpers shared by components and designs."""

from __future__ import annotations

from typing import Any

import build123d as bd


def paint(shape: bd.Shape, label: str, hex_color: str) -> bd.Shape:
    """Attach the name and color exporters and the viewer read."""
    shape.label = label
    shape.color = bd.Color(hex_color)
    return shape


def placed_box(length: float, width: float, height: float, x: float = 0, y: float = 0, z_center: float = 0) -> bd.Shape:
    return bd.Pos(x, y, z_center) * bd.Box(length, width, height)


def placed_cylinder(radius: float, height: float, x: float = 0, y: float = 0, z_center: float = 0) -> bd.Shape:
    return bd.Pos(x, y, z_center) * bd.Cylinder(radius, height)


def safe_fillet(shape: bd.Shape, edges: Any, radius: float, warnings: list[str], what: str) -> bd.Shape:
    if radius <= 0 or edges is None or len(edges) == 0:
        return shape
    try:
        return bd.fillet(edges, radius=radius)
    except Exception as exc:  # build123d raises kernel errors for impossible fillets
        warnings.append(f"{what}: fillet {radius:.2f} mm was skipped ({exc.__class__.__name__}).")
        return shape


def safe_chamfer(shape: bd.Shape, edges: Any, length: float, warnings: list[str], what: str) -> bd.Shape:
    if length <= 0 or edges is None or len(edges) == 0:
        return shape
    try:
        return bd.chamfer(edges, length=length)
    except Exception as exc:
        warnings.append(f"{what}: chamfer {length:.2f} mm was skipped ({exc.__class__.__name__}).")
        return shape


def edges_near_z(shape: bd.Shape, z_value: float, tolerance: float = 0.05) -> bd.ShapeList:
    selected = []
    for edge in shape.edges():
        center = edge.center()
        if abs(center.Z - z_value) <= tolerance:
            selected.append(edge)
    return bd.ShapeList(selected)


def edges_longer_than(edges: Any, length: float) -> bd.ShapeList:
    return bd.ShapeList([edge for edge in edges if edge.length > length])


def rounded_box(length: float, width: float, height: float, corner_radius: float, warnings: list[str], what: str) -> bd.Shape:
    """Axis-aligned box sitting on z=0, with vertical corners rounded."""
    solid = placed_box(length, width, height, z_center=height / 2)
    if corner_radius <= 0:
        return solid
    limit = min(length, width) / 2 - 0.2
    radius = min(corner_radius, max(limit, 0))
    return safe_fillet(solid, solid.edges().filter_by(bd.Axis.Z), radius, warnings, what)


def bottom_outer_chamfer(shape: bd.Shape, length: float, warnings: list[str], what: str, min_edge: float = 8.0) -> bd.Shape:
    """Chamfer the long edges that rest on the bed.

    A short chamfer here offsets first-layer squish (elephant's foot) in the
    model itself. Hole circles on the bottom face are left alone.
    """
    if length <= 0:
        return shape
    bottom = edges_near_z(shape, shape.bounding_box().min.Z)
    outer = edges_longer_than(bottom, min_edge)
    return safe_chamfer(shape, outer, length, warnings, what)


def cut_vertical_holes(shape: bd.Shape, diameter: float, centers: list[tuple[float, float]], through_margin: float = 2.0) -> bd.Shape:
    """Drill vertical holes through the current solid."""
    if diameter <= 0 or not centers:
        return shape
    bb = shape.bounding_box()
    depth = (bb.max.Z - bb.min.Z) + 2 * through_margin
    z_center = (bb.max.Z + bb.min.Z) / 2
    for x_pos, y_pos in centers:
        shape = shape - placed_cylinder(diameter / 2, depth, x_pos, y_pos, z_center)
    return shape


def half_section(shape: bd.Shape) -> bd.Shape:
    """Keep the negative-X half so internal walls are visible."""
    bb = shape.bounding_box()
    origin_x = (bb.min.X + bb.max.X) / 2
    plane = bd.Plane(origin=(origin_x, 0, 0), x_dir=(0, 1, 0), z_dir=(1, 0, 0))
    try:
        return bd.split(shape, plane, keep=bd.Keep.BOTTOM)
    except Exception:
        return bd.split(shape, bd.Plane.YZ, keep=bd.Keep.BOTTOM)


def bounding_size(shape: bd.Shape) -> tuple[float, float, float]:
    size = shape.bounding_box().size
    return (float(size.X), float(size.Y), float(size.Z))


def move(shape: bd.Shape, x: float = 0, y: float = 0, z: float = 0) -> bd.Shape:
    if x == 0 and y == 0 and z == 0:
        return shape
    return bd.Pos(x, y, z) * shape


def manufacturing_shape(part: Any) -> bd.Shape:
    """Rotate a part into its print pose and sit it on Z=0.

    A zero rotation returns the design-coordinate solid unchanged. Parts that
    must stay aligned for a multi-material job should keep a zero rotation and
    say so in the print notes.
    """
    rotation = tuple(getattr(part, "print_rotation_deg", (0.0, 0.0, 0.0)))
    shape = part.shape
    if len(rotation) != 3 or all(abs(float(value)) < 1e-9 for value in rotation):
        return shape
    rx, ry, rz = (float(value) for value in rotation)
    turned = bd.Rot(rx, ry, rz) * shape
    z_min = float(turned.bounding_box().min.Z)
    if abs(z_min) < 1e-9:
        return turned
    return bd.Pos(0, 0, -z_min) * turned
