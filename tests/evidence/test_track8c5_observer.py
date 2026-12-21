"""Track 8C.5 observer telemetry, capture, and recovery regressions."""
from __future__ import annotations

from io import BytesIO
from pathlib import Path

from PIL import Image

from studio.observation.configuration import ObservationConfig
from studio.observation.lifecycle import PrintLifecycle
from studio.observation.telemetry import extract_job_from_states, normalize_job_reading
from studio.observation.worker import ObserverWorker

GPU = {"vram_mb": 16384, "gaming_deferral": False, "cpu_count": 8}


def _png(seed: int) -> bytes:
    img = Image.new("RGB", (48, 48), (seed % 250, 80, 120))
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_total_layers_are_not_current_layer():
    event = extract_job_from_states(
        {"print_status": "running", "print_progress": "0.2", "total_layer_count": "270", "online": "on"},
        now=10.0,
    )
    assert event["total_layers"] == 270
    assert event["current_layer"] is None
    assert event["layer"] is None
    poll = normalize_job_reading(
        {"print_status": "running", "progress": 0.2, "total_layers": 270, "current_layer": None},
        now=10.0,
        source="ha_poll",
    )
    assert poll["current_layer"] is None
    assert poll["total_layers"] == 270


def test_out_of_order_telemetry_does_not_rewrite_progress(tmp_path: Path):
    cfg = ObservationConfig(resource_mode="OBSERVATION_ONLY", auto_inspect=False).validated()
    worker = ObserverWorker(root=tmp_path / "obs", config=cfg, hardware=GPU)
    worker.process_event(
        {"kind": "telemetry", "source": "ha_ws", "sequence": 2, "timestamp": 20.0, "state": "running", "progress": 61.0, "task_name": "part"},
        now=20.0,
        capture_fn=lambda: (_png(10), None),
    )
    worker.process_event(
        {"kind": "telemetry", "source": "ha_ws", "sequence": 1, "timestamp": 21.0, "state": "running", "progress": 9.0, "task_name": "part"},
        now=21.0,
        capture_fn=lambda: (_png(11), None),
    )
    assert worker.lifecycle.last_progress == 61.0
    assert worker._active_session["last_progress"] == 61.0
    saved = worker.repo.get_session(worker._active_session["occurrence_id"])
    assert saved["last_progress"] == 61.0
    assert worker._rejected_events


def test_sequence_scope_is_per_source():
    life = PrintLifecycle()
    first = life.apply({"kind": "telemetry", "source": "ha_ws", "sequence": 2, "timestamp": 1, "state": "running", "progress": 10}, now=1)
    second = life.apply({"kind": "telemetry", "source": "ha_poll", "sequence": 1, "timestamp": 2, "state": "running", "progress": 12}, now=2)
    assert first.get("rejected") is not True
    assert second.get("rejected") is not True
    assert life.last_progress == 12


def test_disconnect_does_not_close_active_print():
    life = PrintLifecycle()
    life.apply({"kind": "telemetry", "state": "running", "progress": 40, "task_name": "part"}, now=1)
    result = life.apply({"kind": "disconnect"}, now=2)
    assert result["state"] == "PRINTING"
    assert life.connectivity == "OFFLINE"


def test_followup_survives_restart(tmp_path: Path):
    root = tmp_path / "obs"
    cfg = ObservationConfig(resource_mode="OBSERVATION_ONLY", auto_inspect=False, post_completion_delay_s=60).validated()
    worker = ObserverWorker(root=root, config=cfg, hardware=GPU)
    worker.process_event(
        {"kind": "telemetry", "state": "running", "progress": 90, "task_name": "part", "timestamp": 1},
        now=1,
        capture_fn=lambda: (_png(20), None),
    )
    worker.process_event(
        {"kind": "telemetry", "state": "finish", "progress": 100, "task_name": "part", "timestamp": 12},
        now=12,
        capture_fn=lambda: (_png(21), None),
    )
    occ = worker._active_session["occurrence_id"]
    worker.process_event(
        {"kind": "telemetry", "state": "idle", "progress": 0, "task_name": "part", "timestamp": 13},
        now=13,
        capture_fn=lambda: (_png(22), None),
    )
    restarted = ObserverWorker(root=root, config=cfg, hardware=GPU)
    restarted._recover_session()
    assert any(row.get("status") == "pending" and row.get("occurrence_id") == occ for row in restarted._obligations)
    restarted.process_event(
        {"kind": "telemetry", "state": "idle", "progress": 0, "task_name": "part", "timestamp": 71},
        now=71,
        capture_fn=lambda: (_png(23), None),
    )
    result = restarted.tick(now=72, capture_fn=lambda: (_png(24), None))
    assert result.get("status") == "followup"
    frames = restarted.repo.list_frames(occ, limit=50)
    assert sum(1 for row in frames if row.get("capture_reason") == "post_completion_followup") == 1


def test_recovered_print_does_not_capture_until_the_same_job_is_confirmed(tmp_path: Path):
    root = tmp_path / "obs"
    cfg = ObservationConfig(resource_mode="OBSERVATION_ONLY", auto_inspect=False).validated()
    first = ObserverWorker(root=root, config=cfg, hardware=GPU)
    first.process_event(
        {"kind": "telemetry", "state": "running", "progress": 16, "task_name": "clicklock", "timestamp": 1},
        now=1,
        capture_fn=lambda: (_png(40), None),
    )
    occ = first._active_session["occurrence_id"]
    first.repo.save_session(first._active_session)
    restarted = ObserverWorker(root=root, config=cfg, hardware=GPU)
    restarted._recover_session()
    result = restarted.process_event(
        {"kind": "telemetry", "state": "idle", "progress": 0, "task_name": "iphone-case", "timestamp": 2},
        now=2,
        capture_fn=lambda: (_png(41), None),
    )
    assert result["captured"] is None
    assert restarted._awaiting_recovery_confirmation is True
    frames = restarted.repo.list_frames(occ, limit=20)
    assert all(row.get("capture_reason") != "initial_reference" or row.get("epoch") == 1 for row in frames)


def test_other_jobs_completion_does_not_close_the_recovered_print():
    life = PrintLifecycle()
    life.apply({"kind": "telemetry", "state": "running", "progress": 16, "task_name": "clicklock", "timestamp": 1}, now=1)
    result = life.apply({"kind": "telemetry", "state": "idle", "progress": 0, "task_name": "iphone-case", "timestamp": 2}, now=2)
    assert result["rejected"] is True
    assert life.state == "PRINTING"
    assert life.last_task_name == "clicklock"


def test_same_filename_starts_a_new_occurrence(tmp_path: Path):
    cfg = ObservationConfig(resource_mode="OBSERVATION_ONLY", auto_inspect=False).validated()
    worker = ObserverWorker(root=tmp_path / "obs", config=cfg, hardware=GPU)
    worker.process_event(
        {"kind": "telemetry", "state": "running", "progress": 10, "task_name": "job-a", "gcode_filename": "part.gcode", "timestamp": 1},
        now=1,
        capture_fn=lambda: (_png(30), None),
    )
    first = worker._active_session["occurrence_id"]
    worker.process_event(
        {"kind": "telemetry", "state": "finish", "progress": 100, "task_name": "job-a", "gcode_filename": "part.gcode", "timestamp": 2},
        now=2,
        capture_fn=lambda: (_png(31), None),
    )
    worker.process_event(
        {"kind": "telemetry", "state": "running", "progress": 1, "task_name": "job-b", "gcode_filename": "part.gcode", "timestamp": 3},
        now=3,
        capture_fn=lambda: (_png(32), None),
    )
    assert worker._active_session["occurrence_id"] != first
    assert worker._last_frame_occurrence == worker._active_session["occurrence_id"]
