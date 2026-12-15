"""Lightweight continuous GPU VRAM and system RAM monitor for expensive operations."""

from __future__ import annotations

import ctypes
import subprocess
import threading
import time
from typing import Any


class _MEMORYSTATUSEX(ctypes.Structure):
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


def sample_resources() -> dict[str, Any]:
    vram_used_mb = None
    vram_total_mb = None
    gpu_util_pct = None
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used,memory.total,utilization.gpu", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        ).stdout.strip()
        if out:
            parts = [p.strip() for p in out.splitlines()[0].split(",")]
            if len(parts) >= 3:
                vram_used_mb = int(parts[0])
                vram_total_mb = int(parts[1])
                gpu_util_pct = int(parts[2])
    except Exception:
        pass

    sys_used_gb = None
    sys_total_gb = None
    try:
        stat = _MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
        sys_total_gb = round(stat.ullTotalPhys / (1024**3), 2)
        sys_used_gb = round((stat.ullTotalPhys - stat.ullAvailPhys) / (1024**3), 2)
    except Exception:
        pass

    return {
        "vram_used_mb": vram_used_mb,
        "vram_total_mb": vram_total_mb,
        "gpu_util_pct": gpu_util_pct,
        "sys_ram_used_gb": sys_used_gb,
        "sys_ram_total_gb": sys_total_gb,
    }


class ResourceMonitor:
    """Polls GPU VRAM, GPU utilization, and system RAM on a background thread."""

    def __init__(self, interval_s: float = 0.5) -> None:
        self.interval_s = interval_s
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.samples: int = 0
        self.peak_vram_mb: int | None = None
        self.vram_total_mb: int | None = None
        self.peak_gpu_util_pct: int | None = None
        self.peak_sys_ram_gb: float | None = None
        self.sys_ram_total_gb: float | None = None

    def _record(self) -> None:
        s = sample_resources()
        self.samples += 1
        if s["vram_used_mb"] is not None:
            self.peak_vram_mb = max(self.peak_vram_mb or 0, s["vram_used_mb"])
        if s["vram_total_mb"] is not None:
            self.vram_total_mb = s["vram_total_mb"]
        if s["gpu_util_pct"] is not None:
            self.peak_gpu_util_pct = max(self.peak_gpu_util_pct or 0, s["gpu_util_pct"])
        if s["sys_ram_used_gb"] is not None:
            self.peak_sys_ram_gb = max(self.peak_sys_ram_gb or 0.0, s["sys_ram_used_gb"])
        if s["sys_ram_total_gb"] is not None:
            self.sys_ram_total_gb = s["sys_ram_total_gb"]

    def _run(self) -> None:
        while not self._stop.is_set():
            self._record()
            self._stop.wait(self.interval_s)

    def __enter__(self) -> "ResourceMonitor":
        self._record()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *args: object) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        self._record()

    def summary(self) -> dict[str, Any]:
        return {
            "samples": self.samples,
            "interval_s": self.interval_s,
            "peak_vram_mb": self.peak_vram_mb,
            "vram_total_mb": self.vram_total_mb,
            "peak_gpu_util_pct": self.peak_gpu_util_pct,
            "peak_sys_ram_gb": self.peak_sys_ram_gb,
            "sys_ram_total_gb": self.sys_ram_total_gb,
        }
