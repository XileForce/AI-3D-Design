"""Offline workstation qualification using the production manufacturing entry point."""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import shutil
import sys
import tempfile
import time
from zipfile import BadZipFile
from pathlib import Path

from studio.bambu import discover_studio
from studio.fingerprint import file_sha256, manufacturing_fingerprint
from studio.optimizer import flags

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = Path(__file__).with_name("release_manifest.json")
SCHEMA = 1
MODES = ("preflight", "smoke", "acquire", "full", "audit")
ENGINES = {
    "track6c": ("track6c", "standard"),
    "apms_automatic": ("apms", "automatic"),
    "apms_standard": ("apms", "standard"),
    "hybrid_7d3_reference": None,
    "hybrid_7e1_no_history": ("hybrid", "automatic"),
}
PROFILES = {"pla": "Bambu PLA Basic", "petg": "Generic PETG", "petg_hf": "Bambu PETG HF"}


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(value, out, indent=2)
            out.flush()
            os.fsync(out.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _fixtures(work, mode):
    from benchmarks.track7d3.release_geometries import contoured_handle
    from benchmarks.track7e.release_geometries import FAMILIES, export_release_manifest
    from studio.qualification.fixtures import build_fixtures, optional_local_projects

    if mode in {"full", "preflight"}:
        from benchmarks.track7d2.held_out_geometries import build_hinged_retaining_clip, build_precision_sliding_cover

        declared = _read(MANIFEST)["families"]
        if [{k: row[k] for k in ("id", "extents_mm", "eligible")} for row in FAMILIES] != declared:
            raise ValueError("Frozen release manifest and generators disagree")
        geometries = export_release_manifest(work / "release")["families"]
        if any(not row["watertight"] for row in geometries):
            raise ValueError("Frozen release generator produced non-watertight geometry")
    else:
        geometries = []
    work.mkdir(parents=True, exist_ok=True)
    paths = {}
    if mode != "acquire":
        paths.update({r["name"]: Path(r["path"]) for r in build_fixtures(work / "fixtures")})
    if mode != "smoke":
        handle = work / "rel_contoured_handle.stl"
        contoured_handle().export(handle)
        paths["rel_contoured_handle"] = handle
    local = {}
    if mode in {"full", "preflight"}:
        paths.update({r["id"]: Path(r["path"]) for r in geometries if r["eligible"]})
        for name, builder in (
            ("precision_sliding_cover", build_precision_sliding_cover),
            ("hinged_retaining_clip", build_hinged_retaining_clip),
        ):
            path = work / (name + ".stl")
            builder().export(path)
            paths[name] = path
        from benchmarks.track7d1.held_out_geometries import _relief_panel

        relief = work / "decorative_relief_panel.stl"
        _relief_panel().export(relief)
        paths["decorative_relief_panel"] = relief
        local = {row["name"]: row for row in optional_local_projects() if "support_policy" in row}
        paths.update({name: Path(row["path"]) if row["present"] else None for name, row in local.items()})
    return paths, [r["id"] for r in geometries if r["eligible"]], local


def _jobs(mode, paths, release, local, acquisitions):
    jobs = []

    def add(fixture, material, arm="track6c", *, tag=None, policy="automatic", expect=None, **fields):
        path = paths.get(fixture)
        job_id = ":".join((tag or fixture, material, arm))
        jobs.append({
            "id": job_id, "fixture": fixture, "material": material, "profile": PROFILES[material],
            "arm": arm, "policy": policy, "expected_rejection": expect, "source": str(path) if path else None,
            "geometry_sha256": file_sha256(path) if path else None, "optional": fixture == "dragon",
            **fields,
        })

    if mode in {"smoke", "full"}:
        add("flat_plaque", "pla", tag="smoke_pla")
        add("flat_plaque", "petg", tag="smoke_generic_petg")
        add("unsupported_island", "pla", tag="smoke_strict", policy="strict_support_free",
            expect="strict_support_free geometry review required: floating_region")
        add("support_required", "pla", tag="smoke_support", require_support=True)
        add("flat_plaque", "pla", tag="smoke_ironing", require_ironing=True)
        add("tall_narrow", "pla", tag="smoke_brim", require_brim=True)
        add("flat_plaque", "petg", tag="smoke_variant_mismatch", reject_material_mismatch=True)
    if mode == "full":
        regression = [
            "rel_contoured_handle", "flat_plaque", "dragon", "saturn_v_rocket_body", "original_f1_engine_cluster",
            "corrected_f1_engine_cluster", "decorative_relief_panel", "overhang", "precision_sliding_cover",
            "hinged_retaining_clip", "multi_part_assembly",
        ]
        for fixture in regression + release:
            policy = local.get(fixture, {}).get("support_policy", "automatic")
            materials = ("pla", "petg", "petg_hf") if fixture == "rel_contoured_handle" else ("pla", "petg")
            for material in materials:
                for arm in ENGINES:
                    add(fixture, material, arm, policy=policy, population="release" if fixture in release else "regression",
                        require_ironing=fixture == "decorative_relief_panel")
    if mode == "acquire":
        for row in acquisitions:
            add(row["fixture"], row["material"], row["arm"], tag=row["id"], acquisition=row)
    return jobs


def _preflight(report_path, studio, state_path, *, resume):
    from studio.slicer import NOZZLE_PROCESS_MAP, resolve_h2d_profiles, resolve_preset_chain

    observations = {}

    def observe(name, mandatory, fn):
        try:
            observations[name] = {"mandatory": mandatory, "ok": True, "observed": fn()}
        except Exception as exc:
            observations[name] = {"mandatory": mandatory, "ok": False, "error": str(exc)}

    def require(value, message):
        if not value:
            raise ValueError(message)
        return value

    def writable(path):
        path.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=path) as stream:
            stream.write(b"qualification")
        return str(path)

    def validate_manifest():
        from benchmarks.track7e.release_geometries import FAMILIES

        actual = _read(MANIFEST)
        expected = [{k: row[k] for k in ("id", "extents_mm", "eligible")} for row in FAMILIES]
        require(actual["families"] == expected and len(expected), "Unexpected frozen release population")
        return {"families": len(expected), "sha256": file_sha256(MANIFEST)}

    observe("python", True, lambda: require(sys.version_info >= (3, 11), "Python 3.11+ required") and sys.version)
    for module in ("numpy", "scipy", "trimesh", "rtree", "manifold3d", "build123d", "lxml",
                   "benchmarks.track7e.release_geometries", "benchmarks.track7e.independent_audit",
                   "benchmarks.track7d3.release_geometries", "studio.manufacturing"):
        observe(module, True, lambda module=module: getattr(importlib.import_module(module), "__version__", "imported"))
    observe("bambu_executable", True, lambda: file_sha256(Path(require(studio.get("executable"), "Bambu Studio executable not found"))))
    observe("bambu_version", True, lambda: require(studio.get("version"), "Bambu Studio version unknown"))
    for nozzle in NOZZLE_PROCESS_MAP:
        observe(f"h2d_machine_{nozzle}", nozzle == 0.4,
                lambda nozzle=nozzle: resolve_preset_chain("machine", f"Bambu Lab H2D {nozzle:.1f} nozzle.json")[1])
    for material, variant in PROFILES.items():
        for layer in NOZZLE_PROCESS_MAP[0.4]:
            observe(f"{variant}:{layer}", True, lambda material=material, variant=variant, layer=layer: resolve_h2d_profiles(
                nozzle_mm=0.4, layer_height=layer, material="petg" if material == "petg_hf" else material,
                manufacturing_config={"filament_variant": variant})["settings_fingerprint"])
    observe("release_manifest", True, validate_manifest)
    observe("report_writable", True, lambda: writable(report_path.parent))
    observe("temporary_writable", True, lambda: writable(Path(tempfile.gettempdir())))
    for label, path in (("reports", report_path.parent), ("temporary", Path(tempfile.gettempdir()))):
        observe(f"{label}_disk_bytes_free", True,
                lambda path=path: require(shutil.disk_usage(path).free >= 512 * 1024**2, "Less than 512 MiB free") and shutil.disk_usage(path).free)
    observe("checkpoint_schema", resume, lambda: (
        require(_read(state_path).get("schema") == SCHEMA, "Stale checkpoint schema") and SCHEMA
        if state_path.is_file() else require(not resume, "No checkpoint to resume") and "not present"
    ))
    return observations


def _revalidate(row):
    if not row.get("passed"):
        return False
    if row.get("rejection"):
        return row.get("invocations") == 0 and row["rejection"] == row["expected_rejection"]
    from studio.optimizer.evidence_collector import collect_project_evidence

    try:
        project = Path(row["project"])
        observed = collect_project_evidence(project)
        inspection = observed["inspection"]
        return (
            observed["published"] is True and observed["verification_complete"] is True
            and observed["report_checksum_matches"] is True and observed["geometry_checksum_matches"] is True
            and inspection["contract_compliant"] is True and inspection["checksum_matches"] is True
            and inspection["observed_sha256"] == row["artifact_sha256"]
            and observed["execution_kind"] == row["execution_kind"]
        )
    except (ValueError, OSError, KeyError, BadZipFile):
        return False


def _execute(job, work, kind):
    from studio.intent import DesignBrief
    from studio.manifest import write_manifest
    from studio.manufacturing import prepare_project
    from studio.optimizer.evidence_collector import collect_project_evidence
    from studio.slicer_telemetry import slicer_telemetry_scope
    from studio.workstation import _workstation_printer_config

    row = {**job, "execution_kind": kind, "passed": False, "invocations": 0}
    acquisition = job.get("acquisition") or {}
    if acquisition.get("type") == "REPRODUCE_REFERENCE_SEARCH":
        return {**row, "unavailable": "Original APMS build and exact historical profile payload not isolated"}
    if acquisition.get("type") == "EVALUATE_EXACT_CONFIGURATION" and not acquisition.get("assignment"):
        return {**row, "unavailable": "Historical winner assignment not recorded"}
    if acquisition.get("type") == "REINSPECT_EXISTING_ARTIFACT" and not acquisition.get("artifact"):
        return {**row, "unavailable": "Historical 3MF is not in the committed evidence"}
    if acquisition.get("type") == "VERIFY_PROFILE_COMPATIBILITY":
        from studio.slicer import resolve_h2d_profiles

        material = "petg" if job["material"] == "petg_hf" else job["material"]
        profile = resolve_h2d_profiles(material=material, manufacturing_config={"filament_variant": job["profile"]})
        return {**row, "passed": True, "profile_check": profile["settings_fingerprint"],
                "historical_compatibility": "UNKNOWN_ORIGINAL_PROFILE_PAYLOAD"}
    if not job["source"]:
        return {**row, "unavailable": "Missing original fixture artifact"}
    variant = "Track 7E negative missing PETG variant" if job.get("reject_material_mismatch") else job["profile"]
    source = Path(job["source"])
    if file_sha256(source) != job["geometry_sha256"]:
        raise ValueError("Fixture changed after manifest construction")
    if ENGINES[job["arm"]] is None:
        return {**row, "unavailable": "7D.3 Hybrid not isolated in this execution environment"}
    engine, effort = ENGINES[job["arm"]]
    project = work / _digest(job["id"])[:20]
    target = project / "exports" / "stl" / "fixture.stl"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    validation = project / "reports" / "mesh_validation.json"
    _write(validation, {"readiness": "GEOMETRY_VALIDATED", "revision": "r1"})
    material = "petg" if job["material"] == "petg_hf" else job["material"]
    write_manifest(project, {
        "name": job["fixture"], "project_type": "cad", "published_revision": "r1",
        "published_readiness": "GEOMETRY_VALIDATED", "materials": [material],
        "manufacturing_artifact": target.relative_to(project).as_posix(), "manufacturing_checksum": job["geometry_sha256"],
        "validation": validation.relative_to(project).as_posix(), "validation_checksum": file_sha256(validation),
        "published_manufacturing_fingerprint": manufacturing_fingerprint(),
    })
    description = job["fixture"].replace("_", " ")
    if job.get("require_ironing"):
        description += "; enable ironing"
    if job.get("require_brim"):
        description += "; outer brim required for bed adhesion"
    brief = DesignBrief(description=description, material=material, support_policy=job["policy"],
                        manufacturing_objective="precision" if job["fixture"] == "precision_sliding_cover" else "balanced")
    requested = {}
    if job.get("require_support"):
        requested["supports"] = True
    if job.get("require_brim"):
        requested["brim_type"] = "outer_only"
    started = time.perf_counter()
    with slicer_telemetry_scope(purpose="track7e1_qualification") as telemetry:
        try:
            result = prepare_project(
                project, brief, allow_correction=False, force=True, manufacturing_engine=engine,
                manufacturing_effort=effort, enable_history=False, persist_history=False, fixture_id=job["fixture"],
                printer_config=_workstation_printer_config(material), filament_variant=variant,
                **requested,
            )
            observed = collect_project_evidence(project)
            inspection = observed["inspection"]
            row.update(
                project=str(project), artifact_sha256=inspection["observed_sha256"],
                observed_evidence=observed, prediction_seconds=(result.get("stats") or {}).get("prediction_seconds"),
                filament_grams=(result.get("stats") or {}).get("filament_grams"),
                configuration_fingerprint=(result.get("configuration") or {}).get("configuration_fingerprint"),
                optimization=result.get("optimization"),
            )
            row["passed"] = bool(
                _revalidate({**row, "passed": True})
                and not job["expected_rejection"] and not job.get("reject_material_mismatch")
                and row["prediction_seconds"] is not None and row["filament_grams"] is not None
                and (not job.get("require_support") or (inspection.get("support_extrusion_segments") or 0) > 0)
                and (not job.get("require_ironing") or (inspection.get("ironing_extrusion_segments") or 0) > 0)
                and (not job.get("require_brim") or (inspection.get("brim_extrusion_segments") or 0) > 0)
            )
        except Exception as exc:
            row["error"] = str(exc)
            if job["expected_rejection"] and (
                row["error"] == job["expected_rejection"] or repr(job["expected_rejection"]) in row["error"]
            ):
                row["rejection"] = job["expected_rejection"]
            if job.get("reject_material_mismatch") and "explicit_variant_unavailable" in row["error"]:
                row["expected_rejection"] = row["rejection"] = "explicit_variant_unavailable"
        row["telemetry"] = telemetry.summary()
        row["events"] = telemetry.events()
    row["preparation_s"] = time.perf_counter() - started
    row["invocations"] = row["telemetry"]["mock_evaluations"] + row["telemetry"]["total_real_launches"]
    if row.get("rejection"):
        row["passed"] = row["invocations"] == 0
    elif not row["invocations"]:
        row["passed"] = False
    return row


def run_harness(report_path: Path, mode: str = "preflight", *, resume=False, popen=None, audit_input=None, after_job=None):
    from contextlib import nullcontext

    from studio.slicer import simulated_slicer_process

    mode = mode.lower().replace("acquiremissingevidence", "acquire")
    if mode not in MODES:
        raise ValueError(f"Unknown qualification mode: {mode}")
    report_path = report_path.resolve()
    if mode == "audit":
        from benchmarks.track7e.independent_audit import audit_qualification, audit_track7d3

        source = Path(audit_input) if audit_input else report_path
        if source.is_dir():
            from benchmarks.track7e1.audit import audit_synthetic

            audit = audit_synthetic(source)
        elif not source.is_file():
            audit = {"errors": [f"Audit input does not exist: {source}"]}
        elif "fresh_runs" in (payload := _read(source)):
            audit = audit_track7d3(source)
            audit["errors"] = ["Historical release promotion metrics disagree"] if audit["disagreement_count"] else []
        elif "instances" in payload:
            from benchmarks.track7e1.audit import audit_synthetic

            audit = audit_synthetic(source)
        else:
            audit = audit_qualification(payload)
        result = {**audit, "status": "INDEPENDENT_AUDIT_PASSED" if not audit["errors"] else "INDEPENDENT_AUDIT_FAILED",
                  "exit_code": int(bool(audit["errors"])), "production_qualified": False}
        _write(report_path.with_suffix(".audit.json"), result)
        return result
    state_path = report_path.with_suffix(f".{mode}.state.json")
    studio = discover_studio()
    kind = "mock" if popen is not None else "real_bambu_studio"
    observations = _preflight(report_path, studio, state_path, resume=resume)
    blocked = [name for name, observation in observations.items() if observation["mandatory"] and not observation["ok"]]
    report = {
        "track": "7E.1", "mode": mode, "execution_kind": kind, "mock_executor_used": popen is not None,
        "production_qualified": False, "print_job_started": False, **flags.engine_capabilities(),
        "observations": observations, "bambu_studio": {"installed": bool(studio.get("executable")), "version": studio.get("version")},
        "runs": [], "blocked": blocked,
    }
    if blocked or mode == "preflight":
        report.update(status="BLOCKED_DEPENDENCY" if blocked else "WINDOWS_PREFLIGHT_PASSED", exit_code=2 if blocked else 0)
        _write(report_path, report)
        return report
    work = report_path.with_suffix(f".{mode}.work")
    if os.name == "nt":
        native = str(work)
        if native.startswith("\\\\"):
            work = Path("\\\\?\\UNC\\" + native[2:])
        else:
            work = Path("\\\\?\\" + native)
    paths, release, local = _fixtures(work / "geometry", mode)
    acquisitions = _read(ROOT / "reports" / "track7e1_missing_evaluations.json")["jobs"] if mode == "acquire" else []
    jobs = _jobs(mode, paths, release, local, acquisitions)
    identity = {
        "schema": SCHEMA, "mode": mode, "execution_kind": kind, "version": studio["version"],
        "manifest_sha256": file_sha256(MANIFEST), "job_manifest_sha256": _digest(jobs),
        "implementation": {str(path.relative_to(ROOT)): file_sha256(path) for path in sorted(
            [Path(__file__), ROOT / "studio" / "manufacturing.py", ROOT / "studio" / "slicer.py",
             *(ROOT / "studio" / "optimizer").glob("*.py")])},
        "profile_fingerprints": {name: row["observed"] for name, row in observations.items() if ":" in name and row["ok"]},
        "executable_sha256": observations["bambu_executable"]["observed"],
    }
    state = {"schema": SCHEMA, "identity": identity, "jobs": jobs, "pending": [j["id"] for j in jobs],
             "completed": {}, "failed": {}, "attempts": {}, "cumulative_invocations": 0}
    if resume:
        previous = _read(state_path)
        if previous.get("identity") != identity:
            report.update(status="STALE_CHECKPOINT", exit_code=2)
            _write(report_path, report)
            return report
        state = previous
    state["session_invocations"] = 0
    state["pending"] = [j["id"] for j in jobs if not _revalidate(state["completed"].get(j["id"], {}))]
    _write(state_path, state)
    resumed = len(jobs) - len(state["pending"])
    # Share the deterministic content-addressed assessment cache across jobs in
    # this campaign: identical geometry+configuration inputs are analyzed once
    # instead of once per engine arm, without changing any job's inputs.
    previous_cache_env = os.environ.get("STUDIO_SHARED_ASSESSMENT_CACHE")
    # An externally provided cache root is honored so separate campaigns over
    # identical immutable inputs reuse the same content-addressed results.
    shared_cache = Path(previous_cache_env) if previous_cache_env else work / "shared_assessment_cache"
    os.environ["STUDIO_SHARED_ASSESSMENT_CACHE"] = str(shared_cache)
    try:
        with simulated_slicer_process(popen) if popen is not None else nullcontext():
            for job in jobs:
                job_id = job["id"]
                if job_id not in state["pending"]:
                    continue
                try:
                    row = _execute(job, work / "projects", kind)
                except Exception as exc:
                    row = {**job, "passed": False, "error": str(exc), "invocations": 0, "execution_kind": kind}
                state["completed"].pop(job_id, None)
                state["failed"].pop(job_id, None)
                state["completed" if row["passed"] else "failed"][job_id] = row
                state["pending"].remove(job_id)
                state["attempts"][job_id] = 1 + state["attempts"].get(job_id, 0)
                state["session_invocations"] += row["invocations"]
                state["cumulative_invocations"] += row["invocations"]
                _write(state_path, state)
                if after_job:
                    after_job(row)
    finally:
        if previous_cache_env is None:
            os.environ.pop("STUDIO_SHARED_ASSESSMENT_CACHE", None)
        else:
            os.environ["STUDIO_SHARED_ASSESSMENT_CACHE"] = previous_cache_env
    runs = [{**state["completed"].get(j["id"], state["failed"].get(j["id"]))} for j in jobs]
    failed = any(not row["passed"] and not row.get("unavailable") for row in runs)
    incomplete = not runs or any(row.get("unavailable") and not row["optional"] for row in runs)
    status = ("MOCK_FAILED" if failed else "MOCK_INCOMPLETE" if incomplete else "MOCK_VERIFIED") if popen is not None else (
        "REAL_SLICER_FAILED" if failed or incomplete else "REAL_SLICER_VERIFIED")
    report.update(
        status=status, exit_code=int(failed or incomplete), runs=runs, jobs=jobs, identity=identity,
        resumed_from_compatible_checkpoint=resume, resumed_jobs=resumed, attempts=state["attempts"],
        session_invocations=state["session_invocations"], cumulative_invocations=state["cumulative_invocations"],
        slicing_performed=state["cumulative_invocations"] > 0,
        missing_evaluation_requests=len(acquisitions), run_fingerprints={row["id"]: _digest(row) for row in runs},
    )
    _write(report_path, report)
    return report


def main():
    parser = argparse.ArgumentParser(description="Track 7E.1 qualification. Does not print.")
    parser.add_argument("--mode", default="preflight")
    parser.add_argument("--report", default="reports/track7e_workstation.json")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--audit-input", type=Path)
    args = parser.parse_args()
    report = run_harness(Path(args.report), args.mode, resume=args.resume, audit_input=args.audit_input)
    print(json.dumps({k: report.get(k) for k in ("status", "blocked", "errors", "production_qualified")}, indent=2))
    return report["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
