"""Deterministic geometry checks for the shared feature library."""

from __future__ import annotations

import inspect
import math

import pytest

from components.library import (
    FEATURE_PARAMETERS,
    FeatureResult,
    captive_hex_nut_pocket,
    counterbored_hole,
    countersunk_hole,
    heat_set_insert_boss,
    keyed_alignment_pin,
    keyed_alignment_socket,
    modular_assembly_interface,
    removable_enclosure_lid,
    sliding_dovetail,
    snap_fit_connector,
    structural_gusset,
    structural_rib,
    support_conscious_chamfer,
)
from studio.components import heat_set_insert_boss as studio_boss


def _inside(shape, x: float, y: float, z: float) -> bool:
    point = (x, y, z)
    try:
        return bool(shape.is_inside(point))
    except Exception:
        return any(solid.is_inside(point) for solid in shape.solids())


def _span(shape) -> tuple[float, float, float]:
    size = shape.bounding_box().size
    return (float(size.X), float(size.Y), float(size.Z))


def test_feature_parameters_match_required_arguments() -> None:
    functions = {
        "heat_set_insert_boss": heat_set_insert_boss,
        "captive_hex_nut_pocket": captive_hex_nut_pocket,
        "counterbored_hole": counterbored_hole,
        "countersunk_hole": countersunk_hole,
        "sliding_dovetail": sliding_dovetail,
        "keyed_alignment_pin": keyed_alignment_pin,
        "keyed_alignment_socket": keyed_alignment_socket,
        "structural_rib": structural_rib,
        "structural_gusset": structural_gusset,
        "support_conscious_chamfer": support_conscious_chamfer,
        "removable_enclosure_lid": removable_enclosure_lid,
        "snap_fit_connector": snap_fit_connector,
        "modular_assembly_interface": modular_assembly_interface,
    }
    assert set(FEATURE_PARAMETERS) == set(functions)
    for name, required in FEATURE_PARAMETERS.items():
        signature = inspect.signature(functions[name])
        for parameter in required:
            assert signature.parameters[parameter].default is inspect.Parameter.empty


def test_heat_set_boss_uses_the_supplied_hole_and_keeps_a_floor() -> None:
    boss = heat_set_insert_boss(insert_hole_diameter=4.0, insert_length=5.0, wall_thickness=2.4, floor_thickness=1.2)
    assert boss is not None
    assert boss.units == "mm"
    assert boss.evidence_class == "geometric"
    assert boss.load_rating == "none"
    assert "manufacturer" in boss.parameter_bounds["insert_hole_diameter"]
    assert boss.dimensions_mm["outer_diameter"] == pytest.approx(8.8)
    assert boss.dimensions_mm["height"] == pytest.approx(6.2)
    assert not _inside(boss.shape, 0, 0, 3.0)
    assert _inside(boss.shape, 3.5, 0, 3.0)
    assert _inside(boss.shape, 0, 0, 0.4)
    expected = math.pi * ((4.4 ** 2) * 6.2 - (2.0 ** 2) * 5.0)
    assert boss.shape.volume == pytest.approx(expected, rel=0.02)
    assert studio_boss is heat_set_insert_boss
    with pytest.raises(ValueError, match="1.2"):
        heat_set_insert_boss(insert_hole_diameter=4.0, insert_length=5.0, wall_thickness=0.8)


def test_captive_nut_and_counterbored_cutters_remove_the_stated_regions() -> None:
    pocket = captive_hex_nut_pocket(across_flats=5.5, thickness=2.4, clearance_per_side=0.2)
    assert pocket.role == "cutter"
    assert pocket.clearance_source == "caller"
    assert pocket.dimensions_mm["pocket_across_flats"] == pytest.approx(5.9)
    assert _inside(pocket.shape, 0, 0, 1.0)
    assert not _inside(pocket.shape, 6.0, 0, 1.0)
    with pytest.raises(ValueError, match="cannot be negative"):
        captive_hex_nut_pocket(across_flats=5.5, thickness=2.4, clearance_per_side=-0.1)

    hole = counterbored_hole(through_diameter=3.4, counterbore_diameter=6.5, counterbore_depth=3.2, hole_depth=8.0)
    assert _span(hole.shape)[0] == pytest.approx(6.5, abs=0.05)
    assert _span(hole.shape)[2] == pytest.approx(8.0, abs=0.05)
    assert _inside(hole.shape, 2.2, 0, 7.0)
    assert not _inside(hole.shape, 2.2, 0, 1.0)
    assert _inside(hole.shape, 0, 0, 1.0)
    with pytest.raises(ValueError, match="larger than through_diameter"):
        counterbored_hole(through_diameter=6.0, counterbore_diameter=5.0, counterbore_depth=2.0, hole_depth=8.0)


def test_countersink_uses_the_supplied_included_angle() -> None:
    sunk = countersunk_hole(through_diameter=4.0, head_diameter=8.0, head_angle_deg=90, hole_depth=10.0)
    cone = sunk.dimensions_mm["cone_height"]
    assert cone == pytest.approx(2.0, abs=0.02)
    assert _inside(sunk.shape, 0, 0, 1.0)
    assert _inside(sunk.shape, 3.0, 0, 10.0 - 0.2)
    assert not _inside(sunk.shape, 3.0, 0, 1.0)
    with pytest.raises(ValueError, match="included angle"):
        countersunk_hole(through_diameter=4.0, head_diameter=8.0, head_angle_deg=10, hole_depth=10.0)


def test_dovetail_female_is_wider_and_longer_than_the_male() -> None:
    pair = sliding_dovetail(neck_width=8.0, height=4.0, flank_angle_deg=15, length=30.0, clearance_per_side=0.25)
    male = _span(pair.shape)
    female = _span(pair.mates["female_cutter"])
    assert male[0] == pytest.approx(pair.dimensions_mm["male_base_width"], abs=0.05)
    assert female[0] == pytest.approx(pair.dimensions_mm["female_base_width"], abs=0.05)
    assert female[0] > male[0]
    assert female[1] == pytest.approx(male[1] + 0.5, abs=0.08)
    assert "support plan" in " ".join(pair.manufacturing_assumptions)
    with pytest.raises(ValueError, match="flank_angle_deg"):
        sliding_dovetail(neck_width=8.0, height=4.0, flank_angle_deg=0, length=30.0)


def test_keyed_pin_fits_its_socket_and_rejects_an_oversized_key() -> None:
    pin = keyed_alignment_pin(
        pin_diameter=6, pin_length=8, key_width=2, key_height=1.2, key_length=6, clearance_per_side=0.25
    )
    socket = keyed_alignment_socket(
        pin_diameter=6, pin_length=8, key_width=2, key_height=1.2, key_length=6, clearance_per_side=0.25
    )
    assert _inside(pin.shape, 0, 0, 4)
    assert _inside(pin.shape, 0, 3.5, 3)
    assert _inside(socket.shape, 0, 0, 4)
    assert _inside(socket.shape, 0, 3.5, 3)
    assert not _inside(socket.shape, 0, 4.6, 3)
    assert pin.example
    with pytest.raises(ValueError, match="key_length"):
        keyed_alignment_pin(pin_diameter=6, pin_length=4, key_width=2, key_height=1.2, key_length=6)


def test_ribs_gussets_and_support_chamfers_stay_geometric() -> None:
    rib = structural_rib(length=20, height=12, thickness=2.4, fillet_radius=0.4)
    assert rib.load_rating == "none"
    assert "not a load rating" in rib.unverified[0]
    assert _span(rib.shape)[0] == pytest.approx(20, abs=0.05)
    assert _span(rib.shape)[2] == pytest.approx(12, abs=0.05)
    assert rib.shape.volume > 0
    gusset = structural_gusset(length=16, height=12, thickness=2.4)
    assert _span(gusset.shape)[0] == pytest.approx(16, abs=0.05)
    assert _span(gusset.shape)[2] == pytest.approx(12, abs=0.05)
    chamfer = support_conscious_chamfer(horizontal_run=6, vertical_rise=6, thickness=4)
    assert chamfer.dimensions_mm["angle_from_horizontal_deg"] == pytest.approx(45.0, abs=0.1)
    with pytest.raises(ValueError, match="support plan"):
        support_conscious_chamfer(horizontal_run=10, vertical_rise=2, thickness=4)
    with pytest.raises(ValueError, match="1.2"):
        structural_gusset(length=16, height=12, thickness=0.8)


def test_lid_lip_is_smaller_than_the_opening_by_the_clearance() -> None:
    lid = removable_enclosure_lid(
        opening_length=80, opening_width=50, wall=2.4, lid_thickness=2.4, lip_height=4, clearance_per_side=0.25
    )
    assert _inside(lid.shape, 0, 0, 1.0)
    assert _inside(lid.shape, 0, 0, -2.0)
    gap_x = 40.0 - 0.125
    assert not _inside(lid.shape, gap_x, 0, -2.0)
    assert _inside(lid.mates["opening_cutter"], gap_x, 0, -2.0)
    assert lid.dimensions_mm["lip_length"] == pytest.approx(79.5)
    omitted = removable_enclosure_lid(opening_length=80, opening_width=50, wall=2.4, lid_thickness=2.4, lip_height=4)
    assert omitted.clearance_source == "starting_assumption"
    assert "0.25 mm" in " ".join(omitted.manufacturing_assumptions)


def test_snap_fit_has_no_force_claim_and_a_keeper_window() -> None:
    snap = snap_fit_connector(beam_length=16, beam_width=6, beam_thickness=1.6, hook_length=3, hook_depth=1.2)
    assert any("not calculated" in line for line in snap.unverified)
    assert _inside(snap.shape, 8, 0, 0.8)
    assert _inside(snap.shape, 14, 0, 1.6 + 0.2)
    keeper = snap.mates["keeper"]
    assert not _inside(keeper, 16.3, 0, 0.8)
    assert _inside(keeper, 16.3, 4.0, 0.8)
    with pytest.raises(ValueError, match="1.2"):
        snap_fit_connector(beam_length=16, beam_width=6, beam_thickness=0.8, hook_length=3, hook_depth=1.2)


def test_modular_interface_sockets_clear_the_pins() -> None:
    interface = modular_assembly_interface(
        pin_diameter=5,
        pin_length=4,
        key_width=1.6,
        key_height=1.2,
        key_length=3,
        pitch=16,
        count=2,
        plate_thickness=6,
        clearance_per_side=0.25,
    )
    female = interface.mates["female_plate"]
    assert _inside(interface.shape, 8, 0, 8)
    assert not _inside(female, 8, 0, 4)
    assert _inside(female, 8, 0, 0.4)
    assert _inside(interface.shape, 8, 3.1, 7.5)
    assert not _inside(female, 8, 3.1, 4.5)
    assert _inside(female, 0, 0, 3)
    with pytest.raises(ValueError, match="floor"):
        modular_assembly_interface(
            pin_diameter=5,
            pin_length=4,
            key_width=1.6,
            key_height=1.2,
            key_length=3,
            pitch=16,
            count=2,
            plate_thickness=4,
        )


def test_geometric_feature_cannot_carry_a_load_rating() -> None:
    with pytest.raises(ValueError, match="load rating"):
        FeatureResult(
            name="example",
            shape=None,
            role="solid",
            units="mm",
            dimensions_mm={},
            clearances_mm={},
            parameter_bounds={},
            manufacturing_assumptions=(),
            unverified=(),
            example="example",
            load_rating="10 kg",
        )
