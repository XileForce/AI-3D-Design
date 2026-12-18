"""Associate an observed job with a prepared design without guessing."""

from __future__ import annotations

from typing import Any


def associate_job(prepared: list[dict[str, Any]], observation: dict[str, Any]) -> dict[str, Any]:
    checksum = observation.get("sliced_artifact_sha256")
    job_id = observation.get("job_id")
    name = observation.get("file_name")
    if checksum:
        hits = [row for row in prepared if row.get("sliced_artifact_sha256") == checksum]
        if len(hits) == 1:
            return {"confidence": "EXACT_ARTIFACT", "match": hits[0], "inherit_manufacturing": True}
        if len(hits) > 1:
            return {"confidence": "AMBIGUOUS", "match": None, "inherit_manufacturing": False}
        return {"confidence": "CONFLICT", "match": None, "inherit_manufacturing": False, "reason": "checksum_not_in_prepared_designs"}
    if job_id:
        hits = [row for row in prepared if row.get("job_id") == job_id]
        if len(hits) == 1:
            return {"confidence": "EXPLICITLY_CONFIRMED_REVISION", "match": hits[0], "inherit_manufacturing": True}
    if name:
        hits = [row for row in prepared if row.get("file_name") == name]
        if len(hits) == 1:
            return {"confidence": "PROBABLE_JOB_ASSOCIATION", "match": hits[0], "inherit_manufacturing": False}
        if len(hits) > 1:
            return {"confidence": "AMBIGUOUS", "match": None, "inherit_manufacturing": False}
    return {"confidence": "UNRESOLVED", "match": None, "inherit_manufacturing": False}
