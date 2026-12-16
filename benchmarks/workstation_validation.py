"""Resumable RTX 5080 workstation validation for Track 5A.

Resume is the default. Both flags are accepted:

    .\\.venv\\Scripts\\python.exe -m benchmarks.workstation_validation --resume
    .\\.venv\\Scripts\\python.exe -m benchmarks.workstation_validation --no-resume
    .\\.venv\\Scripts\\python.exe -m benchmarks.workstation_validation --phase 3 --step phase2_gpu_handoff

Unexecuted, blocked, pending, and insufficient-sample checks never count as passed.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata as importlib_metadata
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

from benchmarks.visual_eval_dataset import DATASET_CASES, materialize_visual_eval_dataset
from studio.bambu import studio_executable as find_bambu_studio
from studio.comfy_client import ComfyClient, run_comfy_inference
from studio.critic import build_acceptance_criteria, evaluate_candidate_visually
from studio.paths import workspace_root
from studio.vision import (
    VISION_PROMPT_VERSION,
    VISION_SCHEMA_VERSION,
    discover_vision_backend,
    invoke_vision_json,
    prepare_gpu_for_comfy,
    prepare_gpu_for_vision,
)

DEFAULT_RESULTS_PATH = Path("benchmarks/workstation_results.json")
MIN_DEFECTIVE_SAMPLES = 8
MIN_CONTROL_SAMPLES = 8
MAJOR_DEFECT_RECALL_MIN = 0.80
FALSE_POSITIVE_RATE_MAX = 0.10


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run resumable Track 5A RTX 5080 workstation validation.")
    parser.add_argument("--results", type=Path, default=DEFAULT_RESULTS_PATH)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--resume", dest="resume", action="store_true")
    group.add_argument("--no-resume", dest="resume", action="store_false")
    parser.set_defaults(resume=True)
    parser.add_argument("--phase", action="append", default=[], help="Phase number to run, repeatable.")
    parser.add_argument("--step", action="append", default=[], help="Individual step id to run, repeatable.")
    parser.add_argument("--run-live", action="store_true", help="Allow expensive live generation steps when hardware is present.")
    return parser.parse_args(argv)


def _git_commit() -> str:
    try:
        proc = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=5, cwd=workspace_root())
        if proc.returncode == 0:
            return proc.stdout.strip()
    except Exception:
        pass
    return "unknown"


def _nvidia_identity() -> str | None:
    try:
        proc = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    except Exception:
        return None
    return None


def _resource_snapshot() -> dict[str, Any]:
    vram_used = vram_free = None
    try:
        proc = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used,memory.free", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            used_s, free_s = [part.strip() for part in proc.stdout.splitlines()[0].split(",")]
            vram_used = int(float(used_s))
            vram_free = int(float(free_s))
    except Exception:
        pass
    ram_used = None
    try:
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            ram_used = int((stat.ullTotalPhys - stat.ullAvailPhys) / (1024 * 1024))
    except Exception:
        ram_used = None
    return {"vram_used_mb": vram_used, "vram_free_mb": vram_free, "system_ram_used_mb": ram_used}


def _dependency_versions() -> dict[str, str | None]:
    versions: dict[str, str | None] = {}
    for dist in ("build123d", "trimesh", "numpy", "Pillow"):
        try:
            versions[dist] = importlib_metadata.version(dist)
        except importlib_metadata.PackageNotFoundError:
            versions[dist] = None
    try:
        proc = subprocess.run(["ollama", "--version"], capture_output=True, text=True, timeout=5)
        text = (proc.stdout or proc.stderr or "").strip()
        versions["ollama"] = text or None
    except Exception:
        versions["ollama"] = None
    return versions


def runtime_fingerprint() -> dict[str, Any]:
    vision = discover_vision_backend(require_gpu=False)
    payload = {
        "commit": _git_commit(),
        "hardware": _nvidia_identity(),
        "python": sys.version.split()[0],
        "dependencies": _dependency_versions(),
        "vision_model": vision.model_id,
        "vision_digest": vision.model_version,
        "prompt_version": VISION_PROMPT_VERSION,
        "schema_version": VISION_SCHEMA_VERSION,
        "dataset_ids": [case["id"] for case in DATASET_CASES],
    }
    payload["fingerprint"] = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:20]
    return payload


def _peak_resources(work: Callable[[], Any]) -> tuple[Any, dict[str, Any]]:
    """Sample VRAM and system RAM while work runs and keep the highest observed values."""
    samples: list[dict[str, Any]] = []
    stop = threading.Event()

    def _watch() -> None:
        while not stop.is_set():
            samples.append(_resource_snapshot())
            stop.wait(0.5)

    thread = threading.Thread(target=_watch, daemon=True)
    thread.start()
    try:
        result = work()
    finally:
        stop.set()
        thread.join(timeout=2)
        samples.append(_resource_snapshot())
    peak_vram = None
    peak_ram = None
    for snap in samples:
        used = snap.get("vram_used_mb")
        ram = snap.get("system_ram_used_mb")
        if isinstance(used, int):
            peak_vram = used if peak_vram is None else max(peak_vram, used)
        if isinstance(ram, int):
            peak_ram = ram if peak_ram is None else max(peak_ram, ram)
    return result, {
        "peak_vram_used_mb": peak_vram,
        "peak_system_ram_used_mb": peak_ram,
        "samples": len(samples),
    }


def acceptance_criteria_for_case(item: dict[str, Any]) -> dict[str, Any]:
    """Build evaluator input from the intended design only. Ground truth stays out."""
    return build_acceptance_criteria(str(item.get("intended_description") or item["id"]), routing_method="parametric_cad")


def _feature_labels(row: dict[str, Any]) -> set[str]:
    return {str(label).strip().lower() for label in (row.get("predicted_feature_labels") or []) if str(label).strip()}


def score_visual_benchmark(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Score evaluator outputs. Abstentions and construction failures are not true negatives.

    A defective example counts as a true positive only when the predicted major
    finding names that example's expected feature. Any other major finding is a
    false-positive finding and does not satisfy the specific defect.
    """
    tp = fn = fp = tn = abstain = construction_failed = localized = 0
    unrelated = cosmetic = preference_hits = preference_total = 0
    for row in rows:
        if row.get("preference_correct") is not None and row.get("construction_ok", True):
            preference_total += 1
            preference_hits += 1 if row.get("preference_correct") else 0
        if not row.get("construction_ok", True):
            construction_failed += 1
            continue
        if row.get("abstained"):
            abstain += 1
            continue
        actual = bool(row["has_defect"])
        predicted = bool(row.get("predicted_major_defect"))
        labels = _feature_labels(row)
        expected = str(row.get("expected_feature") or "").strip().lower()
        specific = bool(expected) and expected in labels and predicted
        if actual and (specific or (predicted and not expected)):
            tp += 1
            if specific or row.get("localized"):
                localized += 1
        elif actual:
            fn += 1
            if predicted or labels:
                unrelated += 1
        elif predicted:
            fp += 1
        else:
            tn += 1
            if row.get("predicted_cosmetic"):
                cosmetic += 1
    defective = tp + fn
    controls = fp + tn
    recall = (tp / defective) if defective else None
    fpr = (fp / controls) if controls else None
    localization = (localized / tp) if tp else None
    sample_ok = defective >= MIN_DEFECTIVE_SAMPLES and controls >= MIN_CONTROL_SAMPLES
    metrics_ok = (
        sample_ok
        and construction_failed == 0
        and abstain == 0
        and recall is not None
        and fpr is not None
        and recall >= MAJOR_DEFECT_RECALL_MIN
        and fpr <= FALSE_POSITIVE_RATE_MAX
    )
    if construction_failed:
        status = "failed"
    elif not sample_ok:
        status = "insufficient_sample"
    elif metrics_ok:
        status = "passed"
    else:
        status = "failed"
    return {
        "status": status,
        "total": len(rows),
        "construction_failed": construction_failed,
        "abstentions": abstain,
        "true_positives": tp,
        "false_positives": fp,
        "true_negatives": tn,
        "false_negatives": fn,
        "major_defect_recall": recall,
        "false_positive_rate": fpr,
        "localization_accuracy": localization,
        "unrelated_major_findings": unrelated,
        "cosmetic_findings_on_valid": cosmetic,
        "paired_preference_agreement": (preference_hits / preference_total) if preference_total else None,
        "paired_preference_count": preference_total,
        "evaluation_coverage": round((tp + fn + fp + tn) / len(rows), 3) if rows else 0.0,
        "thresholds": {
            "min_defective": MIN_DEFECTIVE_SAMPLES,
            "min_controls": MIN_CONTROL_SAMPLES,
            "min_recall": MAJOR_DEFECT_RECALL_MIN,
            "max_false_positive_rate": FALSE_POSITIVE_RATE_MAX,
        },
    }


def _load_state(path: Path) -> dict[str, Any]:
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and "steps" in data:
                return data
        except (OSError, json.JSONDecodeError):
            pass
    return {"schema_version": "1.1", "steps": {}}


def _save_state(path: Path, state: dict[str, Any], mandatory_ids: list[str]) -> None:
    counts: dict[str, int] = {}
    for rec in (state.get("steps") or {}).values():
        status = str(rec.get("status") or "not_executed")
        counts[status] = counts.get(status, 0) + 1
    state["summary"] = counts
    state["all_passed"] = bool(mandatory_ids) and all(
        (state.get("steps") or {}).get(step_id, {}).get("status") == "passed" for step_id in mandatory_ids
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _step_environment() -> dict[str, Any]:
    nvidia = _nvidia_identity()
    vision = discover_vision_backend(require_gpu=True)
    comfy_ok = False
    try:
        ComfyClient().system_stats()
        comfy_ok = True
    except Exception:
        comfy_ok = False
    bambu = find_bambu_studio()
    checks = {
        "nvidia": bool(nvidia),
        "ollama_vision": bool(vision.available),
        "comfyui": comfy_ok,
        "bambu_studio": bambu is not None,
    }
    missing = [name for name, ok in checks.items() if not ok]
    return {
        "status": "passed" if not missing else "blocked",
        "reason": "All phase dependencies are present." if not missing else f"Missing dependencies: {', '.join(missing)}",
        "checks": checks,
        "nvidia": nvidia,
        "vision": vision.as_dict(),
        "bambu_studio": str(bambu) if bambu else None,
        "resources": _resource_snapshot(),
    }


def _first_render(sample: dict[str, Any]) -> Path:
    views = ((sample.get("eval_views") or {}).get("view_paths") or {})
    if not views:
        raise KeyError("Materialized dataset entry has no eval_views.view_paths.")
    return Path(next(iter(views.values())))


def _step_vision_single_and_multi_image(work_dir: Path) -> dict[str, Any]:
    avail = discover_vision_backend(require_gpu=True)
    if not avail.available or not avail.model_id:
        return {"status": "blocked", "reason": avail.reason}
    entries = [item for item in materialize_visual_eval_dataset(work_dir / "eval_dataset", render=True) if item.get("construction_ok")]
    if not entries:
        return {"status": "failed", "reason": "Dataset construction produced no evaluable geometry."}
    sample = entries[0]
    image = _first_render(sample)

    def _infer() -> tuple[dict[str, Any], dict[str, Any]]:
        single_result = invoke_vision_json(
            'Return JSON {"ok": true, "object": "<short_name>"}.',
            [image],
            model=avail.model_id,
            require_gpu=True,
        )
        criteria = acceptance_criteria_for_case(sample)
        multi_result = evaluate_candidate_visually(
            Path(sample["stl"]),
            candidate_id=sample["id"],
            criteria=criteria,
            eval_dir=work_dir / "eval_dataset" / sample["id"] / "eval_check",
            require_gpu=True,
        )
        return single_result, multi_result

    (single, multi), peak = _peak_resources(_infer)
    if not multi.get("available"):
        return {"status": "failed", "reason": multi.get("supporting_evidence") or multi.get("incomplete_reason"), "single": {"elapsed_s": single.get("elapsed_s")}, "peak_resources": peak}
    placement = single.get("gpu_placement") or {}
    if not placement.get("verified"):
        return {"status": "failed", "reason": "Single-image inference did not verify full GPU placement.", "placement": placement, "peak_resources": peak}
    return {
        "status": "passed",
        "model": avail.model_id,
        "model_digest": avail.model_version,
        "single_elapsed_s": single.get("elapsed_s"),
        "multi_elapsed_s": multi.get("elapsed_s"),
        "gpu_placement": placement,
        "peak_resources": peak,
    }


def _step_gpu_handoff(work_dir: Path) -> dict[str, Any]:
    avail = discover_vision_backend(require_gpu=True)
    if not avail.available or not avail.model_id:
        return {"status": "blocked", "reason": avail.reason}
    sample = next(item for item in materialize_visual_eval_dataset(work_dir / "eval_dataset", render=True) if item.get("construction_ok"))
    image = _first_render(sample)
    def _before() -> dict[str, Any]:
        prepare_gpu_for_vision(preferred_model=avail.model_id)
        return invoke_vision_json('Return JSON {"ok": true}.', [image], model=avail.model_id, require_gpu=True)

    first, peak_before = _peak_resources(_before)
    if not (first.get("gpu_placement") or {}).get("verified"):
        return {"status": "failed", "reason": "Inference before handoff did not verify GPU placement.", "placement": first.get("gpu_placement"), "peak_resources": peak_before}
    handoff = prepare_gpu_for_comfy(model_id=avail.model_id)
    if not handoff.get("vision_unloaded"):
        return {"status": "failed", "reason": "Studio-owned vision model did not unload.", "handoff": handoff, "peak_resources": peak_before}
    released = handoff.get("vram_released_mb")
    if not isinstance(released, (int, float)) or released <= 0:
        return {"status": "failed", "reason": "Measured VRAM was not released before the next inference workload.", "handoff": handoff}
    try:
        smoke_ref = Path(__file__).resolve().parent / "references" / "01_figurine.png"
        comfy_result = run_comfy_inference(smoke_image=smoke_ref if smoke_ref.is_file() else None)
    except Exception as exc:
        return {
            "status": "blocked",
            "reason": f"ComfyUI inference between vision stages did not complete: {exc}",
            "handoff": handoff,
            "executed": False,
        }
    if not comfy_result.get("ok") or not comfy_result.get("prompt_id"):
        return {"status": "failed", "reason": "ComfyUI inference between vision stages did not return a completed prompt.", "comfy": comfy_result}

    def _after() -> dict[str, Any]:
        prepare_gpu_for_vision(preferred_model=avail.model_id)
        return invoke_vision_json('Return JSON {"ok": true}.', [image], model=avail.model_id, require_gpu=True)

    second, peak_after = _peak_resources(_after)
    if not (second.get("gpu_placement") or {}).get("verified"):
        return {"status": "failed", "reason": "Inference after handoff did not verify GPU placement.", "handoff": handoff, "peak_resources": peak_after}
    return {
        "status": "passed",
        "model": avail.model_id,
        "model_digest": avail.model_version,
        "peak_resources_before": peak_before,
        "peak_resources_after": peak_after,
        "vram_released_mb": released,
        "free_vram_mb_before": handoff.get("free_vram_mb_before"),
        "free_vram_mb_after": handoff.get("free_vram_mb_after"),
        "comfy": comfy_result,
        "first_elapsed_s": first.get("elapsed_s"),
        "second_elapsed_s": second.get("elapsed_s"),
        "placement_before": first.get("gpu_placement"),
        "placement_after": second.get("gpu_placement"),
    }


def _step_vision_accuracy(work_dir: Path) -> dict[str, Any]:
    avail = discover_vision_backend(require_gpu=True)
    if not avail.available:
        return {"status": "blocked", "reason": avail.reason}
    entries = materialize_visual_eval_dataset(work_dir / "eval_dataset", render=True)
    rows: list[dict[str, Any]] = []
    for item in entries:
        if not item.get("construction_ok"):
            rows.append({"construction_ok": False, "has_defect": item["has_defect"]})
            continue
        criteria = acceptance_criteria_for_case(item)
        leaked = json.dumps(criteria).lower()
        secret = str(item.get("expected_defect") or "")
        feature = str(item.get("expected_feature") or "")
        if secret and secret.lower() in leaked:
            return {"status": "failed", "reason": "Ground-truth defect label leaked into acceptance criteria."}
        result = evaluate_candidate_visually(
            Path(item["stl"]),
            candidate_id=item["id"],
            criteria=criteria,
            eval_dir=work_dir / "eval_dataset" / item["id"] / "eval_views",
            require_gpu=True,
        )
        abstained = (not result.get("available")) or result.get("review_status") in {"unavailable", "incomplete"}
        findings = list(result.get("confirmed_findings") or [])
        labels = [str(finding.get("feature") or "") for finding in findings if isinstance(finding, dict)]
        severity = str(result.get("severity") or "none").lower()
        predicted = (not abstained) and severity in {"major", "critical"} and bool(labels or findings)
        rows.append(
            {
                "construction_ok": True,
                "has_defect": item["has_defect"],
                "abstained": abstained,
                "predicted_major_defect": predicted,
                "predicted_cosmetic": (not abstained) and severity == "minor",
                "predicted_feature_labels": labels,
                "expected_feature": item.get("expected_feature"),
                "split": item.get("split"),
                "pair_id": item.get("pair_id"),
            }
        )
    scored = score_visual_benchmark(rows)
    scored["model"] = avail.model_id
    scored["model_digest"] = avail.model_version
    scored["resources"] = _resource_snapshot()
    return scored


def _pending(phase: str, reason: str) -> dict[str, Any]:
    return {"status": "pending_manual", "phase": phase, "reason": reason, "executed": False}


def _step_phase4(work_dir: Path, *, run_live: bool) -> dict[str, Any]:
    if not run_live:
        return _pending("4", "Standard versus Exceptional live generation is registered and waits for --run-live on the RTX 5080 workstation.")
    if discover_vision_backend(require_gpu=True).available is False or _nvidia_identity() is None:
        return {"status": "blocked", "reason": "Live Phase 4 requires NVIDIA GPU, ComfyUI, and the vision model."}
    return _pending("4", "Live generation hook is present, but this hotfix does not launch an unattended multi-hour benchmark without a recorded workstation plan.")


def _step_orientation() -> dict[str, Any]:
    if find_bambu_studio() is None:
        return {"status": "blocked", "reason": "Bambu Studio is not installed. Orientation acceptance cannot run."}
    return _pending("5", "Full multi-orientation publication acceptance is registered and must be executed against the local Bambu Studio installation.")


def _step_dual_material() -> dict[str, Any]:
    if find_bambu_studio() is None:
        return {"status": "blocked", "reason": "Bambu Studio is not installed. Dual-material control cannot run."}
    return _pending("5", "Native two-filament H2D project control is registered and has not been executed.")


def _step_browser() -> dict[str, Any]:
    return _pending("6", "Live browser generation, revision, and Bambu Studio open is a manual workstation acceptance check.")


def workstation_steps(run_live: bool) -> list[dict[str, Any]]:
    return [
        {"id": "phase2_environment", "phase": "2", "mandatory": True, "fn": lambda _wd: _step_environment()},
        {"id": "phase2_vision_inference", "phase": "2", "mandatory": True, "fn": _step_vision_single_and_multi_image},
        {"id": "phase2_gpu_handoff", "phase": "2", "mandatory": True, "fn": _step_gpu_handoff},
        {"id": "phase3_vision_accuracy", "phase": "3", "mandatory": True, "fn": _step_vision_accuracy},
        {"id": "phase4_standard_vs_exceptional", "phase": "4", "mandatory": True, "fn": lambda wd: _step_phase4(wd, run_live=run_live)},
        {"id": "phase5_orientation_acceptance", "phase": "5", "mandatory": True, "fn": lambda _wd: _step_orientation()},
        {"id": "phase5_dual_material_control", "phase": "5", "mandatory": True, "fn": lambda _wd: _step_dual_material()},
        {"id": "phase6_browser_acceptance", "phase": "6", "mandatory": True, "fn": lambda _wd: _step_browser()},
    ]


def run_workstation_validation(
    *,
    results_path: Path = DEFAULT_RESULTS_PATH,
    work_dir: Path | None = None,
    resume: bool = True,
    phases: list[str] | None = None,
    steps: list[str] | None = None,
    run_live: bool = False,
) -> dict[str, Any]:
    catalog = workstation_steps(run_live)
    mandatory_ids = [item["id"] for item in catalog if item["mandatory"]]
    wdir = work_dir or (workspace_root() / ".cache" / "workstation_validation")
    wdir.mkdir(parents=True, exist_ok=True)
    fingerprint = runtime_fingerprint()
    state = _load_state(results_path) if resume else {"schema_version": "1.1", "steps": {}}
    if state.get("fingerprint", {}).get("fingerprint") != fingerprint["fingerprint"]:
        for rec in (state.get("steps") or {}).values():
            if rec.get("status") == "passed":
                rec["status"] = "stale"
                rec["stale_reason"] = "Implementation, hardware, model, or dataset fingerprint changed."
    state["fingerprint"] = fingerprint
    for item in catalog:
        state["steps"].setdefault(item["id"], {"status": "not_executed", "phase": item["phase"]})
    selected = catalog
    if phases or steps:
        wanted_phases = set(phases or [])
        wanted_steps = set(steps or [])
        selected = [
            item for item in catalog
            if item["id"] in wanted_steps or item["phase"] in wanted_phases
        ]
    for item in selected:
        existing = state["steps"].get(item["id"]) or {}
        if resume and existing.get("status") == "passed":
            continue
        started = time.perf_counter()
        try:
            result = item["fn"](wdir)
        except Exception as exc:
            result = {"status": "failed", "reason": str(exc)}
        result["elapsed_s"] = round(time.perf_counter() - started, 2)
        result["phase"] = item["phase"]
        state["steps"][item["id"]] = result
        _save_state(results_path, state, mandatory_ids)
    _save_state(results_path, state, mandatory_ids)
    return state


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    state = run_workstation_validation(
        results_path=args.results,
        resume=args.resume,
        phases=args.phase,
        steps=args.step,
        run_live=args.run_live,
    )
    print(json.dumps({"all_passed": state["all_passed"], "summary": state["summary"]}, indent=2))
    return 0 if state.get("all_passed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
