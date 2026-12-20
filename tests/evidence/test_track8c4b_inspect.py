"""Independent 3MF inspection and smoke expected-outcome checks."""
from __future__ import annotations

from pathlib import Path

from benchmarks.track8c4.inspect_3mf import inspect_sliced_3mf
from benchmarks.track8c4b.campaign import expected_smoke_outcome


def test_inspect_missing_3mf(tmp_path: Path):
    result = inspect_sliced_3mf(tmp_path / "missing.3mf")
    assert result["ok"] is False
    assert result["reason"] == "missing_artifact"


def test_variant_mismatch_requires_explicit_unavailable():
    case = {"id": "smoke_variant_mismatch:petg:track6c"}
    failed = expected_smoke_outcome(case, {"status": "SUCCEEDED", "detail": None})
    assert failed["passed"] is False
    passed = expected_smoke_outcome(case, {
        "status": "REJECTED",
        "detail": "explicit_variant_unavailable. The requested filament was not replaced.",
    })
    assert passed["passed"] is True
