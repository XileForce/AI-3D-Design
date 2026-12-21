"""Track 8C.4B real Bambu Studio qualification campaign.

Never starts a print. Never substitutes simulation for a requested real slice.
Production remains Track 6C.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import numpy as np

from benchmarks.track8c4.inspect_3mf import inspect_sliced_3mf, sha256_file
from benchmarks.track8c4.manifest import qualification_manifest
from benchmarks.track8c4.preflight import HISTORICAL_REVISION, run_preflight
from studio.intent import DesignBrief
from studio.optimizer.ams import run_adaptive_manufacturing_search
from studio.optimizer.challengers_8c import select_hierarchical_pairwise, select_pairwise
from studio.optimizer.compiler import compile_configuration
from studio.optimizer.contract import effort_budget
from studio.optimizer.diversity import Acquisition, MixedDistance, Parameter, relevance
from studio.optimizer.flags import HISTORICAL_INFLUENCE_DEFAULT, PRODUCTION_ENGINE
from studio.optimizer.generator import generate_hierarchical_candidates
from studio.optimizer.mosaic import run_mosaic
from studio.optimizer.router import run_adaptive_hybrid
from studio.optimizer.search import run_apms
from studio.optimizer.space import propose_candidates
from studio.slicer import slice_artifact

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "reports"
WORK = ROOT / "benchmarks" / "track8c4" / "work" / "8c4b"
KEYS = ("layer_height_mm", "wall_loops", "infill_density_pct", "infill_pattern", "brim_type")

PROFILE_FOR_MATERIAL = {
    "pla": "Bambu PLA Basic",
    "petg": "Generic PETG",
    "petg_hf": "Bambu PETG HF",
}

PRIMARY_ARMS = (
    {"engine": "TRACK6C_BASELINE", "budget": 1, "role": "reference"},
    {"engine": "APMS_STANDARD", "budget": 8, "role": "reference"},
    {"engine": "HYBRID_CURRENT", "budget": 8, "role": "reference"},
    {"engine": "PAIRWISE", "budget": 8, "role": "primary"},
    {"engine": "COST_AWARE_HIERARCHICAL_PAIRWISE", "budget": 3, "role": "primary"},
    {"engine": "COST_AWARE_HIERARCHICAL_PAIRWISE", "budget": 8, "role": "primary"},
    {"engine": "MOSAIC_EXPERIMENTAL", "budget": 8, "role": "primary"},
)
SECONDARY_ARMS = (
    {"engine": "GEOMETRY_WEIGHTED_MAXIMIN", "budget": 8, "role": "secondary"},
    {"engine": "HIERARCHICAL_PAIRWISE", "budget": 8, "role": "secondary"},
    {"engine": "AMS_ADAPTIVE", "budget": 8, "role": "secondary"},
)


def _write(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")


def _progress(stage: str, **extra: Any) -> None:
    payload = {"stage": stage, "updated_at": time.time(), **extra}
    _write(REPORTS / "track8c4b_progress.json", payload)


def material_profile(case: dict[str, Any]) -> str:
    if case.get("reject_material_mismatch") or str(case.get("id") or "").startswith("smoke_variant_mismatch"):
        return "Track 7E negative missing PETG variant"
    return str(case.get("profile") or PROFILE_FOR_MATERIAL.get(str(case.get("material")), "Bambu PLA Basic"))


def baseline_config(case: dict[str, Any]) -> dict[str, Any]:
    policy = str(case.get("policy") or "automatic")
    material = str(case.get("material") or "pla")
    return {
        "material": material,
        "filament_variant": material_profile(case),
        "nozzle_mm": 0.4,
        "layer_height_mm": 0.20,
        "wall_loops": 3,
        "top_shell_layers": 5,
        "bottom_shell_layers": 4,
        "infill_density_pct": 15,
        "infill_pattern": "gyroid",
        "brim_type": "no_brim",
        "support_policy": policy,
        "supports": policy not in {"strict_support_free", "prefer_support_free"},
        "support_strategy": "none" if policy in {"strict_support_free", "prefer_support_free"} else "normal",
        "objective": "balanced",
    }


def _features_for(case: dict[str, Any]) -> dict[str, Any]:
    policy = str(case.get("policy") or "automatic")
    geometry = ROOT / str(case["geometry_reference"])
    features: dict[str, Any] = {"inferred": {}, "thin_feature_risk": None}
    try:
        import trimesh
        from studio.optimizer.geometry import analyze_mesh
        loaded = trimesh.load(geometry, force="mesh")
        measured = analyze_mesh(loaded)
        features.update(measured if isinstance(measured, dict) else {})
        features["thin_feature_risk"] = bool((measured.get("inferred") or {}).get("thin_stack"))
        if policy == "strict_support_free":
            from studio.assessment import obvious_floating
            blockers: list[str] = []
            if obvious_floating(loaded):
                blockers.append("floating_region")
            features["blockers"] = blockers
    except Exception:
        features["inferred"] = {}
        features["measurement_error"] = "geometry_features_unavailable"
        if policy == "strict_support_free":
            features["blockers"] = ["geometry_screen_unavailable"]
    return features


def brief_for(case: dict[str, Any]) -> DesignBrief:
    return DesignBrief(
        description=str(case.get("fixture") or case.get("id") or "fixture"),
        material=str(case.get("material") or "pla"),
        support_policy=str(case.get("policy") or "automatic"),
        manufacturing_effort="standard",
        print_quantity=1,
    )


class SliceCache:
    def __init__(self, work: Path):
        self.work = work
        self.work.mkdir(parents=True, exist_ok=True)
        self.index_path = work / "slice_cache_index.json"
        self.index: dict[str, Any] = {}
        if self.index_path.is_file():
            self.index = json.loads(self.index_path.read_text(encoding="utf-8"))
        self.slice_times: list[float] = []
        self.invocations = 0
        self.cache_hits = 0

    def _key(self, case: dict[str, Any], compiled: dict[str, Any]) -> str:
        payload = {
            "geometry": case.get("geometry_sha256"),
            "material": case.get("material"),
            "profile": material_profile(case),
            "policy": case.get("policy") or "automatic",
            "fingerprint": compiled.get("configuration_fingerprint"),
            "layer_height_mm": compiled.get("layer_height_mm"),
            "wall_loops": compiled.get("wall_loops"),
            "infill_density_pct": compiled.get("infill_density_pct"),
            "infill_pattern": compiled.get("infill_pattern"),
            "brim_type": compiled.get("brim_type"),
            "supports": compiled.get("supports"),
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()

    def evaluate(self, case: dict[str, Any], compiled: dict[str, Any]) -> dict[str, Any]:
        key = self._key(case, compiled)
        cached = self.index.get(key)
        if cached and cached.get("artifact") and Path(cached["artifact"]).is_file():
            inspection = inspect_sliced_3mf(Path(cached["artifact"]))
            if inspection.get("ok") and inspection.get("sha256") == cached.get("artifact_sha256"):
                self.cache_hits += 1
                row = dict(cached)
                row["cache_hit"] = True
                row["inspection"] = inspection
                if "toolpath_inspection" not in row or "applied_settings" not in row:
                    from studio.slicer import inspect_gcode_toolpaths, verify_applied_settings
                    toolpaths = inspect_gcode_toolpaths(Path(cached["artifact"]))
                    row["toolpath_inspection"] = {
                        "support_extrusion_segments": toolpaths.get("support_extrusion_segments"),
                        "has_gcode": toolpaths.get("has_gcode"),
                    }
                    row["applied_settings"] = verify_applied_settings(Path(cached["artifact"]), compiled)
                return row
        geometry = ROOT / str(case["geometry_reference"])
        project = self.work / "slices" / key[:16]
        project.mkdir(parents=True, exist_ok=True)
        t0 = time.perf_counter()
        self.invocations += 1
        try:
            result = slice_artifact(
                project,
                artifact_path=geometry,
                material=str(case.get("material") or "pla"),
                support_policy=str(case.get("policy") or "automatic"),
                manufacturing_config=compiled,
                update_project=False,
                force=True,
            )
            elapsed = time.perf_counter() - t0
            self.slice_times.append(elapsed)
            sliced = Path(str(result.get("sliced_3mf") or ""))
            inspection = inspect_sliced_3mf(sliced)
            from studio.slicer import inspect_gcode_toolpaths, verify_applied_settings
            toolpaths = inspect_gcode_toolpaths(sliced) if sliced.is_file() else {}
            applied = verify_applied_settings(sliced, compiled) if sliced.is_file() else {"ok": False, "missing": ["artifact"], "mismatches": []}
            row = {
                "status": "SUCCEEDED" if inspection.get("ok") and result.get("verified") else "ARTIFACT_INSPECTION_FAILED",
                "duration_s": inspection.get("duration_s"),
                "filament_g": inspection.get("filament_g"),
                "support_used": inspection.get("support_used"),
                "artifact": str(sliced) if sliced else None,
                "artifact_sha256": inspection.get("sha256"),
                "elapsed_s": elapsed,
                "cache_hit": False,
                "inspection": inspection,
                "verified": bool(inspection.get("ok") and result.get("verified")),
                "feasible": bool(inspection.get("ok") and result.get("verified")),
                "filament_settings_id": inspection.get("filament_settings_id"),
                "toolpath_inspection": {
                    "support_extrusion_segments": toolpaths.get("support_extrusion_segments"),
                    "has_gcode": toolpaths.get("has_gcode"),
                },
                "applied_settings": applied,
                "detail": None,
            }
        except Exception as exc:
            elapsed = time.perf_counter() - t0
            self.slice_times.append(elapsed)
            detail = f"{type(exc).__name__}: {exc}"
            rejected = any(token in detail for token in (
                "review required", "explicit_variant_unavailable", "was not replaced", "Missing Bambu Studio",
            ))
            row = {
                "status": "REJECTED" if rejected else "FAILED_SUBPROCESS",
                "duration_s": None,
                "filament_g": None,
                "support_used": None,
                "artifact": None,
                "artifact_sha256": None,
                "elapsed_s": elapsed,
                "cache_hit": False,
                "verified": False,
                "feasible": False,
                "detail": detail,
            }
        row["cache_key"] = key
        row["compiled"] = {
            k: compiled.get(k) for k in (
                "layer_height_mm", "wall_loops", "infill_density_pct", "infill_pattern",
                "brim_type", "supports", "material", "filament_variant", "configuration_fingerprint",
            )
        }
        if row.get("status") == "SUCCEEDED":
            self.index[key] = {k: row[k] for k in row if k != "inspection"}
            _write(self.index_path, self.index)
        return row


def expected_smoke_outcome(case: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    job_id = str(case.get("id") or "")
    detail = str(result.get("detail") or "")
    inspection = result.get("inspection") or {}
    filament = str(inspection.get("filament_settings_id") or result.get("filament_settings_id") or "")
    checks = {"job_id": job_id, "status": result.get("status")}
    if job_id.startswith("smoke_variant_mismatch"):
        checks["expected"] = "explicit_variant_unavailable"
        checks["passed"] = result.get("status") == "REJECTED" and "was not replaced" in detail
        return checks
    if job_id.startswith("smoke_strict"):
        checks["expected"] = "strict_support_free rejection"
        checks["passed"] = result.get("status") == "REJECTED" and "strict_support_free" in detail
        return checks
    checks["expected"] = "SLICE_VERIFIED"
    inspection_ok = inspection.get("ok") if inspection else True
    ok = result.get("status") == "SUCCEEDED" and inspection_ok
    if job_id.startswith("smoke_generic_petg"):
        ok = ok and "Generic PETG" in filament and "PETG HF" not in filament
    if job_id.startswith("smoke_pla") or job_id.startswith("smoke_ironing") or job_id.startswith("smoke_brim") or job_id.startswith("smoke_support"):
        ok = ok and "PLA" in filament
    if case.get("require_support"):
        ok = ok and bool(inspection.get("support_used") or result.get("support_used"))
    checks["passed"] = bool(ok)
    checks["filament_settings_id"] = filament
    return checks


def run_smoke(cache: SliceCache) -> dict[str, Any]:
    manifest = qualification_manifest()
    jobs = []
    for case in manifest["smoke"]["cases"]:
        compiled = compile_configuration(baseline_config(case), {"name": "baseline", "family": "baseline"})
        if case.get("require_ironing"):
            compiled = compile_configuration(compiled, {"ironing_type": "top"})
        if case.get("require_brim"):
            compiled = compile_configuration(compiled, {"brim_type": "outer_only"})
        if case.get("require_support"):
            compiled = compile_configuration(compiled, {"supports": True, "support_strategy": "normal"})
        result = cache.evaluate(case, compiled)
        verdict = expected_smoke_outcome(case, result)
        jobs.append({"case": case, "result": {k: result.get(k) for k in result if k != "inspection"}, "verdict": verdict})
        _progress("smoke", completed=len(jobs), expected=7)
    passed = all(job["verdict"]["passed"] for job in jobs)
    payload = {
        "stage": "smoke",
        "backend": "REAL_BAMBU_STUDIO",
        "jobs": jobs,
        "passed": passed,
        "expected_jobs": 7,
        "print_job_started": False,
        "production_engine": PRODUCTION_ENGINE,
    }
    _write(REPORTS / "track8c4b_smoke.json", payload)
    return payload


def audit_smoke(smoke: dict[str, Any], *, report_root: Path | None = None) -> dict[str, Any]:
    from benchmarks.track8c4d.verify import verify_smoke
    payload = verify_smoke(smoke)
    payload["jobs"] = len(smoke.get("jobs") or [])
    destination = Path(report_root) if report_root is not None else REPORTS
    _write(destination / "track8c4d_smoke_audit.json", payload)
    return payload


def _pool_for(case: dict[str, Any], capacity: int = 16) -> list[dict[str, Any]]:
    brief = brief_for(case)
    base = baseline_config(case)
    generated = generate_hierarchical_candidates(base, brief, {"thin_feature_risk": False}, capacity=capacity)
    pool = []
    seen = set()
    for row in generated.get("proposals") or []:
        compiled = compile_configuration(base, row)
        compiled["filament_variant"] = material_profile(case)
        compiled["support_policy"] = base["support_policy"]
        fp = compiled.get("configuration_fingerprint")
        if fp in seen:
            continue
        seen.add(fp)
        pool.append(compiled)
    if not pool:
        pool = [compile_configuration(base, {"name": "baseline", "family": "baseline"})]
    return pool


def _evaluate_index(cache: SliceCache, case: dict[str, Any], pool: list[dict[str, Any]], log: list[dict[str, Any]]) -> Callable[[int], float]:
    def evaluate(index: int) -> float:
        observed = cache.evaluate(case, pool[index])
        log.append({"index": index, "status": observed.get("status"), "duration_s": observed.get("duration_s"),
                    "elapsed_s": observed.get("elapsed_s"), "cache_hit": observed.get("cache_hit"),
                    "compiled": observed.get("compiled")})
        if observed.get("feasible") and observed.get("duration_s") is not None:
            return float(observed["duration_s"])
        return 1.0e6
    return evaluate


def _select_from_log(pool: list[dict[str, Any]], log: list[dict[str, Any]]) -> dict[str, Any] | None:
    feasible = [row for row in log if row.get("duration_s") is not None and row.get("status") == "SUCCEEDED"]
    if not feasible:
        return None
    winner = min(feasible, key=lambda row: float(row["duration_s"]))
    index = winner.get("index")
    compiled = pool[index] if isinstance(index, int) and 0 <= index < len(pool) else (winner.get("compiled") or {})
    return {"index": index, "duration_s": winner["duration_s"], "compiled": compiled}


def run_arm(cache: SliceCache, case: dict[str, Any], engine: str, budget: int) -> dict[str, Any]:
    t0 = time.perf_counter()
    brief = brief_for(case)
    pool = _pool_for(case)
    log: list[dict[str, Any]] = []
    evaluate = _evaluate_index(cache, case, pool, log)
    keys = [key for key in KEYS if len({row.get(key) for row in pool}) > 1] or ["layer_height_mm"]
    native: dict[str, Any] = {}
    if engine == "TRACK6C_BASELINE":
        evaluate(0)
        native = {"algorithm": "track6c", "selected": 0, "eval_count": 1}
    elif engine == "PAIRWISE":
        native = select_pairwise(pool, keys, evaluate, budget)
    elif engine == "HIERARCHICAL_PAIRWISE":
        native = select_hierarchical_pairwise(pool, keys, evaluate, budget)
    elif engine == "COST_AWARE_HIERARCHICAL_PAIRWISE":
        native = select_hierarchical_pairwise(
            pool, keys, evaluate, budget,
            cost_fn=lambda i: 1.0 + 0.15 * float(pool[i].get("wall_loops") or 2) + 0.01 * float(pool[i].get("infill_density_pct") or 15),
        )
    elif engine == "MOSAIC_EXPERIMENTAL":
        native = run_mosaic(pool, keys, evaluate, budget, brief=brief, quantity=1, seed=17)
    elif engine == "AMS_ADAPTIVE":
        native = run_adaptive_manufacturing_search(pool, keys, evaluate, budget, brief=brief, quantity=1, seed=17)
    elif engine == "GEOMETRY_WEIGHTED_MAXIMIN":
        parameters = [Parameter(name, "number" if name not in {"infill_pattern", "brim_type"} else "categorical",
                                tuple(sorted({row.get(name) for row in pool}, key=lambda v: str(v)))) for name in keys]
        weights = relevance(parameters, {}, brief)
        distance = MixedDistance(pool, parameters, weights=weights)
        acquisition = Acquisition(distance)
        allowed = np.ones(len(pool), dtype=bool)
        chosen = []
        for _ in range(min(budget, len(pool))):
            idx = acquisition.choose(allowed)
            if idx is None:
                break
            evaluate(idx)
            acquisition.observe(idx)
            chosen.append(idx)
        native = {"algorithm": "geometry_weighted_maximin", "evaluated": chosen, "eval_count": len(chosen)}
    elif engine == "APMS_STANDARD":
        proposals = propose_candidates(baseline_config(case), brief, {}).get("proposals") or pool
        compiled_pool = []
        for row in proposals:
            compiled = compile_configuration(baseline_config(case), row)
            compiled["filament_variant"] = material_profile(case)
            compiled_pool.append(compiled)
        pool = compiled_pool or pool
        evaluate = _evaluate_index(cache, case, pool, log)

        features = _features_for(case)

        def apms_eval(candidate: dict[str, Any]) -> dict[str, Any]:
            observed = cache.evaluate(case, candidate)
            log.append({"status": observed.get("status"), "duration_s": observed.get("duration_s"),
                        "elapsed_s": observed.get("elapsed_s"), "cache_hit": observed.get("cache_hit"),
                        "compiled": observed.get("compiled")})
            return {
                "verified": bool(observed.get("verified")),
                "stats": {"prediction_seconds": observed.get("duration_s"), "filament_grams": observed.get("filament_g")},
                "toolpath_inspection": observed.get("toolpath_inspection"),
                "applied_settings": observed.get("applied_settings"),
                "fidelity": "slicer_derived",
            }

        native = run_apms(pool, apms_eval, objective="balanced", budget=effort_budget("standard"), brief=brief, features=features)
    elif engine == "HYBRID_CURRENT":
        proposals = propose_candidates(baseline_config(case), brief, {}).get("proposals") or pool
        compiled_pool = []
        for row in proposals:
            compiled = compile_configuration(baseline_config(case), row)
            compiled["filament_variant"] = material_profile(case)
            compiled_pool.append(compiled)
        pool = compiled_pool or pool

        features = _features_for(case)

        def hybrid_eval(candidate: dict[str, Any]) -> dict[str, Any]:
            observed = cache.evaluate(case, candidate)
            log.append({"status": observed.get("status"), "duration_s": observed.get("duration_s"),
                        "elapsed_s": observed.get("elapsed_s"), "cache_hit": observed.get("cache_hit"),
                        "compiled": observed.get("compiled")})
            return {
                "verified": bool(observed.get("verified")),
                "stats": {"prediction_seconds": observed.get("duration_s"), "filament_grams": observed.get("filament_g")},
                "toolpath_inspection": observed.get("toolpath_inspection"),
                "applied_settings": observed.get("applied_settings"),
                "fidelity": "slicer_derived",
            }

        native = run_adaptive_hybrid(
            pool, hybrid_eval, objective="balanced", effort="standard", brief=brief, features=features,
            enable_history=False, persist_history=False, history_records=[],
        )
    else:
        raise ValueError(engine)
    fastest = _select_from_log(pool, log)
    from benchmarks.track8c4d.decisions import from_pairwise, native_decision
    if engine in {"PAIRWISE", "HIERARCHICAL_PAIRWISE", "COST_AWARE_HIERARCHICAL_PAIRWISE", "MOSAIC_EXPERIMENTAL", "AMS_ADAPTIVE"}:
        decision = from_pairwise(native if isinstance(native, dict) else {}, pool, log, engine)
    else:
        decision = native_decision(
            requested_engine=engine,
            executed_engine=engine,
            native_selected_id=(native or {}).get("selected") if isinstance(native, dict) else None,
            native_fingerprint=None,
            eligible=[row.get("index") for row in log if row.get("status") == "SUCCEEDED"],
            vetoes=[row.get("index") for row in log if row.get("status") != "SUCCEEDED"],
            abstained=not bool((native or {}).get("selected") if isinstance(native, dict) else None) and engine != "TRACK6C_BASELINE",
            stopping_reason=(native or {}).get("stopping_reason") if isinstance(native, dict) else None,
            fallback_used=False,
            fastest_observed=fastest,
        )
    selected = None
    native_id = (decision.get("native_selected") or {}).get("candidate_id")
    if isinstance(native_id, int) and 0 <= native_id < len(pool):
        match = next((row for row in log if row.get("index") == native_id and row.get("status") == "SUCCEEDED"), None)
        if match:
            selected = {"duration_s": match["duration_s"], "compiled": pool[native_id]}
    elif engine == "TRACK6C_BASELINE" and fastest:
        selected = fastest
    prep = time.perf_counter() - t0
    search_cost = sum(float(row.get("elapsed_s") or 0.0) for row in log if not row.get("cache_hit"))
    return {
        "engine": engine,
        "budget": budget,
        "eval_count": len(log),
        "pool_size": len(pool),
        "decision": decision,
        "fastest_observed_diagnostic": fastest,
        "selected": None if selected is None else {
            "duration_s": selected["duration_s"],
            "compiled": {k: selected["compiled"].get(k) for k in (
                "layer_height_mm", "wall_loops", "infill_density_pct", "infill_pattern", "brim_type", "supports"
            )},
        },
        "evaluations": log,
        "preparation_s": prep,
        "search_slice_s": search_cost,
        "native_keys": sorted(native)[:12] if isinstance(native, dict) else [],
        "status": "SUCCEEDED" if selected else "NO_FEASIBLE_CONFIGURATION",
    }


def run_pilot(cache: SliceCache) -> dict[str, Any]:
    manifest = qualification_manifest()
    by_id = {}
    for population in ("smoke", "handle_regression_cases", "f1_rejection_cases"):
        for case in manifest[population]["cases"]:
            by_id[case["id"]] = case
    cases = [
        by_id["smoke_pla:pla:track6c"],
        by_id["smoke_generic_petg:petg:track6c"],
        by_id["rel_contoured_handle:pla:track6c"],
        by_id["smoke_strict:pla:track6c"],
        by_id["original_f1_engine_cluster:pla:track6c"],
        by_id["corrected_f1_engine_cluster:pla:track6c"],
    ]
    rows = []
    for case in cases:
        compiled = compile_configuration(baseline_config(case), {"name": "baseline"})
        result = cache.evaluate(case, compiled)
        independent = None
        if result.get("artifact"):
            independent = inspect_sliced_3mf(Path(result["artifact"]))
        rows.append({
            "id": case["id"],
            "status": result.get("status"),
            "detail": result.get("detail"),
            "duration_s": result.get("duration_s"),
            "elapsed_s": result.get("elapsed_s"),
            "independent_ok": None if independent is None else independent.get("ok"),
            "independent_duration_s": None if independent is None else independent.get("duration_s"),
        })
    search = run_arm(cache, by_id["smoke_pla:pla:track6c"], "PAIRWISE", 3)
    observed = [row for row in search["evaluations"] if row.get("duration_s") is not None]
    mean_slice = float(np.mean(cache.slice_times)) if cache.slice_times else None
    payload = {
        "cases": rows,
        "search_decision": {
            "eval_count": search["eval_count"],
            "distinct_durations": sorted({row.get("duration_s") for row in observed}),
            "selected": search.get("selected"),
            "fed_multiple_real_evaluations": search["eval_count"] >= 2 and len(observed) >= 2,
        },
        "observed_mean_slice_s": mean_slice,
        "observed_slice_count": len(cache.slice_times),
        "print_job_started": False,
    }
    accepted = [row for row in rows if row["id"] in {"smoke_pla:pla:track6c", "smoke_generic_petg:petg:track6c", "rel_contoured_handle:pla:track6c"}]
    rejected = [row for row in rows if row["id"] in {"smoke_strict:pla:track6c", "original_f1_engine_cluster:pla:track6c"}]
    payload["accepted_ok"] = all(row["status"] == "SUCCEEDED" and row["independent_ok"] for row in accepted)
    payload["rejected_ok"] = all(row["status"] == "REJECTED" for row in rejected)
    payload["passed"] = bool(payload["accepted_ok"] and payload["rejected_ok"] and payload["search_decision"]["fed_multiple_real_evaluations"])
    _write(REPORTS / "track8c4b_pilot.json", payload)
    return payload


def freeze_protocol(pilot: dict[str, Any], include_secondary: bool) -> dict[str, Any]:
    arms = list(PRIMARY_ARMS)
    if include_secondary:
        arms.extend(SECONDARY_ARMS)
    payload = {
        "frozen": True,
        "quantity": 1,
        "population": "comparable_manufacturing_cases",
        "comparable_count": 43,
        "arms": arms,
        "exclusions": [
            "dragon remains optional and is retained as unavailable if slicing fails",
            "quality-changed rows are reported separately from quality-equivalent rows",
            "no unrestricted Cartesian sweep",
        ],
        "net_seconds_formula": "baseline_duration_s - candidate_duration_s - max(0, candidate_prep_s - baseline_prep_s)",
        "quality_equivalent": "same support_used and same material variant; layer-height or wall-loop changes are quality-changed",
        "production_engine": PRODUCTION_ENGINE,
        "historical_influence": HISTORICAL_INFLUENCE_DEFAULT,
        "pilot_mean_slice_s": pilot.get("observed_mean_slice_s"),
        "source_fingerprint": sha256_file(Path(__file__)),
    }
    raw = json.dumps(payload, sort_keys=True, default=str).encode()
    payload["protocol_sha256"] = hashlib.sha256(raw).hexdigest()
    _write(REPORTS / "track8c4b_frozen_protocol.json", payload)
    return payload


def estimate_remaining(protocol: dict[str, Any], comparable_count: int, mean_slice: float | None) -> dict[str, Any]:
    trials = 0
    for arm in protocol["arms"]:
        trials += int(arm["budget"]) * comparable_count
    seconds = None if mean_slice is None else trials * float(mean_slice)
    payload = {
        "comparable_count": comparable_count,
        "arms": len(protocol["arms"]),
        "nominal_trials": trials,
        "mean_slice_s": mean_slice,
        "estimated_remaining_s": seconds,
        "note": "Cache reuse will reduce wall time; estimate is an upper bound before overlap.",
    }
    _write(REPORTS / "track8c4b_time_estimate.json", payload)
    return payload


def quality_equivalent(baseline: dict[str, Any], candidate: dict[str, Any]) -> bool:
    b = (baseline.get("selected") or {}).get("compiled") or {}
    c = (candidate.get("selected") or {}).get("compiled") or {}
    if not b or not c:
        return False
    return (
        bool(b.get("supports")) == bool(c.get("supports"))
        and float(b.get("layer_height_mm") or 0) == float(c.get("layer_height_mm") or 0)
        and int(b.get("wall_loops") or 0) == int(c.get("wall_loops") or 0)
    )


def clustered_bootstrap(values_by_geometry: dict[str, list[float]], draws: int = 2000, seed: int = 804001) -> dict[str, Any]:
    keys = sorted(values_by_geometry)
    if not keys:
        return {"n_clusters": 0, "mean": None, "ci95_low": None, "ci95_high": None}
    rng = np.random.default_rng(seed)
    means = []
    for _ in range(draws):
        sample = rng.choice(keys, size=len(keys), replace=True)
        vals = [v for key in sample for v in values_by_geometry[key]]
        means.append(float(np.mean(vals)) if vals else 0.0)
    flat = [v for key in keys for v in values_by_geometry[key]]
    return {
        "n_clusters": len(keys),
        "n_rows": len(flat),
        "mean": float(np.mean(flat)),
        "median": float(np.median(flat)),
        "ci95_low": float(np.percentile(means, 2.5)),
        "ci95_high": float(np.percentile(means, 97.5)),
        "draws": draws,
    }


def run_comparison(cache: SliceCache, protocol: dict[str, Any]) -> dict[str, Any]:
    manifest = qualification_manifest()
    cases = []
    jobs = {row["id"]: row for row in __import__("benchmarks.track8c4.manifest", fromlist=["load_track7e3_jobs"]).load_track7e3_jobs()}
    for pair in manifest["comparable_manufacturing_cases"]["cases"]:
        job = jobs.get(f"{pair['fixture']}:{pair['material']}:track6c") or {
            "id": pair["case_id"],
            "fixture": pair["fixture"],
            "material": pair["material"],
            "profile": PROFILE_FOR_MATERIAL.get(pair["material"], "Bambu PLA Basic"),
            "policy": "strict_support_free" if "f1" in pair["fixture"] else "automatic",
            "geometry_sha256": pair["geometry_sha256"],
            "geometry_reference": pair["geometry_reference"],
        }
        cases.append(job)
    results = []
    total = len(cases) * len(protocol["arms"])
    done = 0
    systematic = []
    for case in cases:
        case_rows = {"case_id": f"{case['fixture']}:{case['material']}", "fixture": case["fixture"], "material": case["material"], "arms": {}}
        for arm in protocol["arms"]:
            label = f"{arm['engine']}@{arm['budget']}"
            try:
                outcome = run_arm(cache, case, arm["engine"], int(arm["budget"]))
            except Exception as exc:
                outcome = {"engine": arm["engine"], "budget": arm["budget"], "status": "INTERNAL_ERROR", "detail": f"{type(exc).__name__}: {exc}"}
                systematic.append(outcome["detail"])
            case_rows["arms"][label] = outcome
            done += 1
            _progress("comparison", completed=done, expected=total, last=f"{case_rows['case_id']}:{label}")
            if len(systematic) >= 3:
                payload = {"status": "STOPPED_SYSTEMATIC_ERROR", "errors": systematic, "results": results + [case_rows]}
                _write(REPORTS / "track8c4b_comparison.json", payload)
                return payload
        results.append(case_rows)
    payload = {"status": "COMPLETED", "results": results, "cache_hits": cache.cache_hits, "invocations": cache.invocations}
    _write(REPORTS / "track8c4b_comparison.json", payload)
    return payload


def summarize_comparison(comparison: dict[str, Any], protocol: dict[str, Any]) -> dict[str, Any]:
    paired = []
    by_arm_quality: dict[str, dict[str, list[float]]] = {}
    by_arm_changed: dict[str, dict[str, list[float]]] = {}
    for case in comparison.get("results") or []:
        baseline = (case.get("arms") or {}).get("TRACK6C_BASELINE@1") or {}
        base_sel = baseline.get("selected") or {}
        base_dur = base_sel.get("duration_s")
        base_prep = float(baseline.get("preparation_s") or 0.0)
        for label, arm in (case.get("arms") or {}).items():
            if label == "TRACK6C_BASELINE@1":
                continue
            selected = arm.get("selected") or {}
            cand_dur = selected.get("duration_s")
            prep = float(arm.get("preparation_s") or 0.0)
            extra_prep = max(0.0, prep - base_prep)
            unavailable = base_dur is None or cand_dur is None
            net = None if unavailable else float(base_dur) - float(cand_dur) - extra_prep
            equivalent = quality_equivalent(baseline, arm)
            row = {
                "case_id": case["case_id"],
                "fixture": case["fixture"],
                "material": case["material"],
                "arm": label,
                "baseline_duration_s": base_dur,
                "candidate_duration_s": cand_dur,
                "additional_prep_s": extra_prep,
                "net_seconds_saved": net,
                "quality_equivalent": equivalent,
                "unavailable": unavailable,
                "baseline_status": baseline.get("status"),
                "candidate_status": arm.get("status"),
            }
            paired.append(row)
            bucket = by_arm_quality if equivalent else by_arm_changed
            bucket.setdefault(label, {}).setdefault(case["fixture"], []).append(0.0 if net is None else float(net))
    summaries = {}
    for label, clusters in by_arm_quality.items():
        flats = [v for vals in clusters.values() for v in vals]
        summaries[label] = {
            "quality_equivalent_rows": len(flats),
            "positive_net_fraction": None if not flats else sum(1 for v in flats if v > 0) / len(flats),
            "mean_net_s": None if not flats else float(np.mean(flats)),
            "median_net_s": None if not flats else float(np.median(flats)),
            "worst_slowdown_s": None if not flats else float(min(flats)),
            "clustered": clustered_bootstrap(clusters),
        }
    changed = {label: {"rows": sum(len(v) for v in clusters.values())} for label, clusters in by_arm_changed.items()}
    payload = {
        "paired_rows": paired,
        "quality_equivalent": summaries,
        "quality_changed": changed,
        "unavailable_rows": sum(1 for row in paired if row["unavailable"]),
        "protocol_sha256": protocol.get("protocol_sha256"),
        "physical_claims": False,
    }
    _write(REPORTS / "track8c4b_paired_summary.json", payload)
    return payload


def run_historical(cache: SliceCache) -> dict[str, Any]:
    worktree = WORK / "historical_7d3"
    if worktree.exists():
        subprocess.run(["git", "worktree", "remove", "--force", str(worktree)], cwd=ROOT, capture_output=True, text=True, check=False)
    add = subprocess.run(
        ["git", "worktree", "add", "--detach", str(worktree), HISTORICAL_REVISION],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    jobs = qualification_manifest()["historical_engine_jobs"]["cases"]
    rows = []
    imported = None
    if add.returncode == 0:
        probe = subprocess.run(
            [sys.executable, "-c",
             "import studio.optimizer.router as r,sys; print(r.__file__); print(sys.executable)"],
            cwd=str(worktree), capture_output=True, text=True, check=False,
            env={**os.environ, "PYTHONPATH": str(worktree)},
        )
        imported = (probe.stdout or "").strip().splitlines()[0] if probe.stdout else ""
    worker = ROOT / "benchmarks" / "track8c4b" / "historical_worker.py"
    python = sys.executable
    for case in jobs:
        compiled = compile_configuration(baseline_config(case), {"name": "baseline"})
        generation = {"source": "unavailable", "imported": imported}
        result = {"status": "BLOCKED", "detail": "historical_worktree_unavailable", "duration_s": None}
        if add.returncode == 0:
            job_dir = WORK / "historical_jobs" / str(case["id"]).replace(":", "_")
            job_dir.mkdir(parents=True, exist_ok=True)
            request = {
                "repo": str(ROOT),
                "worktree": str(worktree),
                "case": case,
                "baseline": baseline_config(case),
                "geometry": str(ROOT / str(case["geometry_reference"])),
                "project": str(job_dir),
                "output": str(job_dir / "selection.json"),
            }
            req_path = job_dir / "request.json"
            _write(req_path, request)
            env = dict(**{k: v for k, v in __import__("os").environ.items()})
            env["PYTHONPATH"] = str(worktree)
            proc = subprocess.run(
                [str(python), str(worker), str(req_path)],
                cwd=str(worktree), capture_output=True, text=True, check=False, env=env,
            )
            if proc.returncode == 0 and (job_dir / "selection.json").is_file():
                selection = json.loads((job_dir / "selection.json").read_text(encoding="utf-8"))
                generation = {
                    "source": "historical_7d3_hybrid",
                    "imported": selection.get("imported_module"),
                    "proposal_count": selection.get("proposal_count"),
                    "eval_count": len(selection.get("evaluations") or []),
                }
                # Re-slice the historically selected compiled configuration on the current
                # evaluator only when the historical worker produced a verified artifact.
                verified = [row for row in (selection.get("evaluations") or []) if row.get("verified")]
                if verified:
                    best = min(
                        verified,
                        key=lambda row: float((row.get("stats") or {}).get("prediction_seconds") or 1e18),
                    )
                    artifact = best.get("sliced_3mf")
                    inspection = inspect_sliced_3mf(Path(artifact)) if artifact else {"ok": False}
                    result = {
                        "status": "SUCCEEDED" if inspection.get("ok") else "ARTIFACT_INSPECTION_FAILED",
                        "detail": None,
                        "duration_s": inspection.get("duration_s"),
                        "artifact": artifact,
                        "independent_inspection": inspection.get("ok"),
                    }
                else:
                    errors = [row.get("error") for row in (selection.get("evaluations") or []) if row.get("error")]
                    # Historical Hybrid may stop before evaluate() on a strict review.
                    # Re-observe the same geometry with the current fail-closed slicer path
                    # so the rejection reason is attributable rather than silent.
                    observed = cache.evaluate(case, compiled)
                    detail = errors[0] if errors else (observed.get("detail") or "no_verified_historical_evaluation")
                    result = {
                        "status": observed.get("status") or "FAILED_SUBPROCESS",
                        "detail": detail,
                        "duration_s": observed.get("duration_s"),
                    }
                    generation["historical_eval_count"] = 0
                    generation["reobserved_with_current_slicer"] = True
            else:
                result = {
                    "status": "FAILED_SUBPROCESS",
                    "detail": (proc.stderr or proc.stdout or "historical_worker_failed")[:400],
                    "duration_s": None,
                }
        rows.append({
            "id": case["id"],
            "status": result.get("status"),
            "detail": result.get("detail"),
            "duration_s": result.get("duration_s"),
            "generation": generation,
            "optional": case.get("optional"),
        })
        _progress("historical", completed=len(rows), expected=43)
    payload = {
        "worktree_created": add.returncode == 0,
        "worktree_error": add.stderr.strip()[:300] if add.returncode else None,
        "imported_module": imported,
        "jobs": rows,
        "accounted": len(rows),
        "expected": 43,
        "succeeded": sum(1 for row in rows if row["status"] == "SUCCEEDED"),
        "rejected": sum(1 for row in rows if row["status"] == "REJECTED"),
        "failed": sum(1 for row in rows if row["status"] not in {"SUCCEEDED", "REJECTED"}),
    }
    _write(REPORTS / "track8c4b_historical.json", payload)
    if worktree.exists():
        subprocess.run(["git", "worktree", "remove", "--force", str(worktree)], cwd=ROOT, capture_output=True, text=True, check=False)
    return payload


def run_handle(cache: SliceCache) -> dict[str, Any]:
    cases = list(qualification_manifest()["handle_regression_cases"]["cases"])
    rows = []
    for case in cases:
        brief = brief_for(case)
        base = baseline_config(case)
        legacy = propose_candidates(base, brief, {}).get("proposals") or []
        hier = generate_hierarchical_candidates(base, brief, {}, capacity=18).get("proposals") or []
        stages = []
        for label, proposals in (("legacy", legacy), ("hierarchical", hier)):
            for proposal in proposals[:8]:
                compiled = compile_configuration(base, proposal)
                compiled["filament_variant"] = material_profile(case)
                sliced = cache.evaluate(case, compiled)
                stages.append({
                    "generator": label,
                    "generated": True,
                    "compiled_fingerprint": compiled.get("configuration_fingerprint"),
                    "layer_height_mm": compiled.get("layer_height_mm"),
                    "status": sliced.get("status"),
                    "detail": sliced.get("detail"),
                    "duration_s": sliced.get("duration_s"),
                    "verified": sliced.get("verified"),
                })
        feasible = [row for row in stages if row.get("duration_s") is not None]
        winner = min(feasible, key=lambda row: float(row["duration_s"])) if feasible else None
        rows.append({
            "id": case["id"],
            "material": case["material"],
            "legacy_layer_heights": sorted({round(float(p.get("layer_height_mm") or 0.2), 2) for p in legacy}),
            "hierarchical_layer_heights": sorted({round(float(p.get("layer_height_mm") or 0.2), 2) for p in hier}),
            "stages": stages,
            "selected": winner,
        })
    payload = {"cases": rows, "count": len(rows)}
    _write(REPORTS / "track8c4b_handle.json", payload)
    return payload


def run_f1(cache: SliceCache) -> dict[str, Any]:
    cases = qualification_manifest()["f1_rejection_cases"]["cases"]
    rows = []
    for case in cases:
        compiled = compile_configuration(baseline_config(case), {"name": "baseline"})
        result = cache.evaluate(case, compiled)
        rows.append({
            "id": case["id"],
            "fixture": case["fixture"],
            "material": case["material"],
            "arm": case["arm"],
            "status": result.get("status"),
            "detail": result.get("detail"),
            "duration_s": result.get("duration_s"),
            "cohort": "original" if str(case["fixture"]).startswith("original_") else "corrected",
        })
    payload = {
        "original": [row for row in rows if row["cohort"] == "original"],
        "corrected": [row for row in rows if row["cohort"] == "corrected"],
        "original_rejected": sum(1 for row in rows if row["cohort"] == "original" and row["status"] == "REJECTED"),
        "corrected_succeeded": sum(1 for row in rows if row["cohort"] == "corrected" and row["status"] == "SUCCEEDED"),
        "rows": rows,
    }
    _write(REPORTS / "track8c4b_f1.json", payload)
    return payload


def write_recommendation(summary: dict[str, Any], smoke: dict[str, Any], pilot: dict[str, Any]) -> dict[str, Any]:
    winners = []
    for arm, stats in (summary.get("quality_equivalent") or {}).items():
        winners.append((arm, stats.get("mean_net_s"), stats.get("positive_net_fraction")))
    winners.sort(key=lambda row: (-(row[1] or -1e9)))
    payload = {
        "production_engine_unchanged": PRODUCTION_ENGINE,
        "historical_influence": HISTORICAL_INFLUENCE_DEFAULT,
        "recommendation": "Leave production on Track 6C. Real slicer estimates are not physical qualification.",
        "best_quality_equivalent_arm_by_mean_net": None if not winners else winners[0][0],
        "ranked": [{"arm": a, "mean_net_s": m, "positive_net_fraction": p} for a, m, p in winners],
        "limitations": [
            "Slicer-predicted duration is not a measured print time.",
            "No physical strength, fit, surface, or completion claim is made.",
            "Observer and physical-feedback work remain reserved for Track 8C.5.",
            "Physical qualification stays pending until an independently initiated real print provides evidence.",
        ],
        "smoke_passed": smoke.get("passed"),
        "pilot_passed": pilot.get("passed"),
    }
    _write(REPORTS / "track8c4b_recommendation.json", payload)
    return payload


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", default="all", choices=("preflight", "smoke", "pilot", "historical", "handle", "f1", "compare", "all"))
    args = parser.parse_args()
    WORK.mkdir(parents=True, exist_ok=True)
    REPORTS.mkdir(parents=True, exist_ok=True)
    preflight = run_preflight("REAL_BAMBU_STUDIO")
    _write(REPORTS / "track8c4b_preflight.json", preflight)
    if preflight["status"] != "READY":
        print(json.dumps({"status": preflight["status"], "blockers": preflight.get("blockers")}, indent=2))
        return 2
    if args.stage == "preflight":
        print(json.dumps({"status": "READY"}, indent=2))
        return 0
    cache = SliceCache(WORK)
    smoke = run_smoke(cache)
    audit = audit_smoke(smoke)
    if not smoke.get("passed") or not audit.get("passed"):
        print(json.dumps({"status": "SMOKE_FAILED", "audit": audit}, indent=2))
        return 1
    if args.stage == "smoke":
        print(json.dumps({"status": "SMOKE_PASSED"}, indent=2))
        return 0
    pilot = run_pilot(cache)
    if not pilot.get("passed"):
        print(json.dumps({"status": "PILOT_FAILED", "pilot": {k: pilot[k] for k in ("accepted_ok", "rejected_ok", "search_decision")}}, indent=2))
        return 1
    if args.stage == "pilot":
        print(json.dumps({"status": "PILOT_PASSED", "mean_slice_s": pilot.get("observed_mean_slice_s")}, indent=2))
        return 0
    include_secondary = True
    protocol = freeze_protocol(pilot, include_secondary=include_secondary)
    estimate = estimate_remaining(protocol, 43, pilot.get("observed_mean_slice_s"))
    if args.stage == "all" or args.stage == "historical":
        run_historical(cache)
    if args.stage == "all" or args.stage == "handle":
        run_handle(cache)
    if args.stage == "all" or args.stage == "f1":
        run_f1(cache)
    comparison = {"status": "SKIPPED"}
    summary = {}
    if args.stage in {"all", "compare"}:
        comparison = run_comparison(cache, protocol)
        if comparison.get("status") == "STOPPED_SYSTEMATIC_ERROR":
            print(json.dumps({"status": "STOPPED_SYSTEMATIC_ERROR"}, indent=2))
            return 1
        summary = summarize_comparison(comparison, protocol)
    rec = write_recommendation(summary, smoke, pilot)
    print(json.dumps({
        "status": "COMPLETED",
        "estimate": estimate,
        "recommendation": rec.get("best_quality_equivalent_arm_by_mean_net"),
        "production_engine": PRODUCTION_ENGINE,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
