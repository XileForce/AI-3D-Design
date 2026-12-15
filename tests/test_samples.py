"""The five sample designs still build and publish."""

import pytest

SAMPLES = [
    "rounded_tray",
    "mounting_bracket",
    "lidded_enclosure",
    "grip_pull",
    "swivel_clevis",
]


@pytest.mark.parametrize("name", SAMPLES)
def test_sample_publishes(name: str):
    from studio.pipeline import build_project

    summary = build_project(name, quality="draft")
    assert summary["result"] == "pass", summary.get("readiness")
    assert summary["readiness"] in {"GEOMETRY_VALIDATED", "VALIDATED_WITH_WARNINGS"}
    assert summary["stale"] is False
