"""Reusable solids. All arguments are millimeters."""

from __future__ import annotations

import build123d as bd

from studio.geometry import bottom_outer_chamfer, cut_vertical_holes, rounded_box


def rounded_block(
    length: float,
    width: float,
    height: float,
    corner_radius: float,
    warnings: list[str],
    what: str = "block",
) -> bd.Shape:
    return rounded_box(length, width, height, corner_radius, warnings, what)


def bottom_chamfer(shape: bd.Shape, length: float, warnings: list[str], what: str) -> bd.Shape:
    return bottom_outer_chamfer(shape, length, warnings, what)


def drill_vertical(shape: bd.Shape, diameter: float, centers: list[tuple[float, float]]) -> bd.Shape:
    return cut_vertical_holes(shape, diameter, centers)
