"""Functional requirements use stated sizes, and demo expectations are not copied from the solid."""

from __future__ import annotations

from pathlib import Path

import build123d as bd

from studio.design import Component, Design
from studio.functional import (
    Connectivity,
    HoleRequirement,
    InsertionDirection,
    IntendedContact,
    InterfaceClearance,
    MatingAlignment,
    MountingPattern,
    SocketRequirement,
    UnintendedInterference,
    check_functional_requirements,
)
from studio.geometry import bounding_size
from studio.validate import ValidationReport


def _report() -> ValidationReport:
    return ValidationReport(design="functional", generated_at="2026-12-15 00:00 UTC", units="mm")


def _statuses(report: ValidationReport) -> dict[str, str]:
    return {check.name: check.status for check in report.checks}


def _plate_with_hole() -> bd.Shape:
    plate = bd.Box(30, 20, 4, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    bore = bd.Pos(0, 0, -0.2) * bd.Cylinder(2, 4.4, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    return plate - bore


def test_hole_pattern_and_socket_use_the_stated_locations() -> None:
    plate = _plate_with_hole()
    pocket_host = bd.Box(20, 16, 12, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    pocket = bd.Pos(-3, -2, 4) * bd.Box(6, 4, 5, align=(bd.Align.MIN, bd.Align.MIN, bd.Align.MIN))
    design = Design(
        name="plate",
        parts=[
            Component(name="plate", shape=plate, material="pla"),
            Component(name="host", shape=pocket_host - pocket, material="pla"),
        ],
        functional_requirements=(
            HoleRequirement(part="plate", diameter=4, center=(0, 0, 2), name="center_hole"),
            MountingPattern(part="plate", diameter=4, centers=((0, 0, 2),), name="too_short"),
            SocketRequirement(part="host", origin=(-3, -2, 4), size=(6, 4, 5), wall_mm=1.5, name="pocket"),
        ),
    )
    report = _report()
    check_functional_requirements(design, report)
    status = _statuses(report)
    assert status["functional:center_hole"] == "pass"
    assert status["functional:too_short"] == "fail"
    assert status["functional:pocket"] == "pass"

    shifted = Design(
        name="shifted",
        parts=[Component(name="plate", shape=plate, material="pla")],
        functional_requirements=(HoleRequirement(part="plate", diameter=4, center=(3, 0, 2), name="moved"),),
    )
    shifted_report = _report()
    check_functional_requirements(shifted, shifted_report)
    assert _statuses(shifted_report)["functional:moved"] == "fail"


def test_each_interface_keeps_its_own_clearance_and_contact() -> None:
    left = bd.Box(10, 10, 10, align=(bd.Align.MIN, bd.Align.CENTER, bd.Align.MIN))
    right = bd.Pos(10.3, 0, 0) * bd.Box(10, 10, 10, align=(bd.Align.MIN, bd.Align.CENTER, bd.Align.MIN))
    overlap = bd.Pos(9.5, 0, 0) * bd.Box(10, 10, 10, align=(bd.Align.MIN, bd.Align.CENTER, bd.Align.MIN))
    design = Design(
        name="gaps",
        parts=[
            Component(name="left", shape=left, material="pla"),
            Component(name="right", shape=right, material="pla"),
            Component(name="overlap", shape=overlap, material="pla"),
        ],
        functional_requirements=(
            InterfaceClearance("left", "right", 0.25, "slide"),
            InterfaceClearance("left", "right", 1.0, "too_tight"),
            IntendedContact("left", "overlap", 80.0, "seat"),
            UnintendedInterference("left", "overlap", "crash"),
            Connectivity("stack", ("left", "right")),
            Connectivity("loose", ("right", "overlap")),
        ),
    )
    report = _report()
    check_functional_requirements(design, report)
    status = _statuses(report)
    assert status["functional:slide"] == "pass"
    assert status["functional:too_tight"] == "fail"
    assert "0.25" in next(check.detail for check in report.checks if check.name == "functional:slide")
    assert status["functional:seat"] == "pass"
    assert "not an accidental interference" in next(check.detail for check in report.checks if check.name == "functional:seat")
    assert status["functional:crash"] == "fail"
    assert status["functional:stack"] == "pass"
    assert status["functional:loose"] == "fail"


def test_alignment_and_insertion_use_stated_points() -> None:
    pin = bd.Pos(0, 0, 2) * bd.Cylinder(1.5, 10, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    block = bd.Box(12, 12, 6, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    bore = bd.Pos(0, 0, -0.2) * bd.Cylinder(2, 6.4, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    design = Design(
        name="insert",
        parts=[
            Component(name="pin", shape=pin, material="pla"),
            Component(name="block", shape=block - bore, material="pla"),
        ],
        functional_requirements=(
            MatingAlignment("pin", "block", (0, 0, 8), (0, 0, 3), 6, "aligned"),
            InsertionDirection("pin", "block", (0, 0, -1), (0, 0, 12), (0, 0, 3), "down"),
        ),
    )
    report = _report()
    check_functional_requirements(design, report)
    status = _statuses(report)
    assert status["functional:aligned"] == "pass"
    assert status["functional:down"] == "pass"


def test_demo_expectations_come_from_parameters() -> None:
    root = Path(__file__).resolve().parents[1]
    demos = (
        root / "projects" / "demos" / "vented_enclosure" / "src" / "design.py",
        root / "projects" / "demos" / "sliding_dovetail_clamp" / "src" / "design.py",
        root / "projects" / "demos" / "xbox_controller_stand" / "src" / "design.py",
    )
    for path in demos:
        text = path.read_text(encoding="utf-8")
        assert "bounding_box" not in text
        assert "expected_size_mm" in text

    import importlib.util

    for path in demos:
        spec = importlib.util.spec_from_file_location(path.parent.parent.name, path)
        module = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        spec.loader.exec_module(module)
        design = module.build(module.params)
        for part in design.parts:
            assert part.expected_size_mm is not None
            actual = bounding_size(part.shape)
            deltas = [abs(actual[index] - part.expected_size_mm[index]) for index in range(3)]
            assert max(deltas) <= 0.15, f"{path.parent.parent.name}:{part.name} actual {actual} expected {part.expected_size_mm}"
