"""Sculptural ribbed vase using revolved spline wall and polar architectural ribs."""

from __future__ import annotations

import build123d as bd

from studio.design import Component, Design, Parameters
from studio.geometry import bottom_outer_chamfer

WARNINGS: list[str] = []

params = Parameters(
    height=135.0,
    base_radius=32.0,
    belly_radius=46.0,
    neck_radius=28.0,
    rim_radius=34.0,
    wall_thickness=2.8,
    rib_count=12,
    rib_radius=2.6,
    bottom_chamfer=0.4,
)


def build(p: Parameters) -> Design:
    WARNINGS.clear()
    # Smooth watertight revolved vessel profile with 2.8 mm wall and 3.5 mm base floor
    outer_curve = [
        (p.base_radius, 0.0),
        (p.belly_radius, p.height * 0.36),
        (p.neck_radius, p.height * 0.74),
        (p.rim_radius, p.height),
    ]
    inner_curve = [
        (p.rim_radius - p.wall_thickness, p.height),
        (p.neck_radius - p.wall_thickness, p.height * 0.74),
        (p.belly_radius - p.wall_thickness, p.height * 0.36),
        (p.base_radius - p.wall_thickness, 3.5),
    ]
    with bd.BuildPart() as vessel:
        with bd.BuildSketch(bd.Plane.XZ):
            with bd.BuildLine():
                bd.Polyline((0.0, 0.0), outer_curve[0])
                bd.Spline(*outer_curve)
                bd.Polyline(outer_curve[-1], inner_curve[0])
                bd.Spline(*inner_curve)
                bd.Polyline(inner_curve[-1], (0.0, 3.5), (0.0, 0.0))
            bd.make_face()
        bd.revolve(axis=bd.Axis.Z)

    # Architectural vertical ribs swept along the exact outer spline contour
    rib_path_pts = [
        (p.base_radius - 0.5, 0.0, 2.2),
        (p.belly_radius - 0.5, 0.0, p.height * 0.36),
        (p.neck_radius - 0.5, 0.0, p.height * 0.74),
        (p.rim_radius - 0.5, 0.0, p.height - 2.8),
    ]
    with bd.BuildPart() as single_rib:
        with bd.BuildLine():
            path = bd.Spline(*rib_path_pts)
        with bd.BuildSketch(bd.Plane(origin=path @ 0, z_dir=path % 0)):
            bd.Circle(radius=p.rib_radius)
        bd.sweep(path=path)

    vase = vessel.part
    with bd.PolarLocations(0, int(p.rib_count)) as locs:
        for loc in locs:
            vase = vase + (loc * single_rib.part)

    vase = bottom_outer_chamfer(vase, p.bottom_chamfer, WARNINGS, "vase")
    max_rib_x = max(float((path @ (i / 40.0)).X) for i in range(41))
    expected_xy = 2.0 * (max(max_rib_x + p.rib_radius, p.belly_radius))
    return Design(
        name="twisted_ribbed_vase",
        description="Sculptural ribbed vase with revolved vessel body and 12 swept architectural ribs.",
        parts=[
            Component(
                name="vase",
                shape=vase,
                material="pla",
                color="#C9A87C",
                expected_size_mm=(expected_xy, expected_xy, p.height),
            )
        ],
        print_orientation="Base flat on the textured PEI plate.",
        recommended_material="pla",
        parameters=p.as_dict(),
    )
