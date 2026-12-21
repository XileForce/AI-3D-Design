"""Track 8C.5 occurrence review and physical feedback regressions."""
from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path

from PIL import Image

from studio.experience.service import record_feedback
from studio.experience.store import ExperienceStore
from studio.observation.configuration import ObservationConfig
from studio.observation.http import build_review
from studio.observation.worker import ObserverWorker

GPU = {"vram_mb": 16384, "gaming_deferral": False, "cpu_count": 8}


def _png(seed: int) -> bytes:
    img = Image.new("RGB", (32, 32), (seed, 10, 20))
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_review_keeps_outcomes_independent_and_redacts_export(tmp_path: Path):
    root = tmp_path / "obs"
    cfg = ObservationConfig(resource_mode="OBSERVATION_ONLY", auto_inspect=False).validated()
    worker = ObserverWorker(root=root, config=cfg, hardware=GPU)
    worker.process_event(
        {"kind": "telemetry", "state": "running", "progress": 0.2, "total_layers": 270, "task_name": "part", "timestamp": 1},
        now=1,
        capture_fn=lambda: (_png(7), None),
    )
    occ = worker._active_session["occurrence_id"]
    review = build_review(root, occ)
    assert review["current_layer"] is None
    assert review["total_layers"] == 270
    assert review["physical_result"] == "unknown"
    assert review["confirmed_physical_success"] is False
    redacted = build_review(root, occ, redacted=True)
    blob = json.dumps(redacted)
    assert "relative_path" not in blob
    assert "part" not in blob


def test_feedback_submission_is_idempotent_and_occurrence_scoped(tmp_path: Path):
    store = ExperienceStore(tmp_path / "experience", profile="evaluation")
    first = record_feedback(
        store,
        identity={"occurrence_id": "occ-1", "submission_id": "sub-1"},
        rating="good",
        text="printed",
    )
    again = record_feedback(
        store,
        identity={"occurrence_id": "occ-1", "submission_id": "sub-1"},
        rating="good",
        text="printed",
    )
    other = record_feedback(
        store,
        identity={"occurrence_id": "occ-2", "submission_id": "sub-2"},
        rating="good",
        text="printed",
    )
    assert first.get("duplicate") is not True
    assert again.get("duplicate") is True
    assert other["physical_print_id"] != first["physical_print_id"]
