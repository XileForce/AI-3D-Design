"""Hardware-aware resource scheduler for local observation and visual inspection.

Monitors GPU VRAM, system RAM, CPU usage, and explicit operating modes.
Never unloads models owned by unrelated applications.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from typing import Any

from studio.inspection.hardware import discover_hardware, memory_band
from studio.observation.configuration import RESOURCE_MODES


@dataclass
class ResourcePolicy:
    requested_mode: str
    effective_mode: str
    band: str
    allow_multimodal: bool
    allow_bulk_slicing: bool
    max_cpu_workers: int
    max_image_edge: int
    max_concurrent_inferences: int
    process_priority: str
    cpu_fallback_allowed: bool
    reason: str
    simulated: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "requested_mode": self.requested_mode,
            "effective_mode": self.effective_mode,
            "band": self.band,
            "allow_multimodal": self.allow_multimodal,
            "allow_bulk_slicing": self.allow_bulk_slicing,
            "max_cpu_workers": self.max_cpu_workers,
            "max_image_edge": self.max_image_edge,
            "max_concurrent_inferences": self.max_concurrent_inferences,
            "process_priority": self.process_priority,
            "cpu_fallback_allowed": self.cpu_fallback_allowed,
            "reason": self.reason,
            "simulated": self.simulated,
        }


def sample_gpu_utilization() -> dict[str, Any]:
    """Read-only nvidia-smi snapshot. Never modifies GPU clocks or residency."""
    try:
        completed = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,memory.free,memory.used,utilization.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if completed.returncode == 0 and completed.stdout.strip():
            parts = [p.strip() for p in completed.stdout.splitlines()[0].split(",")]
            return {
                "available": True,
                "gpu_name": parts[0],
                "vram_total_mb": int(float(parts[1])),
                "vram_free_mb": int(float(parts[2])),
                "vram_used_mb": int(float(parts[3])),
                "gpu_util_pct": float(parts[4]),
            }
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        pass
    return {"available": False, "vram_total_mb": None, "vram_free_mb": None, "vram_used_mb": None, "gpu_util_pct": None}


def sample_system_memory() -> dict[str, Any]:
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
                ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            return {
                "ram_total_mb": round(stat.ullTotalPhys / (1024 * 1024), 1),
                "ram_avail_mb": round(stat.ullAvailPhys / (1024 * 1024), 1),
                "ram_load_pct": int(stat.dwMemoryLoad),
            }
    except Exception:
        pass
    return {"ram_total_mb": None, "ram_avail_mb": None, "ram_load_pct": None}


def compute_resource_policy(
    requested_mode: str = "AUTOMATIC",
    *,
    hardware: dict[str, Any] | None = None,
    simulated_vram_mb: int | None = None,
    gaming_override: bool | None = None,
    pending_backlog: int = 0,
) -> ResourcePolicy:
    mode = str(requested_mode or "AUTOMATIC").upper()
    if mode not in RESOURCE_MODES:
        mode = "AUTOMATIC"
    hw = dict(hardware or discover_hardware())
    simulated = simulated_vram_mb is not None
    vram_mb = simulated_vram_mb if simulated else hw.get("vram_mb")
    band = memory_band(vram_mb)
    gaming = gaming_override if gaming_override is not None else (
        mode == "GAMING" or os.environ.get("AI3D_GAMING") == "1" or bool(hw.get("gaming_deferral"))
    )

    if mode == "OBSERVATION_ONLY":
        return ResourcePolicy(
            requested_mode=mode,
            effective_mode="OBSERVATION_ONLY",
            band=band,
            allow_multimodal=False,
            allow_bulk_slicing=False,
            max_cpu_workers=2,
            max_image_edge=1280,
            max_concurrent_inferences=0,
            process_priority="below_normal",
            cpu_fallback_allowed=False,
            reason="observation_only_mode",
            simulated=simulated,
        )

    if gaming:
        return ResourcePolicy(
            requested_mode=mode,
            effective_mode="GAMING",
            band=band,
            allow_multimodal=False,
            allow_bulk_slicing=False,
            max_cpu_workers=2,
            max_image_edge=1024,
            max_concurrent_inferences=0,
            process_priority="below_normal",
            cpu_fallback_allowed=False,
            reason="gaming_deferral_active",
            simulated=simulated,
        )

    if mode == "LOW_RESOURCE" or band == "cpu_only":
        return ResourcePolicy(
            requested_mode=mode,
            effective_mode="LOW_RESOURCE",
            band=band,
            allow_multimodal=False,
            allow_bulk_slicing=False,
            max_cpu_workers=2,
            max_image_edge=800,
            max_concurrent_inferences=0,
            process_priority="below_normal",
            cpu_fallback_allowed=True,
            reason="cpu_only_or_low_resource",
            simulated=simulated,
        )

    if band == "restricted":  # e.g., 8 GB GPU like RTX 5060
        return ResourcePolicy(
            requested_mode=mode,
            effective_mode="LOW_RESOURCE" if pending_backlog > 8 else "BALANCED",
            band=band,
            allow_multimodal=True,
            allow_bulk_slicing=False,
            max_cpu_workers=2,
            max_image_edge=896,
            max_concurrent_inferences=1,
            process_priority="below_normal",
            cpu_fallback_allowed=False,
            reason="restricted_vram_conservative_scheduling",
            simulated=simulated,
        )

    if band == "moderate":  # ~12 GB GPU
        return ResourcePolicy(
            requested_mode=mode,
            effective_mode="BALANCED",
            band=band,
            allow_multimodal=True,
            allow_bulk_slicing=True,
            max_cpu_workers=4,
            max_image_edge=1024,
            max_concurrent_inferences=1,
            process_priority="normal",
            cpu_fallback_allowed=False,
            reason="moderate_vram_adaptive",
            simulated=simulated,
        )

    if mode == "FULL_PERFORMANCE":
        return ResourcePolicy(
            requested_mode=mode,
            effective_mode="FULL_PERFORMANCE",
            band=band,
            allow_multimodal=True,
            allow_bulk_slicing=True,
            max_cpu_workers=max(4, min(8, (os.cpu_count() or 4) // 2)),
            max_image_edge=1600,
            max_concurrent_inferences=1,
            process_priority="normal",
            cpu_fallback_allowed=False,
            reason="full_performance_workstation",
            simulated=simulated,
        )

    return ResourcePolicy(
        requested_mode=mode,
        effective_mode="BALANCED",
        band=band,
        allow_multimodal=True,
        allow_bulk_slicing=True,
        max_cpu_workers=4,
        max_image_edge=1280,
        max_concurrent_inferences=1,
        process_priority="normal",
        cpu_fallback_allowed=False,
        reason="workstation_balanced",
        simulated=simulated,
    )
