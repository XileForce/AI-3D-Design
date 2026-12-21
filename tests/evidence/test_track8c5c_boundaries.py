"""Run in tests/evidence/test_track8c5c_boundaries.py. Never contacts hardware."""
from io import BytesIO
import time
from PIL import Image
from studio.observation.configuration import ObservationConfig, save_config
from studio.observation.worker import ObserverWorker
from studio.observation.http import build_review
from benchmarks.track8c4d.verify import verify_real_job, verify_pilot_audit
from tests.evidence.synth_3mf import write_synth_3mf


def worker(root):
    cfg = ObservationConfig(resource_mode="BALANCED", auto_inspect=True,
                            post_completion_delay_s=60)
    return ObserverWorker(root, cfg, hardware={"vram_mb": 16384, "gaming_deferral": False})


def shot(i):
    buf = BytesIO()
    Image.new("RGB", (48, 48), (int(i) % 250, 50, 80)).save(buf, format="PNG")
    return buf.getvalue(), None


def send(w, t, state="running", pct=61, name="A", ok=True, **other):
    msg = dict(kind="telemetry", state=state, progress=pct, task_name=name,
               gcode_filename=name + ".gcode", timestamp=t, **other)
    return w.process_event(msg, now=t, capture_fn=lambda: shot(t) if ok else (None, "timeout"))


def review(w):
    return build_review(w.root, w._active_session["occurrence_id"])


def test_same_job_reprint(tmp_path):
    w = worker(tmp_path)
    send(w, 1)
    send(w, 12, "finish", 100)
    first = review(w)["occurrence_id"]
    send(w, 13, "running", 1)
    send(w, 14, "running", 2)
    w.tick(now=72, capture_fn=lambda: shot(72))
    old = build_review(w.root, first)
    assert not any(f["epoch"] >= 13 for f in old["frames"])
    assert review(w)["occurrence_id"] != first


def test_layer_reset(tmp_path):
    w = worker(tmp_path)
    send(w, 1, current_layer=23, total_layers=90)
    send(w, 2, pct=1, name="B")
    assert (review(w)["current_layer"], review(w)["total_layers"]) == (None, None)


def test_completion_is_first_event_after_restart(tmp_path):
    w = worker(tmp_path)
    send(w, 1)
    v = worker(tmp_path)
    v._recover_session()
    t = time.time() + 1
    send(v, t, "finish", 100)
    assert review(v)["printer_reported_complete"] is True


def followups(root, first_ok):
    w = worker(root)
    send(w, 1)
    send(w, 12, "finish", 100, ok=first_ok)
    send(w, 13, "idle", 0)
    v = worker(root)
    v._recover_session()
    send(v, 71, "idle", 0)
    v.tick(now=72, capture_fn=lambda: shot(72))
    send(v, 73, "idle", 0)
    return sum(f["reason"] == "post_completion_followup" for f in review(v)["frames"])


def test_timer_and_event_share_one_followup(tmp_path):
    assert followups(tmp_path, True) == 1


def test_missed_completion_photo_still_gets_followup(tmp_path):
    assert followups(tmp_path, False) == 1


def test_reclaimed_worker_is_invisible(tmp_path):
    w = worker(tmp_path)
    send(w, 1)
    reclaimed = []

    def delayed(data, **kw):
        w.inspect_queue.recover_expired_leases(now=130)
        reclaimed.append(w.inspect_queue.claim_next_job("B", lease_s=120, now=132))
        return {"inspection_id": "old", "assessment": "POSSIBLE_ANOMALY"}

    w.process_one_inspection(now=2, inspect_fn=delayed)
    assert reclaimed and reclaimed[0]
    assert not w.inspect_queue.list_results()
    assert review(w)["visual_assessment"] is None


def test_late_inspection_does_not_change_new_print(tmp_path):
    w = worker(tmp_path)
    send(w, 1)
    first = review(w)["occurrence_id"]
    send(w, 2, pct=1, name="B")
    before = w.scheduler.anomaly_until
    seen = []

    def alert(data, **kw):
        seen.append(kw["occurrence_id"])
        return dict(inspection_id="late", assessment="POSSIBLE_ANOMALY",
                    fusion={"escalate_alert": True})

    w.process_one_inspection(now=3, inspect_fn=alert)
    assert seen == [first]
    assert w.scheduler.anomaly_until == before
    assert w.repo.get_session(first)["lifecycle_snapshot"]["last_task_name"] == "A"


def test_chronology_when_completion_is_prioritized(tmp_path):
    w = worker(tmp_path)
    send(w, 1)
    send(w, 2, "finish", 100)
    history = {}

    def record(data, **kw):
        history[data] = kw["previous_inspections"]
        return dict(inspection_id=f"i{len(history)}", frame_ids=kw["frame_ids"],
                    assessment="POSSIBLE_ANOMALY")

    for now in (3, 4):
        w.process_one_inspection(now=now, inspect_fn=record)
    assert len(history) == 2
    assert history[shot(1)[0]] == []


def test_changed_bytes_never_reach_inspector(tmp_path):
    w = worker(tmp_path)
    send(w, 1)
    path = w.root / review(w)["frames"][0]["relative_path"]
    path.write_bytes(shot(99)[0])
    calls = []
    w.process_one_inspection(now=2, inspect_fn=lambda data, **kw: calls.append(data) or {})
    assert not calls


def test_gaming_enabled_during_claim(tmp_path):
    w = worker(tmp_path)
    send(w, 1)
    claim = w.inspect_queue.claim_next_job

    def switch(*args, **kwargs):
        job = claim(*args, **kwargs)
        save_config(ObservationConfig(resource_mode="GAMING"), w.root)
        return job

    w.inspect_queue.claim_next_job = switch
    calls = []
    w.process_one_inspection(now=2, inspect_fn=lambda data, **kw: calls.append(data) or {})
    assert not calls
    assert not w.inspect_queue.list_results()


def test_no_live_credit_for_synthetic_legacy(tmp_path):
    path = tmp_path / "control.3mf"
    digest = write_synth_3mf(path, filament="Bambu PLA Basic", grams=15, duration_s=20)
    job = dict(artifact=str(path), artifact_sha256=digest, filament_g=15, duration_s=20)
    assert verify_real_job(job, {"material": "pla"}, live=False)["content_passed"]
    result = verify_real_job(job, {"material": "pla", "allow_legacy_receipt": True})
    assert result["live_credit"] is False


def test_unobserved_selection_gets_no_credit(tmp_path):
    plan = dict(run_id="r", frozen=True, families=["box"], materials=["pla"],
                arms=["TRACK6C_BASELINE", "THREE_CANDIDATE", "PAIRWISE@8", "HIERARCHICAL_PAIRWISE@8"])
    selected = dict(status="SUCCEEDED", duration_s=1, fingerprint="a"*64,
                    receipt={"artifact_sha256": "b"*64})
    row = dict(case_id="box:pla:pilot", geometry_sha256="c"*64, baseline_duration_s=30,
               three_candidate=dict(evaluations=[], selected=selected))
    pilot = dict(run_id="r", status="COMPLETED", backend="REAL_BAMBU_STUDIO", cases=[row])
    assert not verify_pilot_audit(pilot, plan)["passed"]
