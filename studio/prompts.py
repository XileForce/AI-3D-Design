"""Reference-image prompts for reconstruction, not for scenery."""

from __future__ import annotations

CLAY = (
    "A single object centered in frame, fully visible, on a flat neutral ground, "
    "untextured matte clay, soft even lighting, no cast shadows, no text, no watermark, "
    "no scenery, orthographic product view, clear silhouette, printable thickness, "
    "no thin wires."
)


def reference_prompt(description: str, *, style: str = "clay") -> str:
    description = " ".join(description.split())
    if not description:
        raise ValueError("A text description is required.")
    if style == "clay":
        return f"{CLAY} Subject: {description}"
    if style == "photo":
        return (
            "A single object centered in frame, fully visible, plain light-gray background, "
            "soft studio lighting, no text, no watermark, no dramatic shadows, no scenery. "
            f"Subject: {description}"
        )
    raise ValueError("Style must be clay or photo.")
