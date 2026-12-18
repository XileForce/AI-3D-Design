"""Deterministic reading of print notes. Extracted notes are not measurements."""

from __future__ import annotations

import re

from studio.experience.schema import FIT_CLASSES

_FIT_PATTERNS = (
    ("SLIGHTLY_TIGHT", re.compile(r"\b(slightly too tight|a bit tight|slightly tight)\b", re.I)),
    ("TOO_TIGHT", re.compile(r"\b(?<!slightly )(too tight|excessive friction|won't fit|will not fit)\b", re.I)),
    ("SLIGHTLY_LOOSE", re.compile(r"\b(slightly too loose|a bit loose|slightly loose)\b", re.I)),
    ("TOO_LOOSE", re.compile(r"\b(?<!slightly )(too loose|falls out|won't stay)\b", re.I)),
    ("CANNOT_ASSEMBLE", re.compile(r"\b(cannot assemble|can't assemble|does not assemble)\b", re.I)),
    ("DESIRED_FIT", re.compile(r"\b(fits perfectly|perfect fit|fits well|just right)\b", re.I)),
)

_DEFECT_PATTERNS = (
    ("overhang_droop", re.compile(r"\b(droop|drooped|sagging overhang|curled underneath)\b", re.I)),
    ("bridge_sag", re.compile(r"\b(bridge sag|sagging bridge)\b", re.I)),
    ("rough_top", re.compile(r"\b(rough top|top surface.{0,24}rough|looked rough|surface was rough)\b", re.I)),
    ("stringing", re.compile(r"\b(stringing|strings|hairs)\b", re.I)),
    ("warping", re.compile(r"\b(warp|warped|corner lift|lifted corner)\b", re.I)),
    ("layer_separation", re.compile(r"\b(split layers|layer separation|delaminat)\b", re.I)),
    ("spaghetti", re.compile(r"\b(spaghetti)\b", re.I)),
    ("difficult_support_removal", re.compile(r"\b(support.{0,20}hard to remove|difficult support)\b", re.I)),
)

_POSITIVE = re.compile(r"\b(really well|printed well|came out great|excellent|looks good)\b", re.I)


def extract_feedback(text: str | None) -> dict:
    original = text or ""
    observations: list[dict] = []
    fits: list[str] = []
    for label, pattern in _FIT_PATTERNS:
        if pattern.search(original):
            fits.append(label)
            observations.append({
                "kind": "fit",
                "fit_class": label,
                "source": "extracted",
                "evidence_state": "INFERRED",
                "confirmed": False,
                "wording": original.strip(),
            })
    priority = ("CANNOT_ASSEMBLE", "TOO_TIGHT", "SLIGHTLY_TIGHT", "TOO_LOOSE", "SLIGHTLY_LOOSE", "DESIRED_FIT")
    fit = next((label for label in priority if label in fits), None)
    defects = []
    for code, pattern in _DEFECT_PATTERNS:
        if pattern.search(original):
            defects.append(code)
            observations.append({
                "kind": "defect",
                "code": code,
                "source": "extracted",
                "evidence_state": "INFERRED",
                "severity": "UNKNOWN",
                "confirmed": False,
                "wording": original.strip(),
            })
    suggested_rating = "good" if _POSITIVE.search(original) else None
    return {
        "original_text": original,
        "observations": observations,
        "fit_class": fit if fit in FIT_CLASSES or fit is None else None,
        "defect_codes": defects,
        "suggested_rating": suggested_rating,
        "measurements": [],
        "confirmed": False,
    }
