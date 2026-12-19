from pathlib import Path

from studio.evidence.campaigns import CampaignManifest, validate_campaign_compatibility
from studio.evidence.compatibility import check_source_compatibility, compute_scoped_source_fingerprint
from studio.evidence.integrity import ArtifactRecord, detect_duplicates, verify_artifact_record
from studio.evidence.lineage import check_event_chronology, validate_lineage
from tests.evidence.helpers import raw_receipt

import hashlib


def test_artifact_record_verifies_disk_content_and_detects_corruption(tmp_path):
    content = b"artifact-bytes"
    (tmp_path / "a.bin").write_bytes(content)
    record = ArtifactRecord(
        artifact_id="a", artifact_type="test", logical_location="a.bin",
        content_fingerprint=hashlib.sha256(content).hexdigest(), byte_size=len(content),
        created_at_utc="2026-01-01T00:00:00Z", producing_execution_id="exec-1",
        privacy_classification="public", availability_classification="on_disk",
    )
    ok, finding = verify_artifact_record(record, base_dir=tmp_path)
    assert ok and finding is None

    bad = ArtifactRecord(**{**record.__dict__, "content_fingerprint": "0" * 64})
    ok, finding = verify_artifact_record(bad, base_dir=tmp_path)
    assert not ok and finding.code == "ARTIFACT_CHECKSUM_MISMATCH"


def test_local_private_missing_is_distinct_in_sanitized_review(tmp_path):
    record = ArtifactRecord(
        artifact_id="private", artifact_type="frame", logical_location="missing.jpg",
        content_fingerprint="a" * 64, byte_size=10, created_at_utc="2026-01-01T00:00:00Z",
        producing_execution_id="exec-1", privacy_classification="local_private",
        availability_classification="local_only_unavailable_in_cloud",
    )
    ok, finding = verify_artifact_record(record, base_dir=tmp_path, verification_level="SANITIZED_INDEPENDENT_REVIEW")
    assert not ok
    assert finding.code == "LOCAL_PRIVATE_ARTIFACT_UNAVAILABLE"
    ok, public_finding = verify_artifact_record(
        ArtifactRecord(**{**record.__dict__, "privacy_classification": "public"}),
        base_dir=tmp_path, verification_level="SANITIZED_INDEPENDENT_REVIEW",
    )
    assert not ok and public_finding.code == "ARTIFACT_MISSING"


def test_detect_duplicates_separates_identical_conflicting_logical_and_artifacts():
    identical = raw_receipt("same", {"logical_job_id": "job-1", "result": 1})
    copy = dict(identical)
    conflict = dict(identical)
    conflict["observations"] = {"logical_job_id": "job-1", "result": 2}
    artifact = {"artifact_id": "art-1", "path": "a.bin", "sha256": "a" * 64}
    a = raw_receipt("a1", {"logical_job_id": "job-a"}, artifact_references=[artifact])
    b = raw_receipt("a2", {"logical_job_id": "job-b"}, artifact_references=[artifact])
    report = detect_duplicates([identical, copy, conflict, a, b])
    assert report["has_conflicts"]
    assert report["conflicting_duplicate_ids"] == ["same"]
    assert len(report["deduplicated_receipts"]) == 2
    assert report["conflicting_logical_jobs"]
    assert report["duplicate_artifacts"] == [{"artifact_key": "art-1", "execution_ids": ["a1", "a2"], "conflicting_fingerprints": False}]


def test_lineage_missing_parent_cycles_and_chronology():
    child = raw_receipt("child", parent_execution_ids=["missing"])
    ok, findings = validate_lineage([child])
    assert ok and findings[0].severity == "WARNING"
    ok, findings = validate_lineage([child], require_known_parents=True)
    assert not ok and any(f.code == "LINEAGE_PARENT_MISSING" for f in findings)

    a = raw_receipt("a", parent_execution_ids=["b"])
    b = raw_receipt("b", parent_execution_ids=["a"])
    ok, findings = validate_lineage([a, b])
    assert not ok and any(f.code == "LINEAGE_CYCLE" for f in findings)

    parent = raw_receipt("parent", started_at_utc="2026-01-02T00:00:00Z", finished_at_utc="2026-01-02T00:00:01Z")
    child = raw_receipt("child", parent_execution_ids=["parent"], finished_at_utc="2026-01-01T00:00:01Z")
    ok, findings = validate_lineage([parent, child])
    assert not ok and any(f.code == "LINEAGE_CHRONOLOGY_INVALID" for f in findings)


def test_event_chronology_detects_timestamp_and_sequence_regression():
    events = [
        {"timestamp_utc": "2026-01-01T00:00:00Z", "seq": 1},
        {"timestamp_utc": "2026-01-01T00:00:02Z", "seq": 2},
    ]
    assert check_event_chronology(events)[0]
    bad = [events[1], events[0]]
    ok, findings = check_event_chronology(bad)
    assert not ok and any(f.code == "EVENT_TIMESTAMP_OUT_OF_ORDER" for f in findings)


def _campaign_receipt(execution_id, logical_job, **obs):
    base = {
        "protocol_id": "p1", "dataset_id": "d1", "configuration_fingerprint": "cfg",
        "backend_fingerprint": "backend", "algorithm_revision": "alg", "hardware_class": "h2d",
        "execution_class": "INTEGRATION_TEST", "logical_job_id": logical_job,
    }
    base.update(obs)
    return raw_receipt(execution_id, base)


def _manifest():
    return CampaignManifest(
        campaign_id="campaign-1", protocol_id="p1", protocol_frozen_at_utc="2025-12-31T00:00:00Z",
        dataset_id="d1", configuration_fingerprint="cfg", backend_fingerprint="backend",
        algorithm_revision="alg", hardware_class="h2d", execution_class="INTEGRATION_TEST",
        scheduled_logical_jobs=["job-1", "job-2"],
    )


def test_campaign_accepts_compatible_population_and_deduplicates_retry_denominator():
    rows = [_campaign_receipt("e1", "job-1"), _campaign_receipt("e2", "job-1"), _campaign_receipt("e3", "job-2")]
    ok, findings = validate_campaign_compatibility(rows, _manifest())
    assert ok, [f.message for f in findings]

    inflated = [dict(row) for row in rows]
    inflated[0]["observations"] = dict(inflated[0]["observations"], qualified_job_count=3)
    ok, findings = validate_campaign_compatibility(inflated, _manifest())
    assert not ok and any(f.code == "LOGICAL_JOB_COUNT_INFLATED" for f in findings)


def test_campaign_rejects_cross_campaign_missing_reuse_and_pre_freeze_confirmation():
    foreign = _campaign_receipt("e1", "job-1", campaign_id="other") if False else _campaign_receipt("e1", "job-1")
    foreign["campaign_id"] = "other"
    ok, findings = validate_campaign_compatibility([foreign], _manifest())
    assert not ok and any(f.code == "CAMPAIGN_MISMATCH" for f in findings)

    early = _campaign_receipt("e2", "job-1", confirmation=True)
    early["started_at_utc"] = "2025-12-30T00:00:00Z"
    early["campaign_id"] = "campaign-1"
    ok, findings = validate_campaign_compatibility([early], _manifest())
    assert not ok and any(f.code == "PROTOCOL_NOT_FROZEN_BEFORE_EXECUTION" for f in findings)


def test_scoped_source_fingerprint_ignores_unrelated_documentation(tmp_path):
    scope = tmp_path / "studio" / "evidence"
    scope.mkdir(parents=True)
    (scope / "module.py").write_text("VALUE = 1\n")
    first = compute_scoped_source_fingerprint("evidence_integrity", repo_root=tmp_path)
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "unrelated.md").write_text("documentation edit\n")
    second = compute_scoped_source_fingerprint("evidence_integrity", repo_root=tmp_path)
    assert first["fingerprint"] == second["fingerprint"]
    assert first["files"] == [{"path": "studio/evidence/module.py", "sha256": hashlib.sha256((scope / "module.py").read_bytes()).hexdigest()}]

    compatible, warning = check_source_compatibility("fp", "fp", dirty_relevant_files=["studio/evidence/module.py"])
    assert compatible and warning.severity == "WARNING"
    compatible, mismatch = check_source_compatibility("fp", "other")
    assert not compatible and mismatch.code == "SOURCE_FINGERPRINT_MISMATCH"
