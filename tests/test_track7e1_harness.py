from __future__ import annotations

import hashlib
import json
import subprocess
import zipfile
from pathlib import Path

import pytest
import trimesh

from benchmarks.track7e.harness import run_harness
from benchmarks.track7e.independent_audit import audit_qualification
from studio.slicer import MATERIAL_FILAMENT_MAP, NOZZLE_PROCESS_MAP


@pytest.fixture
def installation(tmp_path, monkeypatch):
    exe = tmp_path / "bambu-studio.exe"
    exe.write_bytes(b"simulated executable")
    (exe.parent / "version.txt").write_text("simulated-qualification", encoding="utf-8")
    monkeypatch.setenv("BAMBU_STUDIO_EXE", str(exe))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    profiles = tmp_path / "BambuStudio" / "system" / "BBL"
    files = {
        "machine": [f"Bambu Lab H2D {n:.1f} nozzle.json" for n in NOZZLE_PROCESS_MAP],
        "process": list(NOZZLE_PROCESS_MAP[0.4].values()),
        "filament": [MATERIAL_FILAMENT_MAP[m] for m in ("pla", "petg", "generic_petg")],
    }
    for folder, filenames in files.items():
        (profiles / folder).mkdir(parents=True)
        for filename in filenames:
            (profiles / folder / filename).write_text(json.dumps({"name": Path(filename).stem}), encoding="utf-8")
    return exe, profiles


class SimulatedProcess:
    def __init__(self, cmd, fault):
        self.cmd = cmd
        self.fault = fault
        self.killed = False
        self.returncode = 1 if fault == "failed" else 0

    def kill(self):
        self.killed = True

    def communicate(self, timeout=None):
        if self.killed:
            return "", ""
        if self.fault == "timeout":
            raise subprocess.TimeoutExpired(self.cmd, timeout)
        if self.fault in {"failed", "missing"}:
            return "", "simulated subprocess failure" if self.fault == "failed" else ""
        cmd = self.cmd
        assert cmd[cmd.index("--slice") + 1] == "0"
        out = Path(cmd[cmd.index("--export-3mf") + 1])
        if self.fault == "corrupt":
            out.write_bytes(b"corrupt 3mf")
            return "", ""
        settings = {}
        machine, process = cmd[cmd.index("--load-settings") + 1].split(";")
        for path in (machine, process):
            settings.update(json.loads(Path(path).read_text(encoding="utf-8")))
        filament = json.loads(Path(cmd[cmd.index("--load-filaments") + 1]).read_text(encoding="utf-8"))
        settings["filament_settings_id"] = ["different preset" if self.fault == "material" else filament["name"]]
        if self.fault == "settings":
            settings["layer_height"] = "9.99"
        source = Path(cmd[-1])
        mesh = trimesh.load(source, force="mesh")
        center = mesh.bounds.mean(axis=0)
        mesh.apply_translation((130 - center[0], 130 - center[1], -mesh.bounds[0, 2]))
        mesh.scene().export(out)
        gcode = ["; simulated -- not physical evidence", "M83", "; CHANGE_LAYER", "G1 Z0.2", "; TYPE:Outer wall", "G0 X130 Y130"]
        gcode += ["G1 X145 Y130 E1", "G1 X145 Y145 E1", "G1 X130 Y145 E1", "G1 X130 Y130 E1"]
        if settings.get("enable_support") == "0":
            for i in range(2, round(mesh.bounds[1, 2] / .2) + 1):
                gcode += ["; CHANGE_LAYER", f"G1 Z{i * .2:.2f}", "G1 X145 Y130 E1", "G1 X145 Y145 E1",
                          "G1 X130 Y145 E1", "G1 X130 Y130 E1"]
        if settings.get("enable_support") == "1" or self.fault == "support":
            gcode += ["; TYPE:Support", "G1 X140 Y130 E1"]
        if settings.get("ironing_type") in ("top", "topmost") and self.fault != "ironing":
            gcode += ["; TYPE:Ironing", "G1 X132 Y130 E1"]
        if str(settings.get("brim_type", "")) not in {"", "no_brim"}:
            gcode += ["; TYPE:Brim", "G1 X135 Y130 E1"]
        gcode += ["; total filament length [mm] : 1000"]
        with zipfile.ZipFile(out, "a") as archive:
            archive.writestr("Metadata/project_settings.config", json.dumps(settings))
            archive.writestr("Metadata/plate_1.gcode", "\n".join(gcode))
            archive.writestr("Metadata/plate_1.json", '{"bbox_objects":[]}')
            archive.writestr("Metadata/slice_info.config", '<config><plate><metadata key="prediction" value="600"/>'
                             '<metadata key="weight" value="10"/></plate></config>')
        return "", ""


def launch(cmd, **kwargs):
    return SimulatedProcess(cmd, None)


def test_mock_smoke_and_independent_audit(tmp_path, installation):
    path = tmp_path / "smoke.json"
    report = run_harness(path, "smoke", popen=launch)
    assert report["status"] == "MOCK_VERIFIED", [(row["id"], row.get("error"), row.get("observed_evidence", {}).get("inspection", {}).get("errors")) for row in report["runs"]]
    assert len(report["runs"]) == 7
    assert report["session_invocations"] == report["cumulative_invocations"] >= 5
    assert report["mock_executor_used"] and not report["production_qualified"]
    assert not audit_qualification(report)["errors"]
    assert audit_qualification(report, require_real=True)["errors"]
    trusted_jobs = report["jobs"]
    for field, change, diagnostic in (
        ("geometry_sha256", lambda _: "untrusted", "source geometry checksum mismatch"),
        ("profile", lambda _: "Different material", "material variant differs"),
        ("observed_evidence", lambda evidence: {**evidence, "quality_contract": {}}, "quality contract differs"),
        ("configuration_fingerprint", lambda _: "untrusted", "selected configuration differs"),
        ("optimization", lambda optimization: {**optimization, "algorithm": "untrusted"}, "engine or algorithm differs"),
    ):
        altered = json.loads(json.dumps(report))
        row = altered["runs"][0]
        row[field] = change(row[field])
        for job in altered["jobs"]:
            if job["id"] == row["id"] and field in job:
                job[field] = row[field]
        for value, location, key in (
            (row, altered["run_fingerprints"], row["id"]),
            (altered["jobs"], altered["identity"], "job_manifest_sha256"),
        ):
            location[key] = hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        assert any(diagnostic in error for error in audit_qualification(altered)["errors"])
        if field in trusted_jobs[0]:
            assert "Unexpected job manifest" in audit_qualification(altered, expected_jobs=trusted_jobs)["errors"]
    assert any("cannot itself establish production qualification" in error for error in
               audit_qualification({**report, "production_qualified": True}, expected_jobs=trusted_jobs)["errors"])
    report["runs"][0]["prediction_seconds"] += 1
    assert any("altered raw record" in error for error in audit_qualification(report)["errors"])


@pytest.mark.parametrize("fault", ["settings", "missing", "corrupt", "material", "timeout", "failed", "ironing"])
def test_mock_failure_does_not_pass(tmp_path, installation, fault):
    report = run_harness(tmp_path / "failure.json", "smoke",
                         popen=lambda cmd, **kwargs: SimulatedProcess(cmd, fault))
    assert report["status"] == "MOCK_FAILED"
    assert not report["production_qualified"]
    assert report["session_invocations"] > 0


@pytest.mark.parametrize("fault", ["support", "geometry"])
def test_unexpected_support_or_geometry_cannot_pass_smoke(tmp_path, installation, monkeypatch, fault):
    from benchmarks.track7e import harness

    jobs = harness._jobs

    def smoke_strict_positive(mode, paths, release, local, acquisitions):
        population = jobs(mode, paths, release, local, acquisitions)
        row = population[0]
        row["policy"] = "strict_support_free"
        if fault == "geometry":
            from studio.fingerprint import file_sha256

            path = paths["unsupported_island"]
            row.update(source=str(path), geometry_sha256=file_sha256(path))
        return population

    monkeypatch.setattr(harness, "_jobs", smoke_strict_positive)
    report = run_harness(tmp_path / "strict.json", "smoke",
                         popen=lambda cmd, **kw: SimulatedProcess(cmd, "support" if fault == "support" else None))
    row = report["runs"][0]
    assert report["status"] == "MOCK_FAILED"
    assert not row["passed"] and not row.get("rejection")
    classification = "policy violated: support extrusion" if fault == "support" else "geometry review required: floating_region"
    assert classification in row["error"]
    assert row["invocations"] == (1 if fault == "support" else 0)


@pytest.mark.parametrize("missing", ["exe", "machine", "filament"])
def test_preflight_blocks_each_missing_dependency(tmp_path, installation, missing):
    exe, profiles = installation
    if missing == "exe":
        exe.unlink()
    else:
        (profiles / missing / (
            "Bambu Lab H2D 0.4 nozzle.json" if missing == "machine" else MATERIAL_FILAMENT_MAP["generic_petg"]
        )).unlink()
    report = run_harness(tmp_path / "preflight.json")
    assert report["status"] == "BLOCKED_DEPENDENCY"
    assert report["blocked"]


def test_noninjected_windows_branch_calls_production(tmp_path, installation, monkeypatch):
    from studio import manufacturing

    calls = []

    def spy(project, brief, **kwargs):
        calls.append((project, brief, kwargs))
        raise RuntimeError("production entry point spy")

    monkeypatch.setattr(manufacturing, "prepare_project", spy)
    report = run_harness(tmp_path / "real.json", "smoke")
    assert report["status"] == "REAL_SLICER_FAILED"
    assert len(calls) == 7
    assert all(kwargs["allow_correction"] is False and kwargs["manufacturing_engine"] == "track6c"
               for _, _, kwargs in calls)
    assert all("production entry point spy" in row["error"] for row in report["runs"])


@pytest.mark.extended
def test_full_checkpoint_resume(tmp_path, installation, monkeypatch):
    # Content-addressed assessment cache shared across this campaign's sessions:
    # identical geometry+configuration inputs are analyzed once, never per arm.
    monkeypatch.setenv("STUDIO_SHARED_ASSESSMENT_CACHE", str(tmp_path / "shared_assessment_cache"))
    path = tmp_path / "full.json"
    state_path = path.with_suffix(".full.state.json")
    attempts = []
    launches = []

    def popen(cmd, **kwargs):
        launches.append(cmd)
        return launch(cmd, **kwargs)

    def stop_at(count):
        def after_job(row):
            attempts.append(row["id"])
            if len(attempts) == count:
                raise InterruptedError("test interruption")
        return after_job

    with pytest.raises(InterruptedError):
        run_harness(path, "full", popen=popen, after_job=stop_at(4))
    first = json.loads(state_path.read_text())
    assert len(first["jobs"]) >= 30
    assert first["cumulative_invocations"] == len(launches)
    assert len(first["completed"]) == 4
    with pytest.raises(InterruptedError):
        run_harness(path, "full", popen=popen, resume=True, after_job=stop_at(9))
    second = json.loads(state_path.read_text())
    assert second["cumulative_invocations"] == len(launches)
    assert all(second["attempts"][job_id] == 1 for job_id in first["completed"])

    corrupt_id, corrupt = next((job_id, row) for job_id, row in second["completed"].items() if row.get("artifact_sha256"))
    project = Path(corrupt["project"])
    for artifact in project.glob("exports/3mf/*.3mf"):
        artifact.write_bytes(b"damaged")
    before_resume = len(launches)
    report = run_harness(path, "full", popen=popen, resume=True)
    assert len(report["runs"]) == len(first["jobs"])
    assert report["session_invocations"] == len(launches) - before_resume
    assert report["cumulative_invocations"] == len(launches)
    assert report["resumed_jobs"] == len(second["completed"]) - 1
    assert report["attempts"][corrupt_id] == 2
    assert next(r for r in report["runs"] if r["id"] == corrupt_id)["passed"]
    assert not report["production_qualified"]

    exe, _ = installation
    exe.write_bytes(b"different executable")
    stale = run_harness(path, "full", popen=popen, resume=True)
    assert stale["status"] == "STALE_CHECKPOINT"
    assert len(launches) == report["cumulative_invocations"]


@pytest.mark.extended
def test_full_three_interruptions_match_uninterrupted(tmp_path, installation, monkeypatch):
    # Both campaigns analyze identical immutable inputs; the content-addressed
    # cache is shared so the resumed campaign does not recompute pure-function
    # geometry analysis. Cache keys include geometry sha + full configuration,
    # so any divergence recomputes instead of aliasing.
    monkeypatch.setenv("STUDIO_SHARED_ASSESSMENT_CACHE", str(tmp_path / "shared_assessment_cache"))

    def run(path, interruptions=()):
        launches = []
        jobs = []
        sessions = []

        def popen(cmd, **kwargs):
            launches.append(cmd)
            return launch(cmd, **kwargs)

        for point in interruptions:
            def after_job(row):
                jobs.append(row["id"])
                if len(jobs) == point:
                    raise InterruptedError("qualification interrupted")

            before = len(launches)
            with pytest.raises(InterruptedError):
                run_harness(path, "full", popen=popen, resume=bool(sessions), after_job=after_job)
            state = json.loads(path.with_suffix(".full.state.json").read_text())
            sessions.append(len(launches) - before)
            assert state["session_invocations"] == sessions[-1]
            assert state["cumulative_invocations"] == sum(sessions)

        before = len(launches)
        report = run_harness(path, "full", popen=popen, resume=bool(sessions))
        assert report["session_invocations"] == len(launches) - before
        assert report["cumulative_invocations"] == len(launches)
        assert not audit_qualification(report, expected_jobs=report["jobs"])["errors"]
        assert not report["production_qualified"]
        return report

    uninterrupted = run(tmp_path / "base.json")
    resumed = run(tmp_path / "resume.json", (4, 9, 15))
    substantive = ("id", "arm", "profile", "passed", "geometry_sha256", "unavailable", "rejection",
                   "prediction_seconds", "filament_grams", "configuration_fingerprint", "invocations")
    assert [tuple(row.get(field) for field in substantive) for row in resumed["runs"]] == [
        tuple(row.get(field) for field in substantive) for row in uninterrupted["runs"]
    ]
    assert resumed["status"] == uninterrupted["status"]
    assert resumed["cumulative_invocations"] == uninterrupted["cumulative_invocations"]
    assert all(resumed["attempts"][row["id"]] == 1 for row in resumed["runs"] if row["passed"])
    print(resumed["status"], len(resumed["runs"]), resumed["cumulative_invocations"])
def test_smoke_three_interruptions_match_uninterrupted(tmp_path, installation):
    """Fast representative interruption-recovery test (<30s).

    Exercises the same checkpoint/resume machinery as the full 222-job
    campaign using the 7-job smoke population: three interruptions, checkpoint
    state validation after each session, and row-level equivalence with an
    uninterrupted control run.
    """
    def run(path, interruptions=()):
        launches = []
        jobs = []
        sessions = []

        def popen(cmd, **kwargs):
            launches.append(cmd)
            return launch(cmd, **kwargs)

        for point in interruptions:
            def after_job(row):
                jobs.append(row["id"])
                if len(jobs) == point:
                    raise InterruptedError("qualification interrupted")

            before = len(launches)
            with pytest.raises(InterruptedError):
                run_harness(path, "smoke", popen=popen, resume=bool(sessions), after_job=after_job)
            state = json.loads(path.with_suffix(".smoke.state.json").read_text())
            sessions.append(len(launches) - before)
            assert state["session_invocations"] == sessions[-1]
            assert state["cumulative_invocations"] == sum(sessions)

        before = len(launches)
        report = run_harness(path, "smoke", popen=popen, resume=bool(sessions))
        assert report["session_invocations"] == len(launches) - before
        assert report["cumulative_invocations"] == len(launches)
        assert not audit_qualification(report, expected_jobs=report["jobs"])["errors"]
        return report

    uninterrupted = run(tmp_path / "smoke_base.json")
    resumed = run(tmp_path / "smoke_resume.json", (2, 4, 6))
    substantive = ("id", "arm", "profile", "passed", "geometry_sha256", "unavailable", "rejection",
                   "prediction_seconds", "filament_grams", "configuration_fingerprint", "invocations")
    assert [tuple(row.get(field) for field in substantive) for row in resumed["runs"]] == [
        tuple(row.get(field) for field in substantive) for row in uninterrupted["runs"]
    ]
    assert resumed["status"] == uninterrupted["status"]
    assert resumed["cumulative_invocations"] == uninterrupted["cumulative_invocations"]
    assert len(resumed["runs"]) == 7
