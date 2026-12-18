"""Associate a physical print with a manufactured revision without guessing the current one."""

from __future__ import annotations

from typing import Any


def _same(left: Any, right: Any) -> bool:
    return left not in (None, "") and right not in (None, "") and str(left) == str(right)


def _filter_project(candidates: list[dict[str, Any]], query: dict[str, Any]) -> list[dict[str, Any]]:
    project = query.get("project_id")
    if not project:
        return list(candidates)
    return [row for row in candidates if not row.get("project_id") or str(row.get("project_id")) == str(project)]


_CONFIDENCE = {
    "sliced_artifact_sha256": "EXACT_ARTIFACT",
    "explicit_revision": "EXPLICITLY_CONFIRMED_REVISION",
    "timestamp": "PROBABLE_JOB_ASSOCIATION",
    "geometry_sha256": "GEOMETRY_ONLY",
    "unmatched_sliced_artifact": "CONFLICT",
    "imported_third_party": "UNRESOLVED",
    "revision_not_specified": "AMBIGUOUS",
    "no_matching_revision": "UNRESOLVED",
}


def _result(
    level: str,
    matches: list[dict[str, Any]],
    *,
    basis: str,
    inherit: bool,
    uncertainty: list[str] | None = None,
    question: str | None = None,
    confidence: str | None = None,
) -> dict[str, Any]:
    return {
        "level": level,
        "confidence": confidence or _CONFIDENCE.get(basis, "UNRESOLVED"),
        "matches": matches,
        "basis": basis,
        "inherit_manufacturing": bool(inherit and len(matches) == 1 and level in {"EXACT_MATCH", "STRONG_MATCH"}),
        "uncertainty": list(uncertainty or []),
        "question": question,
        "attached_to_current_revision": False,
    }


def resolve_identity(candidates: list[dict[str, Any]], query: dict[str, Any] | None = None) -> dict[str, Any]:
    """Rank revision evidence. The current publication is never a tie-break."""
    query = dict(query or {})
    pool = _filter_project(list(candidates or []), query)
    explicit = bool(query.get("explicit_revision"))
    sliced = query.get("sliced_artifact_sha256")
    geometry = query.get("geometry_sha256")
    design = query.get("design_revision_id")
    manufacturing = query.get("manufacturing_revision_id")
    material = query.get("material_variant") or query.get("material_family")
    printed_at = query.get("printed_at")

    if sliced:
        hits = [row for row in pool if _same(row.get("sliced_artifact_sha256"), sliced)]
        if len(hits) == 1:
            chosen = hits[0]
            conflict = False
            if design and chosen.get("design_revision_id") and not _same(chosen.get("design_revision_id"), design):
                conflict = True
            if manufacturing and chosen.get("manufacturing_revision_id") and not _same(chosen.get("manufacturing_revision_id"), manufacturing):
                conflict = True
            if conflict:
                return _result(
                    "AMBIGUOUS_MATCH",
                    hits,
                    basis="conflicting_checksum_and_revision",
                    inherit=False,
                    uncertainty=["checksum_disagrees_with_selected_revision"],
                    question="The file checksum and the selected version disagree. Which one did you print?",
                )
            uncertainty = []
            if query.get("source") == "imported_third_party":
                uncertainty.append("imported_file")
            return _result("EXACT_MATCH", hits, basis="sliced_artifact_sha256", inherit=True, uncertainty=uncertainty)
        if len(hits) > 1:
            return _result(
                "AMBIGUOUS_MATCH",
                hits,
                basis="sliced_artifact_sha256",
                inherit=False,
                confidence="AMBIGUOUS",
                question="More than one record shares that sliced file.",
            )
        return _result(
            "CONFLICT" if pool else "UNRESOLVED",
            [],
            basis="unmatched_sliced_artifact",
            inherit=False,
            confidence="CONFLICT" if pool else "UNRESOLVED",
            uncertainty=["supplied_checksum_unmatched"],
            question="That sliced file is not one of the saved versions. It was not matched to a weaker revision.",
        )

    if explicit and (design or manufacturing):
        hits = pool
        if design:
            hits = [row for row in hits if _same(row.get("design_revision_id"), design)]
        if manufacturing:
            hits = [row for row in hits if _same(row.get("manufacturing_revision_id"), manufacturing)]
        if len(hits) == 1:
            uncertainty = []
            inherit = bool(hits[0].get("manufacturing"))
            if hits[0].get("artifact_present") is False or not hits[0].get("sliced_artifact_sha256"):
                uncertainty.append("missing_original_artifact")
                inherit = bool(hits[0].get("manufacturing"))
            return _result(
                "STRONG_MATCH",
                hits,
                basis="explicit_revision",
                inherit=inherit,
                uncertainty=uncertainty,
            )
        if len(hits) > 1:
            return _result(
                "AMBIGUOUS_MATCH",
                hits,
                basis="explicit_revision",
                inherit=False,
                question="That version has more than one manufacturing record. Which file did you print?",
            )
        return _result(
            "UNRESOLVED",
            [],
            basis="explicit_revision",
            inherit=False,
            uncertainty=["revision_not_in_history"],
            question="That version is not in the saved project history.",
        )

    if geometry:
        hits = [row for row in pool if _same(row.get("geometry_sha256"), geometry)]
        if material:
            narrowed = [
                row for row in hits
                if _same(row.get("material_variant"), material) or _same(row.get("material_family"), material)
            ]
            if narrowed:
                hits = narrowed
            elif hits:
                return _result(
                    "AMBIGUOUS_MATCH",
                    hits,
                    basis="geometry_material_mismatch",
                    inherit=False,
                    uncertainty=["material_not_on_matching_geometry"],
                    question="That material was not found on this geometry. Which print should the note use?",
                )
        if len(hits) == 1:
            uncertainty = []
            if hits[0].get("artifact_present") is False:
                uncertainty.append("missing_original_artifact")
            return _result(
                "STRONG_MATCH",
                hits,
                basis="geometry_sha256",
                inherit=False,
                confidence="GEOMETRY_ONLY",
                uncertainty=uncertainty + ["geometry_does_not_authorize_manufacturing_settings"],
            )
        if len(hits) > 1:
            return _result(
                "AMBIGUOUS_MATCH",
                hits,
                basis="same_geometry_multiple_revisions",
                inherit=False,
                question="This geometry was sliced more than once. Which version did you print?",
            )

    if printed_at is not None:
        stamped = [row for row in pool if isinstance(row.get("published_at"), (int, float))]
        window = float(query.get("timestamp_window_s") or 2 * 60 * 60)
        close = [row for row in stamped if abs(float(row["published_at"]) - float(printed_at)) <= window]
        if len(close) > 1:
            return _result(
                "AMBIGUOUS_MATCH",
                close,
                basis="timestamp",
                inherit=False,
                uncertainty=["ambiguous_timestamp"],
                question="More than one version was prepared near that time.",
            )
        if len(close) == 1 and len(stamped) == 1:
            return _result(
                "STRONG_MATCH",
                close,
                basis="timestamp",
                inherit=False,
                uncertainty=["timestamp_only"],
            )
        if len(close) == 1 and len(stamped) > 1:
            return _result(
                "AMBIGUOUS_MATCH",
                close,
                basis="timestamp",
                inherit=False,
                uncertainty=["timestamp_only"],
                question="Confirm the version. A nearby timestamp is not enough to copy its manufacturing settings.",
            )

    if query.get("source") == "imported_third_party":
        return _result(
            "UNRESOLVED",
            [],
            basis="imported_third_party",
            inherit=False,
            uncertainty=["unknown_sliced_file"],
            question="This file is not one of the saved slices. The note is kept without manufacturing settings.",
        )

    if pool and not any([sliced, explicit, geometry, printed_at]):
        return _result(
            "AMBIGUOUS_MATCH",
            pool,
            basis="revision_not_specified",
            inherit=False,
            uncertainty=["current_revision_not_assumed"],
            question="Which version did you print?",
        )

    return _result(
        "UNRESOLVED",
        [],
        basis="no_matching_revision",
        inherit=False,
        uncertainty=["identity_unknown"],
        question="Which version did you print?",
    )
