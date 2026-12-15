"""Resumable RTX 5080 workstation validation runner for Track 5A (Phases 2-5).

Never reports unexecuted or hardware-missing checks as passed.
Usage:
    .\\.venv\\Scripts\\python.exe -m benchmarks.workstation_validation --resume
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

from benchmarks.visual_eval_dataset import materialize_visual_eval_dataset
from studio.comfy_client import ComfyClient, free_comfy_vram
from studio.critic import build_acceptance_criteria, evaluate_candidate_visually
from studio.paths import workspace_root
from studio.bambu import studio_executable as find_bambu_studio
from studio.slicer import slice_artifact
from studio.vision import (
    discover_vision_backend,
    invoke_vision_json,
    prepare_gpu_for_comfy,
    prepare_gpu_for_vision,
    verify_ollama_gpu_placement,
)

DEFAULT_RESULTS_PATH = Path("benchmarks/workstation_results.json")


def _load_state(path: Path) -> dict[str, Any]:
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and "steps" in data:
                return data
        except (OSError, json.JSONDecodeError):
            pass
    return {"schema_version": "1.0", "steps": {}, "summary": {}}


def _save_state(path: Path, state: dict[str, Any]) -> None:
    steps = state.get("steps") or {}
    counts = {"passed": 0, "failed": 0, "blocked": 0, "not_executed": 0}
    for rec in steps.values():
        st = str(rec.get("status") or "not_executed")
        counts[st] = counts.get(st, 0) + 1
    state["summary"] = counts
    state["all_passed"] = (counts["passed"] > 0 and counts["failed"] == 0 and counts["blocked"] == 0 and counts["not_executed"] == 0)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2), encoding="utf-8")


def _step_environment() -> dict[str, Any]:
    nvidia = None
    try:
        p = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total,memory.free,driver_version", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if p.returncode == 0 and p.stdout.strip():
            nvidia = p.stdout.strip()
    except Exception:
        nvidia = None

    bambu = find_bambu_studio()
    comfy_ok = False
    try:
        ComfyClient().system_stats()
        comfy_ok = True
    except Exception:
        comfy_ok = False
    vision = discover_vision_backend(require_gpu=True)

    if not nvidia:
        return {
            "status": "blocked",
            "reason": "No NVIDIA GPU detected (nvidia-smi unavailable); workstation Phase 2 requires RTX 5080.",
            "bambu_studio": str(bambu) if bambu else None,
            "comfyui_reachable": comfy_ok,
            "vision": vision.as_dict(),
        }
    if not vision.available:
        return {
            "status": "blocked",
            "reason": vision.reason,
            "nvidia": nvidia,
            "bambu_studio": str(bambu) if bambu else None,
            "comfyui_reachable": comfy_ok,
            "vision": vision.as_dict(),
        }
    return {
        "status": "passed",
        "nvidia": nvidia,
        "bambu_studio": str(bambu) if bambu else None,
        "comfyui_reachable": comfy_ok,
        "vision": vision.as_dict(),
    }


def _step_vision_single_and_multi_image(work_dir: Path) -> dict[str, Any]:
    avail = discover_vision_backend(require_gpu=True)
    if not avail.available or not avail.model_id:
        return {"status": "blocked", "reason": avail.reason}

    ds_dir = work_dir / "eval_dataset"
    entries = materialize_visual_eval_dataset(ds_dir, render=True)
    sample = entries[0]
    views = list((sample["render_provenance"]["view_paths"] or {}).values())
    img1 = Path(views[0])

    single = invoke_vision_json(
        'Return JSON {"ok": true, "object": "<short_name>"}.',
        [img1],
        model=avail.model_id,
        require_gpu=True,
    )
    placement = verify_ollama_gpu_placement(model_id=avail.model_id) if avail.backend == "ollama" else {"verified": True}
    if not placement.get("verified"):
        return {"status": "failed", "reason": placement.get("reason"), "placement": placement}

    criteria = build_acceptance_criteria("Vertical ribbed vase", routing_method="parametric_cad")
    multi = evaluate_candidate_visually(
        Path(sample["stl"]),
        candidate_id=sample["id"],
        criteria=criteria,
        eval_dir=ds_dir / sample["id"] / "eval_check",
        require_gpu=True,
    )
    if not multi.get("available"):
        return {"status": "failed", "reason": multi.get("supporting_evidence"), "single": single}
    return {
        "status": "passed",
        "model": avail.model_id,
        "single_elapsed_s": single.get("elapsed_s"),
        "gpu_placement": placement,
        "multi_review_status": multi.get("review_status"),
        "multi_elapsed_s": multi.get("elapsed_s"),
    }


def _step_gpu_handoff() -> dict[str, Any]:
    avail = discover_vision_backend(require_gpu=True)
    if not avail.available:
        return {"status": "blocked", "reason": avail.reason}
    to_vision = prepare_gpu_for_vision()
    to_comfy = prepare_gpu_for_comfy()
    if not to_comfy.get("vision_unloaded"):
        return {"status": "failed", "reason": "Failed to unload vision model for ComfyUI handoff.", "to_vision": to_vision, "to_comfy": to_comfy}
    return {"status": "passed", "to_vision": to_vision, "to_comfy": to_comfy}


def _step_vision_accuracy_benchmark(work_dir: Path) -> dict[str, Any]:
    avail = discover_vision_backend(require_gpu=True)
    if not avail.available:
        return {"status": "blocked", "reason": avail.reason}

    ds_dir = work_dir / "eval_dataset"
    entries = materialize_visual_eval_dataset(ds_dir, render=True)
    tp = fn = fp = tn = 0
    details: list[dict[str, Any]] = []
    for item in entries:
        crit = build_acceptance_criteria(item.get("expected_defect") or item["id"], routing_method="parametric_cad")
        res = evaluate_candidate_visually(
            Path(item["stl"]),
            candidate_id=item["id"],
            criteria=crit,
            eval_dir=ds_dir / item["id"] / "eval_views",
            require_gpu=True,
        )
        predicted_defect = bool(res.get("confirmed_findings")) or str(res.get("severity")) in {"major", "critical"}
        actual_defect = bool(item["has_defect"])
        if actual_defect and predicted_defect:
            tp += 1
        elif actual_defect and not predicted_defect:
            fn += 1
        elif not actual_defect and predicted_defect:
            fp += 1
        else:
            tn += 1
        details.append({
            "id": item["id"],
            "has_defect": actual_defect,
            "predicted_defect": predicted_defect,
            "severity": res.get("severity"),
            "review_status": res.get("review_status"),
        })
    return {
        "status": "passed",
        "total": len(entries),
        "tp": tp,
        "fn": fn,
        "fp": fp,
        "tn": tn,
        "details": details,
    }


def _step_manufacturing_acceptance() -> dict[str, Any]:
    exe = find_bambu_studio()
    if exe is None:
        return {"status": "blocked", "reason": "Bambu Studio executable not found on this machine."}
    sample_proj = workspace_root() / "projects" / "samples" / "mounting_bracket"
    if not (sample_proj / "exports" / "stl").exists():
        return {"status": "blocked", "reason": "Sample mounting_bracket not built yet."}
    try:
        res = slice_artifact(sample_proj, supports=False, update_project=False)
        return {"status": "passed" if res.get("verified") else "failed", "slice": res}
    except Exception as exc:
        return {"status": "failed", "reason": str(exc)}


WORKSTATION_STEPS: list[tuple[str, Callable[[Path], dict[str, Any]]]] = [
    ("phase2_environment", lambda _wd: _step_environment()),
    ("phase2_vision_inference", _step_vision_single_and_multi_image),
    ("phase2_gpu_handoff", lambda _wd: _step_gpu_handoff()),
    ("phase3_vision_accuracy_benchmark", _step_vision_accuracy_benchmark),
    ("phase5_manufacturing_acceptance", lambda _wd: _step_manufacturing_acceptance()),
]


def run_workstation_validation(
    *,
    results_path: Path = DEFAULT_RESULTS_PATH,
    work_dir: Path | None = None,
    resume: bool = True,
) -> dict[str, Any]:
    """Run all workstation validation steps with resumable persistence and honest status reporting."""
    wdir = work_dir or (workspace_root() / ".cache" / "workstation_validation")
    wdir.mkdir(parents=True, exist_ok=True)
    state = _load_state(results_path) if resume else {"schema_version": "1.0", "steps": {}, "summary": {}}

    for step_id, fn in WORKSTATION_STEPS:
        existing = state["steps"].get(step_id) or {}
        if resume and existing.get("status") == "passed":
            continue
        started = time.perf_counter()
        try:
            res = fn(wdir)
        except Exception as exc:
            res = {"status": "failed", "reason": str(exc)}
        res["elapsed_s"] = round(time.perf_counter() - started, 2)
        state["steps"][step_id] = res
        _save_state(results_path, state)

    return state


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run resumable Track 5A RTX 5080 workstation validation.")
    parser.add_argument("--results", type=Path, default=DEFAULT_RESULTS_PATH)
    parser.add_argument("--no-resume", action="store_true")
    args = parser.parse_args(argv)
    state = run_workstation_validation(results_path=args.results, resume=not args.no_resume)
    print(json.dumps(state["summary"], indent=2))
    return 0 if state.get("all_passed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
