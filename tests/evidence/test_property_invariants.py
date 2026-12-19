"""Fast pytest execution of the deterministic property-invariant suite."""

import os

os.environ.setdefault("TRACK8C2_PROPERTY_EXAMPLES", "100")

from benchmarks.track8c2.property_tests import run_property_tests


def test_property_invariants_fast_mode(tmp_path):
    result = run_property_tests(tmp_path / "property_tests.json")
    assert result["property_count"] == 10
    assert result["total_examples"] == 1000
    assert result["violations"] == 0
    assert all(row["examples"] == 100 for row in result["properties"])
