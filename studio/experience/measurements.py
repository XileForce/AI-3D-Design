"""Dimensional error and joint-clearance calculations.

Calculated values stay separate from instrument resolution. Missing numbers stay missing.
"""

from __future__ import annotations

import statistics
from typing import Any

from studio.experience.schema import FIT_BEHAVIORS, FIT_CLASSES, ExperienceError


def _number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ExperienceError("A measurement must be a number or left blank.") from exc
    if number != number or number in (float("inf"), float("-inf")):
        raise ExperienceError("A measurement cannot be infinite.")
    return number


def display_resolution(value: float, uncertainty_mm: float | None) -> dict[str, Any]:
    """Keep the calculated value and a display value no finer than the instrument."""
    if uncertainty_mm is None:
        return {
            "calculated_mm": value,
            "display_mm": value,
            "precision_limited": False,
            "within_instrument_uncertainty": None,
        }
    text = f"{float(uncertainty_mm):.8f}".rstrip("0").rstrip(".")
    places = 0 if "." not in text else len(text.split(".", 1)[1])
    display = round(float(value), places)
    return {
        "calculated_mm": value,
        "display_mm": display,
        "precision_limited": True,
        "within_instrument_uncertainty": abs(value) <= float(uncertainty_mm),
    }


def signed_error(measured_mm: Any, nominal_mm: Any) -> float | None:
    measured = _number(measured_mm)
    nominal = _number(nominal_mm)
    if measured is None or nominal is None:
        return None
    return measured - nominal


def relative_error(measured_mm: Any, nominal_mm: Any) -> float | None:
    measured = _number(measured_mm)
    nominal = _number(nominal_mm)
    if measured is None or nominal is None or abs(nominal) < 1e-12:
        return None
    return (measured - nominal) / nominal


def repeat_variability(values: list[Any]) -> dict[str, Any]:
    numbers = [float(value) for value in values if _number(value) is not None]
    if len(numbers) < 2:
        return {"count": len(numbers), "range_mm": None, "sample_stdev_mm": None}
    return {
        "count": len(numbers),
        "range_mm": max(numbers) - min(numbers),
        "sample_stdev_mm": statistics.stdev(numbers),
    }


def evaluate_dimension(record: dict[str, Any]) -> dict[str, Any]:
    nominal = _number(record.get("nominal_mm"))
    measured = _number(record.get("measured_mm"))
    uncertainty = _number(record.get("measurement_uncertainty_mm"))
    error = None if measured is None or nominal is None else measured - nominal
    relative = None
    relative_note = None
    if error is not None and nominal is not None:
        if abs(nominal) < 1e-12:
            relative_note = "Relative error is omitted because the nominal dimension is zero."
        else:
            relative = error / nominal
    resolution = display_resolution(error, uncertainty) if error is not None else None
    return {
        "measurement_type": record.get("measurement_type"),
        "feature_id": record.get("feature_id"),
        "component_id": record.get("component_id"),
        "nominal_mm": nominal,
        "measured_mm": measured,
        "measurement_uncertainty_mm": uncertainty,
        "signed_error_mm": error,
        "absolute_error_mm": None if error is None else abs(error),
        "relative_error": relative,
        "relative_error_note": relative_note,
        "resolution": resolution,
        "confirmed_deviation": bool(resolution and resolution["within_instrument_uncertainty"] is False),
        "instrument_type": record.get("instrument_type"),
        "measurement_method": record.get("measurement_method"),
        "measurement_direction": record.get("measurement_direction"),
    }


def analyze_joint(
    *,
    nominal_peg_mm: Any,
    nominal_socket_mm: Any,
    measured_peg_mm: Any = None,
    measured_socket_mm: Any = None,
    fit_class: str | None = None,
    intended_behavior: str | None = None,
    uncertainty_mm: Any = None,
) -> dict[str, Any]:
    """Diametral clearance is socket minus peg. Radial clearance is half of that."""
    if fit_class and fit_class not in FIT_CLASSES:
        raise ExperienceError(f"Unknown fit classification: {fit_class}")
    behavior = intended_behavior or "unspecified"
    if behavior not in FIT_BEHAVIORS:
        raise ExperienceError(f"Unknown intended fit: {behavior}")
    nominal_peg = _number(nominal_peg_mm)
    nominal_socket = _number(nominal_socket_mm)
    measured_peg = _number(measured_peg_mm)
    measured_socket = _number(measured_socket_mm)
    uncertainty = _number(uncertainty_mm)
    intended = None
    observed = None
    if nominal_peg is not None and nominal_socket is not None:
        intended = nominal_socket - nominal_peg
    if measured_peg is not None and measured_socket is not None:
        observed = measured_socket - measured_peg
    deviation = None if intended is None or observed is None else observed - intended
    peg_error = None if measured_peg is None or nominal_peg is None else measured_peg - nominal_peg
    socket_error = None if measured_socket is None or nominal_socket is None else measured_socket - nominal_socket
    threshold = uncertainty if uncertainty is not None else 0.01
    peg_issue = peg_error is not None and peg_error > threshold
    socket_issue = socket_error is not None and socket_error < -threshold
    if peg_issue and socket_issue:
        primary = "both"
    elif peg_issue:
        primary = "peg"
    elif socket_issue:
        primary = "socket"
    elif peg_error is None and socket_error is None:
        primary = "unknown"
    else:
        primary = "neither"
    larger = None
    if peg_error is not None and socket_error is not None:
        larger = "socket" if abs(socket_error) > abs(peg_error) else "peg"
        if abs(abs(socket_error) - abs(peg_error)) <= 1e-9:
            larger = "both"
    resolution = display_resolution(deviation, uncertainty) if deviation is not None else None
    return {
        "clearance_basis": "diametral",
        "intended_diametral_clearance_mm": intended,
        "observed_diametral_clearance_mm": observed,
        "diametral_clearance_deviation_mm": deviation,
        "intended_radial_clearance_mm": None if intended is None else intended / 2.0,
        "observed_radial_clearance_mm": None if observed is None else observed / 2.0,
        "radial_clearance_deviation_mm": None if deviation is None else deviation / 2.0,
        "peg_signed_error_mm": peg_error,
        "socket_signed_error_mm": socket_error,
        "primary_contributor": primary,
        "larger_contributor": larger,
        "fit_class": fit_class,
        "intended_behavior": behavior,
        "resolution": resolution,
        "global_compensation_recommended": False,
        "measurements_complete": None not in (nominal_peg, nominal_socket, measured_peg, measured_socket),
    }
