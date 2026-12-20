"""Track 8C.1 durable inspection queue, gaming deferral, restart recovery, and lifecycle replays."""

from __future__ import annotations

import hashlib
import time
from pathlib import Path

from studio.observation.configuration import ObservationConfig
from studio.observation.health import build_health_report, write_worker_state
from studio.observation.inspection_queue import DurableInspectionQueue
from studio.observation.lifecycle import PrintLifecycle
from studio.observation.worker import ObserverWorker


def _png_bytes(seed: bytes) -> bytes:
    from io import BytesIO
    from PIL import Image
    val = seed[0] % 250
    img = Image.new("RGB", (64, 64), (val, 100, 150))
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


GPU_HARDWARE = {"vram_mb": 16384, "gaming_deferral": False, "cpu_count": 8}
CPU_HARDWARE = {"vram_mb": None, "gaming_deferral": False, "cpu_count": 4}


def test_durable_queue_gaming_deferral_and_restart(tmp_path: Path) -> None:
    root = tmp_path / "obs"
    cfg = ObservationConfig(resource_mode="GAMING", auto_inspect=True).validated()
    w1 = ObserverWorker(root=root, config=cfg, hardware=GPU_HARDWARE)

    # Enqueue 3 keyframes while in gaming mode
    frames = [_png_bytes(b"\x10"), _png_bytes(b"\x50"), _png_bytes(b"\x90")]
    idx = {"i": 0}

    def fake_cam():
        data = frames[idx["i"] % len(frames)]
        idx["i"] += 1
        return data, None

    t0 = 1000.0
    w1.process_event({"kind": "telemetry", "state": "running", "progress": 1.0, "layer": 1, "task_name": "part_a"}, now=t0, capture_fn=fake_cam)
    w1.process_event({"kind": "telemetry", "state": "running", "progress": 50.0, "layer": 50, "task_name": "part_a"}, now=t0 + 600, capture_fn=fake_cam)
    w1.process_event({"kind": "telemetry", "state": "finish", "progress": 100.0, "layer": 100, "task_name": "part_a"}, now=t0 + 1200, capture_fn=fake_cam)

    pending_before = w1.inspect_queue.pending_count()
    assert pending_before >= 1

    # While gaming, process_one_inspection defers WITHOUT dropping
    res_gaming = w1.process_one_inspection(now=t0 + 1205)
    assert res_gaming["status"] == "deferred_policy"
    assert w1.inspect_queue.pending_count() == pending_before

    # Simulate full observer restart with gaming cleared
    cfg2 = ObservationConfig(resource_mode="FULL_PERFORMANCE", auto_inspect=True).validated()
    w2 = ObserverWorker(root=root, config=cfg2, hardware=GPU_HARDWARE)
    assert w2.inspect_queue.pending_count() == pending_before

    called = []

    def fake_inspect(data: bytes, **kwargs):
        called.append(kwargs["frame_ids"][0])
        return {
            "inspection_id": f"ins-{hashlib.sha256(data).hexdigest()[:8]}",
            "model": "qwen3.5:9b",
            "assessment": "INSUFFICIENT_EVIDENCE",
            "observation": "test",
            "fusion": {"assessment": "INSUFFICIENT_EVIDENCE", "escalate_alert": False},
        }

    drained = 0
    while w2.inspect_queue.pending_count() > 0:
        assert drained < pending_before + 1
        out = w2.process_one_inspection(inspect_fn=fake_inspect, now=t0 + 1300)
        assert out["status"] == "completed"
        drained += 1

    assert len(called) == pending_before
    results = w2.inspect_queue.list_results()
    assert len(results) == pending_before
    assert len({r["inspection_job_id"] for r in results}) == pending_before

    # Repeated restart must not duplicate completed jobs.
    w3 = ObserverWorker(root=root, config=cfg2, hardware=GPU_HARDWARE)
    assert w3.inspect_queue.pending_count() == 0
    assert len(w3.inspect_queue.list_results()) == pending_before


def test_queue_cpu_only_low_resource_and_environment_override(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "obs"
    cfg = ObservationConfig(resource_mode="FULL_PERFORMANCE", auto_inspect=True).validated()
    worker = ObserverWorker(root=root, config=cfg, hardware=CPU_HARDWARE)
    worker.inspect_queue.enqueue(
        occurrence_id="o1", frame_id="f1", frame_content_fingerprint="a",
        capture_reason="completion", now=1.0,
    )
    deferred = worker.process_one_inspection(now=2.0)
    assert deferred["status"] == "deferred_policy"
    assert worker.inspect_queue.pending_count() == 1

    low = ObserverWorker(
        root=root,
        config=ObservationConfig(resource_mode="LOW_RESOURCE", auto_inspect=True).validated(),
        hardware=GPU_HARDWARE,
    )
    assert low.process_one_inspection(now=3.0)["status"] == "deferred_policy"
    assert low.inspect_queue.pending_count() == 1

    monkeypatch.setenv("AI3D_GAMING", "1")
    gaming = ObserverWorker(
        root=root,
        config=ObservationConfig(resource_mode="FULL_PERFORMANCE", auto_inspect=True).validated(),
        hardware=GPU_HARDWARE,
    )
    assert gaming.process_one_inspection(now=4.0)["status"] == "deferred_policy"
    assert gaming.inspect_queue.pending_count() == 1


def test_priority_order_and_lease_recovery(tmp_path: Path) -> None:
    q = DurableInspectionQueue(tmp_path / "q.sqlite3")
    q.enqueue(occurrence_id="o1", frame_id="f_mile", frame_content_fingerprint="a", capture_reason="periodic_milestone", now=10.0)
    q.enqueue(occurrence_id="o1", frame_id="f_fail", frame_content_fingerprint="b", capture_reason="terminal_failure", now=12.0)
    q.enqueue(occurrence_id="o1", frame_id="f_comp", frame_content_fingerprint="c", capture_reason="completion", now=11.0)

    first = q.claim_next_job("w1", lease_s=10.0, now=15.0)
    assert first is not None and first["frame_id"] == "f_fail"

    # Simulate worker crash: lease expires
    recovered = q.recover_expired_leases(now=30.0)
    assert recovered == 1

    # Re-claim succeeds and preserves priority
    again = q.claim_next_job("w2", lease_s=30.0, now=31.0)
    assert again is not None and again["frame_id"] == "f_fail"

    # Complete twice is idempotent
    r1 = q.complete_job(again["inspection_job_id"], result_id="res-1", payload={"model": "m", "assessment": "ok"}, now=32.0)
    r2 = q.complete_job(again["inspection_job_id"], result_id="res-2", payload={"model": "m", "assessment": "ok"}, now=33.0)
    assert r1["idempotent_replay"] is False
    assert r2["idempotent_replay"] is True and r2["result_id"] == "res-1"

    next_job = q.claim_next_job("w2", lease_s=30.0, now=34.0)
    assert next_job is not None and next_job["frame_id"] == "f_comp"


def test_cross_occurrence_isolation(tmp_path: Path) -> None:
    root = tmp_path / "obs"
    cfg = ObservationConfig(resource_mode="BALANCED", auto_inspect=False).validated()
    w = ObserverWorker(root=root, config=cfg, hardware=GPU_HARDWARE)

    w.process_event({"kind": "telemetry", "state": "running", "progress": 10.0, "layer": 10, "task_name": "job1"}, now=100.0, capture_fn=lambda: (_png_bytes(b"\x20"), None))
    occ1 = w._active_session["occurrence_id"]
    assert w._last_frame_occurrence == occ1

    w.process_event({"kind": "telemetry", "state": "finish", "progress": 100.0, "layer": 100, "task_name": "job1"}, now=200.0, capture_fn=lambda: (_png_bytes(b"\x21"), None))
    w.process_event({"kind": "telemetry", "state": "running", "progress": 1.0, "layer": 1, "task_name": "job2"}, now=300.0, capture_fn=lambda: (None, "skip"))
    occ2 = w._active_session["occurrence_id"]
    assert occ2 != occ1
    # Previous frame bytes from occ1 must NOT leak into occ2
    assert w._last_frame_bytes is None
    assert w._last_frame_occurrence == occ2


def test_health_recomputes_telemetry_fresh_dynamically(tmp_path: Path) -> None:
    import os
    now = time.time()
    write_worker_state(tmp_path, {
        "pid": os.getpid(),
        "started_at": now - 500,
        "last_heartbeat": now - 1,
        "last_telemetry_at": now - 9999,
        "telemetry_fresh": True,  # stale cached boolean
    })
    rep = build_health_report(tmp_path, heartbeat_stale_s=45.0, telemetry_stale_s=60.0)
    assert rep["worker_running"] is True
    assert rep["telemetry_fresh"] is False


def test_lifecycle_replay_18_scenarios() -> None:
    scenarios = [
        ("normal_print", [{"kind": "telemetry", "state": "running", "progress": 1}, {"kind": "telemetry", "state": "running", "progress": 50}, {"kind": "telemetry", "state": "finish", "progress": 100, "completion_confirmed": True}, {"kind": "telemetry", "state": "idle", "progress": 0}]),
        ("active_at_startup", [{"kind": "telemetry", "state": "running", "progress": 40}, {"kind": "telemetry", "state": "finish", "progress": 100}]),
        ("two_identical_jobs", [{"kind": "telemetry", "state": "running", "progress": 10}, {"kind": "telemetry", "state": "finish", "progress": 100}, {"kind": "telemetry", "state": "idle", "progress": 0}, {"kind": "telemetry", "state": "running", "progress": 1}, {"kind": "telemetry", "state": "finish", "progress": 100}]),
        ("stuck_at_100_active", [{"kind": "telemetry", "state": "running", "progress": 100}, {"kind": "telemetry", "state": "running", "progress": 100}, {"kind": "telemetry", "state": "finish", "progress": 100}]),
        ("pause_resume", [{"kind": "telemetry", "state": "running", "progress": 25}, {"kind": "telemetry", "state": "pause", "progress": 25}, {"kind": "telemetry", "state": "running", "progress": 30}, {"kind": "telemetry", "state": "finish", "progress": 100}]),
        ("cancelled", [{"kind": "telemetry", "state": "running", "progress": 20}, {"kind": "telemetry", "state": "idle", "progress": 0}]),
        ("failed", [{"kind": "telemetry", "state": "running", "progress": 20}, {"kind": "telemetry", "state": "failed", "progress": 20}, {"kind": "telemetry", "state": "idle", "progress": 0}]),
        ("missing_completion", [{"kind": "telemetry", "state": "running", "progress": 80}, {"kind": "telemetry", "state": "idle", "progress": 0}]),
        ("camera_loss", [{"kind": "telemetry", "state": "running", "progress": 30}, {"kind": "camera_error"}, {"kind": "telemetry", "state": "running", "progress": 45}]),
        ("ha_restart", [{"kind": "telemetry", "state": "running", "progress": 20}, {"kind": "disconnect"}, {"kind": "telemetry", "state": "running", "progress": 25}]),
        ("observer_crash", [{"kind": "telemetry", "state": "running", "progress": 50}, {"kind": "observer_restart"}, {"kind": "telemetry", "state": "running", "progress": 55}]),
        ("printer_restart", [{"kind": "telemetry", "state": "running", "progress": 15}, {"kind": "disconnect"}, {"kind": "telemetry", "state": "idle", "progress": 0}]),
        ("internet_out_lan_ok", [{"kind": "telemetry", "state": "running", "progress": 10}, {"kind": "telemetry", "state": "running", "progress": 60}]),
        ("delayed_telemetry", [{"kind": "telemetry", "state": "running", "progress": 20, "sequence": 2}, {"kind": "telemetry", "state": "running", "progress": 10, "sequence": 1}]),
        ("out_of_order_telemetry", [{"kind": "telemetry", "state": "running", "progress": 40, "sequence": 5}, {"kind": "telemetry", "state": "running", "progress": 35, "sequence": 4}]),
        ("terminal_disagreement", [{"kind": "telemetry", "state": "running", "progress": 90}, {"kind": "telemetry", "state": "failed", "progress": 90}, {"kind": "telemetry", "state": "finish", "progress": 100}]),
        ("immediate_object_removal", [{"kind": "telemetry", "state": "finish", "progress": 100}, {"kind": "telemetry", "state": "idle", "progress": 0}]),
        ("immediate_new_job", [{"kind": "telemetry", "state": "running", "progress": 50}, {"kind": "telemetry", "state": "finish", "progress": 100}, {"kind": "telemetry", "state": "running", "progress": 1}]),
    ]
    assert len(scenarios) == 18
    for name, steps in scenarios:
        lc = PrintLifecycle()
        t = 1000.0
        for ev in steps:
            payload = dict(ev)
            payload.setdefault("task_name", name)
            lc.apply(payload, now=t)
            t += 10.0
        assert lc.state != ""
        if name == "normal_print":
            assert lc.printer_reported_complete is True or lc.state in {"IDLE", "COMPLETED", "COMPLETION_PENDING"}
        if name == "failed":
            assert lc.state in {"FAILED", "IDLE"}
