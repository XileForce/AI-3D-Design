"""Multi-stage deterministic image quality, temporal, and geometry-aware checks.

These checks never claim physical defect certainty on their own.
"""

from __future__ import annotations

import hashlib
import io
from typing import Any

import numpy as np
from PIL import Image

from studio.experience.photos import hamming, prepare_image


def _gray_array(data: bytes, *, max_edge: int = 320) -> np.ndarray:
    with Image.open(io.BytesIO(data)) as img:
        gray = img.convert("L")
        gray.thumbnail((max_edge, max_edge))
        return np.asarray(gray, dtype=np.float32)


def _laplacian_variance(arr: np.ndarray) -> float:
    if arr.shape[0] < 3 or arr.shape[1] < 3:
        return 0.0
    lap = (
        arr[:-2, 1:-1]
        + arr[2:, 1:-1]
        + arr[1:-1, :-2]
        + arr[1:-1, 2:]
        - 4.0 * arr[1:-1, 1:-1]
    )
    return float(np.var(lap))


def _edge_density(arr: np.ndarray) -> float:
    if arr.shape[0] < 3 or arr.shape[1] < 3:
        return 0.0
    gx = np.abs(arr[:, 1:] - arr[:, :-1])[:-1, :]
    gy = np.abs(arr[1:, :] - arr[:-1, :])[:, :-1]
    mag = gx + gy
    return float(np.mean(mag > 24.0))


def usability(data: bytes) -> dict[str, Any]:
    """Stage A — deterministic frame quality assessment."""
    try:
        prepared = prepare_image(data)
        arr = _gray_array(data)
    except Exception as exc:
        return {
            "usable": False,
            "quality_label": "UNUSABLE",
            "reason": exc.__class__.__name__,
            "limitations": [f"corrupt_or_unreadable:{exc.__class__.__name__}"],
            "defects_implied": False,
        }

    limits = list(prepared["quality"].get("limitations") or [])
    brightness = float(np.mean(arr))
    contrast = float(np.std(arr))
    sharpness = _laplacian_variance(arr)
    clipped_low = float(np.mean(arr <= 3.0))
    clipped_high = float(np.mean(arr >= 252.0))

    if brightness < 20.0:
        limits.append("very_dark")
    elif brightness > 235.0:
        limits.append("overexposed")
    if contrast < 12.0:
        limits.append("low_contrast_or_obstructed")
    if sharpness < 18.0:
        limits.append("blurry_or_low_detail")
    if clipped_high > 0.35:
        limits.append("highlight_clipping")
    if clipped_low > 0.50:
        limits.append("shadow_clipping")

    usable = not any(tag in limits for tag in ("very_dark", "low_contrast_or_obstructed")) and (
        not prepared["quality"].get("limitations")
    )
    if not usable:
        label = "POOR"
    elif limits:
        label = "USABLE"
    else:
        label = "GOOD"
    return {
        "usable": usable,
        "quality_label": label,
        "limitations": sorted(set(limits)),
        "metrics": {
            "brightness": round(brightness, 2),
            "contrast": round(contrast, 2),
            "sharpness": round(sharpness, 2),
            "clipped_low_ratio": round(clipped_low, 4),
            "clipped_high_ratio": round(clipped_high, 4),
            "width": prepared["width"],
            "height": prepared["height"],
        },
        "sha256": prepared["sha256"],
        "average_hash": int(prepared["average_hash"]),
        "defects_implied": False,
        "confidence_class": "INSUFFICIENT_EVIDENCE" if not usable else "MODERATE_CONFIDENCE",
    }


def _block_ssim(a: np.ndarray, b: np.ndarray) -> float:
    """Global luminance/contrast/structure similarity approximation."""
    if a.shape != b.shape or a.size == 0:
        return 0.0
    c1 = (0.01 * 255.0) ** 2
    c2 = (0.03 * 255.0) ** 2
    mu_x = float(np.mean(a))
    mu_y = float(np.mean(b))
    var_x = float(np.var(a))
    var_y = float(np.var(b))
    cov = float(np.mean((a - mu_x) * (b - mu_y)))
    num = (2 * mu_x * mu_y + c1) * (2 * cov + c2)
    den = (mu_x**2 + mu_y**2 + c1) * (var_x + var_y + c2)
    return float(max(-1.0, min(1.0, num / den))) if den else 0.0


def temporal_change(before: bytes, after: bytes) -> dict[str, Any]:
    """Stage B — deterministic temporal comparison between two frames."""
    left = prepare_image(before)
    right = prepare_image(after)
    distance = hamming(left["average_hash"], right["average_hash"])
    same = hashlib.sha256(before).digest() == hashlib.sha256(after).digest()

    arr_l = _gray_array(before, max_edge=256)
    arr_r = _gray_array(after, max_edge=256)
    if arr_l.shape != arr_r.shape:
        with Image.fromarray(arr_r.astype(np.uint8)) as im:
            arr_r = np.asarray(im.resize((arr_l.shape[1], arr_l.shape[0])), dtype=np.float32)

    diff = np.abs(arr_r - arr_l)
    mean_abs_diff = float(np.mean(diff))
    changed_ratio = float(np.mean(diff > 20.0))
    ssim = _block_ssim(arr_l, arr_r)
    edge_delta = _edge_density(arr_r) - _edge_density(arr_l)

    if same or (distance == 0 and mean_abs_diff < 0.5):
        kind = "duplicate_or_static"
    elif changed_ratio > 0.25 or distance >= 24 or ssim < 0.65:
        kind = "large_visible_change"
    elif changed_ratio > 0.05 or distance >= 6:
        kind = "moderate_change"
    else:
        kind = "small_change"
    return {
        "kind": kind,
        "hash_distance": distance,
        "mean_abs_diff": round(mean_abs_diff, 3),
        "changed_pixel_ratio": round(changed_ratio, 4),
        "ssim": round(ssim, 4),
        "edge_density_delta": round(edge_delta, 4),
        "frozen_frame": bool(same or mean_abs_diff < 0.1),
        "suspected_defects": [],
        "confidence_class": "INSUFFICIENT_EVIDENCE",
        "requires_confirmation": True,
        "defects_implied": False,
    }


def geometry_expectations(design_context: dict[str, Any] | None) -> dict[str, Any]:
    """Stage C — geometry-aware context summary with explicit registration uncertainty."""
    if not design_context:
        return {
            "available": False,
            "registration_status": "UNREGISTERED",
            "registration_uncertainty": "No associated design revision provided.",
            "dimensional_inspection_allowed": False,
        }
    return {
        "available": True,
        "design_revision_id": design_context.get("design_revision_id"),
        "expected_dimensions_mm": design_context.get("dimensions_mm"),
        "expected_height_mm": design_context.get("height_mm"),
        "expected_object_count": design_context.get("object_count"),
        "material": design_context.get("material"),
        "support_policy": design_context.get("support_policy"),
        "registration_status": "APPROXIMATE_UNCALIBRATED",
        "registration_uncertainty": "Chamber camera is not photogrammetrically calibrated to the H2D bed.",
        "dimensional_inspection_allowed": False,
    }


def reference_deviation(*, observed_hash: int, reference_hash: int) -> dict[str, Any]:
    distance = hamming(observed_hash, reference_hash)
    return {
        "hash_distance": distance,
        "substantial": distance >= 24,
        "physical_dimensions_inferred": False,
        "confidence_class": "LOW_CONFIDENCE" if distance >= 24 else "INSUFFICIENT_EVIDENCE",
        "requires_confirmation": True,
    }
