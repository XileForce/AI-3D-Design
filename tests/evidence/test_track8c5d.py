"""Offline regression cases. Use with the existing 8C.5C helpers."""
import time
from unittest.mock import patch
from tests.evidence.test_track8c5c_boundaries import worker, send, shot, review
from tests.evidence.synth_3mf import write_synth_3mf
from studio.observation.telemetry import HomeAssistantTelemetryStream, extract_job_from_states
from benchmarks.track8c4d.verify import verify_real_job


def make(root):
    # Keep even the review reader's implicit experience database in tmp_path.
    return worker(root / "observer")


def setup_function():
    # All review reads in this module are independent of human feedback.
    global override
    override = patch("studio.observation.http._physical_result", return_value="unknown")
    override.start()


def teardown_function():
    override.stop()


def test_delayed_terminal_for_previous_start(tmp_path):
    w = make(tmp_path)

    def event(t, start, status, pct):
        row = extract_job_from_states(
            dict(print_status=status, task_name="part", start_time=start,
                 print_progress=str(pct)), now=t)
        w.process_event(row, now=t, capture_fn=lambda: shot(t))

    a = "2026-12-01T10:00:00Z"
    b = "2026-12-01T11:00:00Z"
    event(1, a, "running", 30)
    first = review(w)["occurrence_id"]
    event(2, b, "running", 3)
    event(3, b, "running", 4)
    second = review(w)["occurrence_id"]
    assert first != second
    event(4, a, "finish", 100)
    event(5, b, "running", 5)
    assert review(w)["occurrence_id"] == second
    assert not review(w)["printer_reported_complete"]
    assert len(w.repo.list_sessions()) == 2


def test_start_only_change_reaches_reducer(tmp_path):
    seen = []
    stream = HomeAssistantTelemetryStream(on_event=seen.append, stop_check=lambda: False)
    for t in (1, 2):
        row = extract_job_from_states(
            dict(print_status="running", task_name="part", print_progress="31",
                 start_time=f"2026-12-0{t}T10:00:00Z"), now=t, source="ha_ws_event")
        stream._emit_if_new(row)
    assert len(seen) == 2


def test_no_periodic_photos_after_completion(tmp_path):
    w = make(tmp_path)
    send(w, 1)
    send(w, 12, "finish", 100)
    send(w, 13, "idle", 0)
    w.tick(now=72, capture_fn=lambda: shot(72))
    calls = []
    for t in (73, 180, 240, 300, 360, 600):
        w.process_event(dict(kind="telemetry", timestamp=t, state="idle",
                            task_name="A", progress=0), now=t,
                        capture_fn=lambda: calls.append(t) or shot(t))
    assert review(w)["printer_reported_complete"]
    assert not calls


def test_disconnect_does_not_authorize_restart_capture(tmp_path):
    w = make(tmp_path)
    send(w, 1)
    v = make(tmp_path)
    v._recover_session()
    t = time.time() + 2
    calls = []

    def capture():
        calls.append(1)
        return shot(91)

    v.process_event(dict(kind="disconnect", timestamp=t), now=t, capture_fn=capture)
    v.tick(now=t + 300, capture_fn=capture)
    assert calls == []


def test_crash_after_claim_before_camera_returns(tmp_path):
    w = make(tmp_path)
    send(w, 1)
    send(w, 12, "finish", 100)
    send(w, 13, "idle", 0)

    def interrupted():
        raise SystemExit("simulated stop")

    try:
        w.tick(now=72, capture_fn=interrupted)
    except SystemExit:
        pass
    v = make(tmp_path)
    v._recover_session()
    for t in (73, 85, 110, 140, 200):
        send(v, t, "idle", 0)
        v.tick(now=t, capture_fn=lambda: shot(t))
    result = review(v)
    n = sum(f["reason"] == "post_completion_followup" for f in result["frames"])
    assert n == 1 or (n == 0 and any(g.get("reason") == "post_completion_followup"
                                    for g in result["gaps"]))


def test_review_summarizes_latest_capture(tmp_path):
    w = make(tmp_path)
    send(w, 1)
    send(w, 12, "finish", 100)

    def inspect(data, **kw):
        first = data == shot(1)[0]
        return dict(inspection_id="first" if first else "last",
                    assessment="POSSIBLE_ANOMALY" if first else "INSUFFICIENT_EVIDENCE")

    for t in (20, 30):
        w.process_one_inspection(now=t, inspect_fn=inspect)
    assert len(w.inspect_queue.list_results()) == 2
    assert review(w)["visual_assessment"] == "INSUFFICIENT_EVIDENCE"


def test_changed_predecessor_is_excluded(tmp_path):
    w = make(tmp_path)
    send(w, 1)
    send(w, 12, "finish", 100)
    target = w.root / review(w)["frames"][0]["relative_path"]
    replacement = shot(99)[0]
    target.write_bytes(replacement)
    prior = []

    def inspect(data, **kw):
        prior.append(kw.get("previous_frame"))
        return dict(inspection_id="check", assessment="INSUFFICIENT_EVIDENCE")

    w.process_one_inspection(now=20, inspect_fn=inspect)
    assert replacement not in prior


def test_empty_independent_receipt(tmp_path):
    path = tmp_path / "synthetic.3mf"
    digest = write_synth_3mf(path, filament="Bambu PLA Basic", grams=15, duration_s=20)
    receipt = tmp_path / "receipt.json"
    receipt.write_text("{}", encoding="utf-8")
    job = dict(artifact=str(path), artifact_sha256=digest, execution_id="exec1",
               filament_g=15, duration_s=20)
    execution = dict(execution_id="exec1", artifact_sha256=digest, filament_g=15,
                     duration_s=20, evidence_class="REAL_SLICER", backend="REAL_BAMBU_STUDIO",
                     toolpath_verified=True, run_id="run1", configuration_fingerprint="b"*64)
    result = verify_real_job(job, dict(material="pla", execution=execution,
                                      execution_receipt_path=str(receipt)))
    assert result["live_credit"] is False
