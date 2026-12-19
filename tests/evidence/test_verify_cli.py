"""Regression tests for the reusable independent verification CLI."""

import contextlib
import copy
import io
import json
from pathlib import Path

import pytest

from benchmarks.track8c2.positive_controls import receipt_for, valid_observations


def run_cli(*args):
    from studio.cli import main

    stdout = io.StringIO()
    stderr = io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = main(["verify", *map(str, args)])

    from types import SimpleNamespace

    return SimpleNamespace(returncode=code, stdout=stdout.getvalue(), stderr=stderr.getvalue())


def write_valid_registry(tmp_path: Path) -> tuple[Path, list[dict]]:
    receipts = []
    for _key, (contract, observations, artifacts) in valid_observations(tmp_path).items():
        receipts.append(receipt_for(contract, observations, artifacts=artifacts))
    path = tmp_path / "receipts.jsonl"
    path.write_text("".join(json.dumps(row, sort_keys=True) + "\n" for row in receipts), encoding="utf-8")
    return path, receipts


def write_invalid_registry(tmp_path: Path, target: str) -> Path:
    path, receipts = write_valid_registry(tmp_path)
    capabilities = {
        "observer": {"observer_lifecycle"},
        "vision": {"vision_inference"},
        "optimizer": {"optimizer_hybrid_reference"},
        "manufacturing": {"real_slicing_pairwise"},
        "integrity": {"evidence_integrity"},
        "all": {"production_safety_defaults"},
    }[target]
    invalid = copy.deepcopy(receipts)
    for receipt in invalid:
        if receipt["capability"] in capabilities:
            receipt["observations"] = {}
    out = tmp_path / f"invalid-{target}.jsonl"
    out.write_text("".join(json.dumps(row, sort_keys=True) + "\n" for row in invalid), encoding="utf-8")
    return out


def stdout_json(result):
    assert result.stderr == ""
    return json.loads(result.stdout)


def test_acceptance_track8c1_strict_audit_only_returns_evidence_exit_3():
    result = run_cli("acceptance", "--campaign", "track8c1", "--strict", "--audit-only", "--json")
    assert result.returncode == 3
    payload = stdout_json(result)
    assert payload["exit_code"] == 3
    assert payload["evidence_exit_code"] == 3
    assert payload["status_counts"]["INVALID_EVIDENCE"] == 24
    assert payload["status_counts"]["INCOMPATIBLE_EVIDENCE"] == 1
    assert payload["status_counts"]["PENDING_REAL_PHYSICAL_PRINT"] == 1


def test_nonstrict_audit_only_reports_invalid_evidence_but_returns_zero_after_clean_audit():
    result = run_cli("acceptance", "--campaign", "track8c1", "--audit-only", "--json")
    assert result.returncode == 0
    payload = stdout_json(result)
    assert payload["exit_code"] == 0
    assert payload["evidence_exit_code"] == 3
    assert payload["status_counts"]["INVALID_EVIDENCE"] == 24


def test_mutations_run_170_deterministic_cases_and_return_zero():
    result = run_cli("mutations", "--json")
    assert result.returncode == 0
    payload = stdout_json(result)
    assert payload["total_cases"] == 170
    assert payload["detected_cases"] == 170
    assert payload["unexpected_exceptions"] == 0
    assert payload["all_detected"] is True


def test_schema_accepts_clean_v2_receipts(tmp_path):
    registry, _ = write_valid_registry(tmp_path)
    result = run_cli("schema", "--registry", registry, "--json")
    assert result.returncode == 0
    payload = stdout_json(result)
    assert payload["stream"]["clean"] is True
    assert payload["stream"]["invalid_receipts"] == 0


def test_schema_rejects_corrupt_receipt(tmp_path):
    registry, receipts = write_valid_registry(tmp_path)
    corrupt = copy.deepcopy(receipts)
    corrupt[0].pop("execution_id")
    registry.write_text("".join(json.dumps(row, sort_keys=True) + "\n" for row in corrupt), encoding="utf-8")
    result = run_cli("schema", "--registry", registry, "--json")
    assert result.returncode == 3
    payload = stdout_json(result)
    assert payload["stream"]["clean"] is False
    assert payload["stream"]["invalid_receipts"] == 1


def test_safety_explain_is_actionable(tmp_path):
    registry, _ = write_valid_registry(tmp_path)
    result = run_cli("safety", "--registry", registry, "--explain")
    assert result.returncode == 0
    for text in ("Verdict:", "Verified:", "Missing:", "Conflicting:", "Next required action:"):
        assert text in result.stdout
    assert "Verdict: PASS" in result.stdout


@pytest.mark.parametrize("target", ["observer", "vision", "optimizer", "manufacturing", "integrity", "all"])
def test_targets_pass_on_synthetic_valid_fixtures(tmp_path, target):
    registry, _ = write_valid_registry(tmp_path)
    result = run_cli(target, "--registry", registry, "--campaign", "campaign-control", "--json")
    assert result.returncode == 0
    payload = stdout_json(result)
    assert payload["exit_code"] == 0
    assert payload["status_counts"]["PASS"] == len(payload["evaluations"])


@pytest.mark.parametrize("target", ["observer", "vision", "optimizer", "manufacturing", "integrity", "all"])
def test_targets_fail_on_invalid_fixtures(tmp_path, target):
    registry = write_invalid_registry(tmp_path, target)
    result = run_cli(target, "--registry", registry, "--campaign", "campaign-control", "--json")
    assert result.returncode != 0
    payload = stdout_json(result)
    assert payload["exit_code"] != 0
    assert any(row["status"] in {"INVALID_EVIDENCE", "FAIL", "INCOMPATIBLE_EVIDENCE", "MISSING_EVIDENCE"} for row in payload["evaluations"])

def test_backwards_compatible_evidence_negative_flag_runs_mutation_suite():
    result = run_cli("evidence", "--negative", "--json")
    assert result.returncode == 0
    payload = stdout_json(result)
    assert payload["target"] == "mutations"
    assert payload["total_cases"] == 170
    assert payload["all_detected"] is True
