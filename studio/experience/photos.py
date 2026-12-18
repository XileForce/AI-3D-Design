"""Local photograph intake. Original bytes stay unchanged and are not uploaded."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps, UnidentifiedImageError

from studio.experience.schema import ExperienceError, PROCESSING_VERSION

MAX_BYTES = 20_000_000
MAX_PIXELS = 25_000_000
TRANSMITTED_EXTERNALLY = False

_HEIF_BRANDS = {b"heic", b"heif", b"heix", b"mif1", b"msf1"}


def sniff_format(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "webp"
    if len(data) >= 12 and data[4:8] == b"ftyp" and data[8:12] in _HEIF_BRANDS:
        return "heif"
    return None


def _reject_active_content(data: bytes) -> None:
    head = data[:64].lstrip().lower()
    if head.startswith((b"mz", b"\x7felf", b"#!", b"<html", b"<?xml", b"<svg", b"pk\x03\x04")):
        raise ExperienceError("This file is not an accepted photograph.")


def average_hash(image: Image.Image) -> int:
    gray = image.convert("L").resize((8, 8))
    pixels = list(gray.get_flattened_data() if hasattr(gray, "get_flattened_data") else gray.getdata())
    average = sum(pixels) / len(pixels)
    bits = 0
    for index, pixel in enumerate(pixels):
        if pixel >= average:
            bits |= 1 << index
    return bits


def hamming(left: int, right: int) -> int:
    return (left ^ right).bit_count()


def detail_score(image: Image.Image) -> float:
    gray = image.convert("L").resize((64, 64))
    pixels = list(gray.get_flattened_data() if hasattr(gray, "get_flattened_data") else gray.getdata())
    width, height = gray.size
    total = 0
    count = 0
    for y in range(height - 1):
        for x in range(width - 1):
            index = y * width + x
            total += abs(pixels[index] - pixels[index + 1]) + abs(pixels[index] - pixels[index + width])
            count += 1
    return total / count if count else 0.0


def assess_image(image: Image.Image) -> dict[str, Any]:
    gray = image.convert("L")
    pixels = list(gray.get_flattened_data() if hasattr(gray, "get_flattened_data") else gray.getdata())
    mean = sum(pixels) / len(pixels) if pixels else 0.0
    long_edge = max(image.size)
    limitations: list[str] = []
    if detail_score(image) < 2.0:
        limitations.append("blur_or_low_detail")
    if mean < 18:
        limitations.append("underexposed")
    if mean > 245:
        limitations.append("overexposed")
    if long_edge < 480:
        limitations.append("low_resolution")
    return {
        "limitations": limitations,
        "mean_brightness": round(mean, 2),
        "detail_score": round(detail_score(image), 3),
        "suitability": "limited" if limitations else "usable",
        "defects_implied": False,
    }


def _open_image(data: bytes, kind: str) -> Image.Image:
    if kind == "heif":
        try:
            image = Image.open(io.BytesIO(data))
            image.load()
            return image
        except (UnidentifiedImageError, OSError) as exc:
            raise ExperienceError("HEIC/HEIF support is not available in the installed image library.") from exc
    previous = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ExperienceError("The photograph could not be decoded. It was not stored.") from exc
    finally:
        Image.MAX_IMAGE_PIXELS = previous
    if image.width < 1 or image.height < 1:
        raise ExperienceError("The photograph has no visible pixels.")
    if image.width * image.height > MAX_PIXELS:
        raise ExperienceError("The photograph exceeds the local size limit.")
    return image


def prepare_image(data: bytes, *, filename: str = "") -> dict[str, Any]:
    if not data:
        raise ExperienceError("No photograph was provided.")
    if len(data) > MAX_BYTES:
        raise ExperienceError("The photograph exceeds 20 MB.")
    _reject_active_content(data)
    kind = sniff_format(data)
    if kind is None:
        raise ExperienceError("Use a JPEG, PNG, or WebP photograph. Other files are rejected.")
    image = _open_image(data, kind)
    file_size = image.size
    oriented = ImageOps.exif_transpose(image)
    quality = assess_image(oriented)
    digest = hashlib.sha256(data).hexdigest()
    safe_name = Path(filename).name
    return {
        "sha256": digest,
        "format": kind,
        "file_width": file_size[0],
        "file_height": file_size[1],
        "width": oriented.size[0],
        "height": oriented.size[1],
        "display_name": safe_name[:120],
        "average_hash": average_hash(oriented),
        "quality": quality,
        "oriented": oriented,
        "original_bytes": data,
        "processing_version": PROCESSING_VERSION,
        "transmitted_externally": TRANSMITTED_EXTERNALLY,
    }


def write_derivative(image: Image.Image, path: Path, *, max_edge: int) -> None:
    copy = image.copy()
    copy.thumbnail((max_edge, max_edge))
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    copy.convert("RGB").save(temp, format="JPEG", quality=85)
    temp.replace(path)


def annotation_display(annotation: dict[str, Any], *, image_width: int, image_height: int, display_width: int, display_height: int) -> dict[str, Any]:
    """Map stored original-image coordinates onto a display size without changing the stored record."""
    scale_x = display_width / image_width if image_width else 1.0
    scale_y = display_height / image_height if image_height else 1.0
    kind = annotation.get("kind")
    mapped = {"kind": kind, "scale_x": scale_x, "scale_y": scale_y}
    if kind == "rect":
        mapped.update({
            "x": float(annotation["x"]) * scale_x,
            "y": float(annotation["y"]) * scale_y,
            "width": float(annotation["width"]) * scale_x,
            "height": float(annotation["height"]) * scale_y,
        })
    elif kind == "point":
        mapped.update({"x": float(annotation["x"]) * scale_x, "y": float(annotation["y"]) * scale_y})
    elif kind == "polygon":
        mapped["points"] = [[float(x) * scale_x, float(y) * scale_y] for x, y in annotation.get("points") or []]
    return mapped


def shared_metadata(record: dict[str, Any]) -> dict[str, Any]:
    """Metadata safe to put in a shared report. Camera serials and locations stay out."""
    return {
        "sha256": record.get("sha256"),
        "width": record.get("width"),
        "height": record.get("height"),
        "viewpoint": record.get("viewpoint"),
        "component_id": record.get("component_id"),
        "processing_version": record.get("processing_version"),
        "quality_limitations": record.get("quality_limitations") or [],
    }
