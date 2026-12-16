"""Resolve conflicting manufacturing claims by the kind of claim, not by a single rank."""

from __future__ import annotations

from typing import Any

from studio.knowledge.catalog import active_entries

# Hardware caps cannot be raised by a user calibration or a datasheet.
HARDWARE_CAPS = {
    "maximum_nozzle_temperature",
    "maximum_bed_temperature",
    "maximum_chamber_temperature",
}

# An applicable calibration wins over generic or manufacturer flow guidance.
CALIBRATION_WINS = {"flow_ratio", "pressure_advance", "shrinkage_compensation"}


def _applies(entry: dict[str, Any], context: dict[str, Any]) -> bool:
    applicability = entry.get("applicability") or {}
    variant = context.get("filament_variant")
    manufacturer = context.get("manufacturer")
    family = str(context.get("material_family") or "").upper() or None
    if entry.get("filament_variant") and entry["filament_variant"] != variant:
        return False
    if entry.get("manufacturer") and entry["manufacturer"] != manufacturer:
        return False
    entry_family = entry.get("material_family")
    if entry_family and family and str(entry_family).upper() != family:
        return False
    if applicability.get("filament_variant") and applicability["filament_variant"] != variant:
        return False
    return True


def resolve_claims(context: dict[str, Any] | None = None, entries: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Return applicable claims and any conflict the studio refuses to hide."""
    context = dict(context or {})
    rows = [row for row in (entries if entries is not None else active_entries()) if row["review_status"] == "reviewed"]
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if _applies(row, context):
            grouped.setdefault(str(row["claim"]), []).append(row)

    resolved: dict[str, Any] = {}
    conflicts: list[dict[str, Any]] = []
    for claim, group in sorted(grouped.items()):
        if claim in HARDWARE_CAPS:
            caps = [row for row in group if row["evidence_class"] == "hardware_restriction" and isinstance(row.get("value"), (int, float))]
            if caps:
                chosen = min(caps, key=lambda row: float(row["value"]))
                others = [row for row in group if row is not chosen and isinstance(row.get("value"), (int, float)) and float(row["value"]) > float(chosen["value"])]
                resolved[claim] = {"entry": chosen, "decision": "hardware_cap", "applied_as_override": False}
                if others:
                    conflicts.append(
                        {
                            "claim": claim,
                            "decision": "hardware_cap_kept",
                            "kept": chosen["knowledge_id"],
                            "rejected": [row["knowledge_id"] for row in others],
                            "explanation": "A calibration or datasheet cannot raise a machine temperature limit.",
                        }
                    )
                continue
        if claim in CALIBRATION_WINS:
            calibrated = [row for row in group if row["evidence_class"] == "user_calibration"]
            if calibrated:
                chosen = calibrated[0]
                resolved[claim] = {"entry": chosen, "decision": "applicable_calibration_kept", "applied_as_override": False}
                if len(group) > 1:
                    conflicts.append(
                        {
                            "claim": claim,
                            "decision": "calibration_preferred",
                            "kept": chosen["knowledge_id"],
                            "explanation": "Applicable user calibration is kept. Manufacturer flow guidance does not replace it.",
                        }
                    )
                continue
        numeric = [row for row in group if isinstance(row.get("value"), (int, float))]
        distinct = {row["value"] for row in numeric}
        if len(distinct) > 1:
            conflicts.append(
                {
                    "claim": claim,
                    "decision": "unresolved",
                    "entries": [row["knowledge_id"] for row in group],
                    "explanation": "The sources disagree and no claim-specific rule resolves them. No numeric override is applied.",
                }
            )
            resolved[claim] = {"entry": None, "decision": "unresolved_conservative", "applied_as_override": False}
            continue
        chosen = group[0]
        resolved[claim] = {
            "entry": chosen,
            "decision": "single_applicable_source" if len(group) == 1 else "consistent_sources",
            "applied_as_override": False,
        }
    return {
        "context": {
            "material_family": context.get("material_family"),
            "manufacturer": context.get("manufacturer"),
            "filament_variant": context.get("filament_variant"),
        },
        "claims": resolved,
        "conflicts": conflicts,
        "overrides_applied": False,
        "note": "Resolved knowledge explains a decision. Ordinary optimization does not write temperature, flow, pressure advance or shrinkage from it.",
    }
