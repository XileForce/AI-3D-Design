"""Opt-in comparative benchmark runner for Pixal3D and TRELLIS.2.

Results are cached under .cache/benchmark/results.json so interrupted runs
can resume without repeating completed GPU jobs.
"""

from __future__ import annotations

import ctypes
import json
import subprocess
import time
from pathlib import Path

from studio.fingerprint import file_sha256, manufacturing_fingerprint
from studio.generate import generate_from_image, normalize_quality
from studio.paths import workspace_root
from studio.resources import ResourceMonitor

EVAL_VERSION = "3c.1"

STAGE_SPECS = {
    1: {
        "references": ["01_figurine.png"],
        "models": ["pixal3d", "trellis2"],
        "quality": "balanced",
        "height_mm": 120.0,
    },
    2: {
        "references": ["09_figurine_render.png", "10_creature_render.png", "11_bust_render.png"],
        "models": ["pixal3d", "trellis2"],
        "quality": "balanced",
        "height_mm": 180.0,
    },
    3: {
        "references": ["10_creature_render.png"],
        "models": ["pixal3d", "trellis2"],
        "quality": "final",
        "height_mm": 180.0,
    },
}


def _memory_snapshot() -> dict:
    vram_used_mb = None
    vram_total_mb = None
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        ).stdout.strip()
        if out and "," in out:
            u, t = out.splitlines()[0].split(",", 1)
            vram_used_mb = int(u.strip())
            vram_total_mb = int(t.strip())
    except Exception:
        pass

    sys_used_gb = None
    sys_total_gb = None
    try:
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
                ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
        sys_total_gb = round(stat.ullTotalPhys / (1024**3), 2)
        sys_used_gb = round((stat.ullTotalPhys - stat.ullAvailPhys) / (1024**3), 2)
    except Exception:
        pass

    return {
        "vram_used_mb": vram_used_mb,
        "vram_total_mb": vram_total_mb,
        "sys_ram_used_gb": sys_used_gb,
        "sys_ram_total_gb": sys_total_gb,
    }


def run_benchmark(*, stages: list[int] | None = None, seed: int = 1, resume: bool = True) -> dict:
    root = workspace_root()
    refs_dir = root / "benchmarks" / "references"
    cache_dir = root / ".cache" / "benchmark"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_file = cache_dir / "results.json"
    if resume and cache_file.is_file():
        data = json.loads(cache_file.read_text(encoding="utf-8"))
    else:
        data = {"runs": {}}

    selected = stages or [1, 2, 3]
    for stage in selected:
        spec = STAGE_SPECS[stage]
        quality = normalize_quality(spec["quality"])
        for ref_name in spec["references"]:
            ref_path = refs_dir / ref_name
            if not ref_path.is_file():
                continue
            for model in spec["models"]:
                key = f"s{stage}_{model}_{quality}_{ref_path.stem}_seed{seed}"
                ref_sha = file_sha256(ref_path)
                mfg_fp = manufacturing_fingerprint()
                config_sig = f"{EVAL_VERSION}:{ref_sha}:{model}:{quality}:{spec['height_mm']}:{seed}:{mfg_fp}"
                if (
                    resume
                    and key in data["runs"]
                    and data["runs"][key].get("status") == "completed"
                    and data["runs"][key].get("config_sig") == config_sig
                ):
                    continue
                project_name = f"bench-{key.replace('_', '-')}"
                mem_before = _memory_snapshot()
                t0 = time.perf_counter()
                try:
                    with ResourceMonitor() as mon:
                        res = generate_from_image(
                            project_name,
                            ref_path,
                            model=model,
                            quality=quality,
                            seed=seed,
                            height_mm=spec["height_mm"],
                            workflow_mode="native",
                            save_intermediates=False,
                        )
                    mem_after = _memory_snapshot()
                    rep = res["mesh"]["repair"]
                    val = res["assessment"] or {}
                    entry = {
                        "key": key,
                        "config_sig": config_sig,
                        "stage": stage,
                        "model": model,
                        "quality": quality,
                        "reference": ref_name,
                        "reference_sha256": ref_sha,
                        "seed": seed,
                        "status": "completed",
                        "total_s": round(time.perf_counter() - t0, 2),
                        "timings": res["timings"],
                        "readiness": res["readiness"],
                        "design_fidelity_status": rep.get("design_fidelity_status"),
                        "repair_outcome": rep.get("outcome"),
                        "before_stats": rep.get("before"),
                        "after_stats": rep.get("after"),
                        "fidelity": rep.get("fidelity"),
                        "warnings": [c["name"] for c in val.get("checks", []) if c["status"] == "warn"],
                        "mem_before": mem_before,
                        "mem_after": mem_after,
                        "resource_peaks": mon.summary(),
                        "print_stl": res["mesh"].get("print_stl"),
                        "contact_sheet": str(root / "projects" / project_name / "previews" / "contact_sheet.png"),
                    }
                except Exception as exc:
                    msg = str(exc).lower()
                    if "not reachable" in msg or "10061" in msg or "10055" in msg:
                        fail_kind = "service_interruption"
                    elif "memory" in msg or "oom" in msg:
                        fail_kind = "inference_failure"
                    else:
                        fail_kind = "pipeline_failure"
                    entry = {
                        "key": key,
                        "config_sig": config_sig,
                        "stage": stage,
                        "model": model,
                        "quality": quality,
                        "reference": ref_name,
                        "seed": seed,
                        "status": "failed",
                        "failure_kind": fail_kind,
                        "total_s": round(time.perf_counter() - t0, 2),
                        "error": str(exc),
                        "mem_before": mem_before,
                        "mem_after": _memory_snapshot(),
                    }
                data["runs"][key] = entry
                cache_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return data
