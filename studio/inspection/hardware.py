"""Workstation inference policy. Model weights are not loaded here."""

from __future__ import annotations

import os


def memory_band(vram_mb: int | None) -> str:
    if vram_mb is None:
        return "cpu_only"
    if vram_mb < 6_000:
        return "cpu_only"
    if vram_mb < 10_000:
        return "restricted"
    if vram_mb < 14_000:
        return "moderate"
    if vram_mb < 20_000:
        return "workstation"
    return "large"


def discover_hardware() -> dict:
    vram = None
    name = None
    try:
        import subprocess
        completed = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5, check=False,
        )
        if completed.returncode == 0 and completed.stdout.strip():
            parts = [item.strip() for item in completed.stdout.splitlines()[0].split(",")]
            name = parts[0]
            vram = int(float(parts[1]))
    except (OSError, ValueError, subprocess.SubprocessError):
        vram = None
    band = memory_band(vram)
    return {
        "gpu_name": name,
        "vram_mb": vram,
        "band": band,
        "weights_loaded": False,
        "gaming_deferral": os.environ.get("AI3D_GAMING") == "1",
        "simulated_lower_vram": False,
    }


def inspection_allowed(hardware: dict) -> bool:
    """Optional multimodal inspection waits while gaming or when no GPU memory is known."""
    if hardware.get("gaming_deferral"):
        return False
    return hardware.get("band") in {"moderate", "workstation", "large"}
