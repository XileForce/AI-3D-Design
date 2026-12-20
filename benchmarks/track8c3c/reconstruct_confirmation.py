"""Read-only reconstruction of the archived Track 8C.3C confirmation campaign."""
from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path
from typing import Any

from benchmarks.track8c3c.independent_audit import independent_regret, reconstruct_instances

ROOT = Path(__file__).resolve().parents[2]
ARCHIVE = ROOT / "reports" / "track8c3c" / "confirmation-interaction-b8" / "instances.jsonl.gz"
SUMMARY = ROOT / "reports" / "track8c3c" / "confirmation-interaction-b8" / "summary.json"
PROTOCOL = ROOT / "reports" / "track8c3c_frozen_protocol.json"


def load_archive(path: Path = ARCHIVE) -> list[dict[str, Any]]:
    rows = []
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def reconstruct() -> dict[str, Any]:
    summary = json.loads(SUMMARY.read_text(encoding="utf-8"))
    protocol = json.loads(PROTOCOL.read_text(encoding="utf-8"))
    digest = hashlib.sha256(ARCHIVE.read_bytes()).hexdigest()
    declared = ((summary.get("archive") or {}).get("sha256"))
    instances = load_archive()
    reconstructed = reconstruct_instances(instances)
    none_feasible = [row for row in instances if row.get("family") == "none_feasible"]
    eligible = [row for row in instances if row.get("family") != "none_feasible"]
    families = sorted({row.get("family") for row in eligible})
    pairwise_positive = 0
    pairwise_eligible_positive = 0
    for instance in instances:
        for row in instance.get("rows") or []:
            if row.get("engine_id") != "PAIRWISE":
                continue
            if (row.get("net_elapsed_benefit_s") or 0) > 0:
                pairwise_positive += 1
                if instance.get("family") != "none_feasible":
                    pairwise_eligible_positive += 1
    findings = []
    if declared and declared != digest:
        findings.append("archive_sha256_mismatch")
    if len(instances) != 6000:
        findings.append("instance_count_mismatch")
    if len(reconstructed["registered_algorithms"]) != 18:
        findings.append("engine_count_mismatch")
    if len(families) != 29:
        findings.append("eligible_family_count_mismatch")
    if len(none_feasible) != 200:
        findings.append("none_feasible_count_mismatch")
    return {
        "archive": str(ARCHIVE.relative_to(ROOT)).replace("\\", "/"),
        "archive_sha256": digest,
        "declared_sha256": declared,
        "protocol_fingerprint": protocol.get("protocol_fingerprint"),
        "instances": len(instances),
        "engines": len(reconstructed["registered_algorithms"]),
        "eligible_instances": len(eligible),
        "eligible_families": len(families),
        "none_feasible_instances": len(none_feasible),
        "none_feasible_disposition": "retained in population; excluded from regret pairs because oracle_seconds is null",
        "pairwise_positive_net_jobs": pairwise_positive,
        "pairwise_positive_net_fraction_all_jobs": pairwise_positive / max(1, len(instances)),
        "pairwise_positive_net_fraction_eligible": pairwise_eligible_positive / max(1, len(eligible)),
        "mean_regret": reconstructed["mean_regret"],
        "invalid_selections": reconstructed["invalid_selections"],
        "findings": findings,
        "match": not findings,
    }


def main() -> int:
    payload = reconstruct()
    out = ROOT / "reports" / "track8c4a_confirmation_reconstruction.json"
    out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: payload[k] for k in ("instances", "engines", "eligible_instances", "none_feasible_instances", "pairwise_positive_net_jobs", "match", "findings")}, indent=2))
    return 0 if payload["match"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
