"""Track 8C.5 inspection predecessor, lease, and gaming regressions."""
from __future__ import annotations

from io import BytesIO
from pathlib import Path

from PIL import Image

from studio.observation.configuration import ObservationConfig
from studio.observation.inspection_queue import DurableInspectionQueue
from studio.observation.worker import ObserverWorker

GPU = {"vram_mb": 16384, "gaming_deferral": False, "cpu_count": 8}


def _png(seed: int) -> bytes:
    img = Image.new("RGB", (48, 48), (seed % 250, 40, 90))
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_first_frame_has_no_predecessor_and_later_frame_uses_earlier_distinct_image(tmp_path: Path):
    cfg = ObservationConfig(resource_mode="BALANCED", auto_inspect=True).validated()
    worker = ObserverWorker(root=tmp_path / "obs", config=cfg, hardware=GPU)
    seen = []

    def inspect_fn(data, **kwargs):
        seen.append(kwargs.get("previous_frame"))
        return {"inspection_id": f"ins-{len(seen)}", "assessment": "INSUFFICIENT_EVIDENCE", "model": None}

    worker.process_event(
        {"kind": "telemetry", "state": "running", "progress": 1, "task_name": "part", "timestamp": 1},
        now=1,
        capture_fn=lambda: (_png(1), None),
    )
    worker.process_event(
        {"kind": "telemetry", "state": "running", "progress": 50, "task_name": "part", "timestamp": 80},
        now=80,
        capture_fn=lambda: (_png(2), None),
    )
    first = worker.process_one_inspection(inspect_fn=inspect_fn, now=81)
    second = worker.process_one_inspection(inspect_fn=inspect_fn, now=82)
    assert first["status"] == "completed"
    assert second["status"] == "completed"
    assert seen[0] is None
    assert seen[1] is not None
    assert seen[1] != seen[0]


def test_expired_lease_cannot_publish_after_reclaim(tmp_path: Path):
    queue = DurableInspectionQueue(tmp_path / "queue.sqlite3")
    queue.enqueue(
        occurrence_id="occ-a",
        frame_id="fr-1",
        frame_path=str(tmp_path / "frame.png"),
        frame_content_fingerprint="abc",
        capture_timestamp=1.0,
        capture_reason="first_layers",
        requested_model="qwen3.5:9b",
        now=1.0,
    )
    first = queue.claim_next_job("worker-a", lease_s=5.0, now=10.0)
    queue.recover_expired_leases(now=16.0)
    second = queue.claim_next_job("worker-b", lease_s=30.0, now=17.0)
    late = queue.complete_job(
        first["inspection_job_id"],
        result_id="res-a",
        payload={"assessment": "late"},
        attempt_id=first["attempt_id"],
        worker_id="worker-a",
        now=18.0,
    )
    published = queue.complete_job(
        second["inspection_job_id"],
        result_id="res-b",
        payload={"assessment": "ok"},
        attempt_id=second["attempt_id"],
        worker_id="worker-b",
        now=19.0,
    )
    assert late.get("published") is False
    assert published.get("published") is True
    assert queue.list_results()[0]["result_id"] == "res-b"


def test_gaming_mode_makes_zero_model_calls(tmp_path: Path):
    cfg = ObservationConfig(resource_mode="GAMING", auto_inspect=True).validated()
    worker = ObserverWorker(root=tmp_path / "obs", config=cfg, hardware=GPU)
    calls = {"n": 0}

    def inspect_fn(*_args, **_kwargs):
        calls["n"] += 1
        return {"inspection_id": "ins-x", "assessment": "ok"}

    worker.process_event(
        {"kind": "telemetry", "state": "running", "progress": 1, "task_name": "part", "timestamp": 1},
        now=1,
        capture_fn=lambda: (_png(4), None),
    )
    result = worker.process_one_inspection(inspect_fn=inspect_fn, now=2)
    assert result["status"] == "deferred_policy"
    assert result.get("model_calls") == 0
    assert calls["n"] == 0
    assert worker.inspect_queue.pending_count() >= 1
