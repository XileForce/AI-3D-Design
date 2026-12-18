"""Population accounting for Track 7E.2. A limited run is never a complete qualification."""

from __future__ import annotations

import json
from pathlib import Path


def preregistered_seeds(protocol: dict, split: str) -> list[int]:
    first, last = protocol["split_seeds"][split]
    return list(range(int(first), int(last) + 1))


def execution_account(
    protocol: dict,
    *,
    split: str,
    families: list[str],
    requested_limit: int | None = None,
    present_seeds: list[int] | None = None,
    present_families: list[str] | None = None,
) -> dict:
    registered_seeds = preregistered_seeds(protocol, split)
    registered_families = list(families)
    if requested_limit is None:
        requested_seeds = list(registered_seeds)
    else:
        requested_seeds = registered_seeds[: max(0, int(requested_limit))]
    executed_seeds = list(present_seeds if present_seeds is not None else requested_seeds)
    executed_families = list(present_families if present_families is not None else registered_families)
    missing_seeds = [seed for seed in requested_seeds if seed not in set(executed_seeds)]
    missing_families = [name for name in registered_families if name not in set(executed_families)]
    excluded = []
    if requested_limit is not None and len(requested_seeds) < len(registered_seeds):
        excluded.append({"reason": "requested_limit", "seeds": registered_seeds[len(requested_seeds):]})
    complete = (
        requested_seeds == registered_seeds
        and executed_seeds == registered_seeds
        and executed_families == registered_families
        and not missing_seeds
        and not missing_families
    )
    designation = "complete" if complete else ("pilot" if requested_limit is not None else "partial")
    return {
        "split": split,
        "designation": designation,
        "qualification_eligible": complete,
        "preregistered_seeds": registered_seeds,
        "preregistered_families": registered_families,
        "preregistered_instances": len(registered_seeds) * len(registered_families),
        "requested_seeds": requested_seeds,
        "requested_instances": len(requested_seeds) * len(registered_families),
        "executed_seeds": executed_seeds,
        "executed_families": executed_families,
        "executed_instances": len(executed_seeds) * len(executed_families),
        "missing_seeds": missing_seeds,
        "missing_families": missing_families,
        "excluded": excluded,
    }


def audit_checkpoint(root: Path, protocol: dict, families: list[str]) -> dict:
    """Rebuild the expected population from the frozen protocol, not from the runner's reduced seed list alone."""
    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    split = manifest["split"]
    account = execution_account(
        protocol,
        split=split,
        families=families,
        present_seeds=list(manifest.get("seeds") or []),
        present_families=list(manifest.get("families") or []),
    )
    recorded = manifest.get("population") or {}
    problems = []
    if account["designation"] != "complete":
        problems.append("population_not_complete")
    if recorded and recorded.get("preregistered_seeds") not in (None, account["preregistered_seeds"]):
        problems.append("manifest_preregistered_seeds_differ_from_protocol")
    if list(manifest.get("seeds") or []) != account["preregistered_seeds"] and recorded.get("designation") == "complete":
        problems.append("reduced_population_labeled_complete")
    if recorded.get("designation") == "complete" and account["designation"] != "complete":
        problems.append("reduced_population_labeled_complete")
    return {
        "qualification": "QUALIFICATION_PASSED" if account["qualification_eligible"] and not problems else "QUALIFICATION_INCOMPLETE",
        "problems": problems,
        "account": account,
        "manifest_designation": recorded.get("designation"),
    }
