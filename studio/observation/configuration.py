"""Explicit local configuration for persistent H2D observation.

Read-only only: no printer-control settings exist in this schema.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from studio.printer_intelligence import credentials_path

RESOURCE_MODES = (
    "AUTOMATIC",
    "FULL_PERFORMANCE",
    "BALANCED",
    "LOW_RESOURCE",
    "GAMING",
    "OBSERVATION_ONLY",
)


def default_observation_root() -> Path:
    override = os.environ.get("AI3D_OBSERVATION_ROOT")
    if override:
        return Path(override)
    return credentials_path().parent / "observation"


def config_path(root: Path | None = None) -> Path:
    return (root or default_observation_root()) / "config.json"


@dataclass
class ObservationConfig:
    poll_interval_s: float = 15.0
    reconcile_interval_s: float = 60.0
    use_websocket: bool = True
    first_layer_interval_s: float = 45.0
    normal_interval_s: float = 240.0
    anomaly_interval_s: float = 25.0
    post_completion_delay_s: float = 60.0
    progress_milestone_pct: float = 10.0
    stale_telemetry_s: float = 120.0
    max_storage_mb: float = 1024.0
    retention_days: float = 7.0
    min_free_disk_mb: float = 256.0
    resource_mode: str = "AUTOMATIC"
    auto_inspect: bool = True
    ollama_endpoint: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen3.5:9b"
    ollama_timeout_s: float = 90.0
    ollama_retries: int = 1
    max_queue_size: int = 64
    log_max_bytes: int = 2_000_000
    log_backups: int = 3
    start_at_login: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    def validated(self) -> "ObservationConfig":
        mode = str(self.resource_mode or "AUTOMATIC").upper()
        if mode not in RESOURCE_MODES:
            mode = "AUTOMATIC"
        self.resource_mode = mode
        self.poll_interval_s = max(2.0, float(self.poll_interval_s))
        self.reconcile_interval_s = max(10.0, float(self.reconcile_interval_s))
        self.first_layer_interval_s = max(10.0, float(self.first_layer_interval_s))
        self.normal_interval_s = max(30.0, float(self.normal_interval_s))
        self.anomaly_interval_s = max(10.0, float(self.anomaly_interval_s))
        self.post_completion_delay_s = max(5.0, float(self.post_completion_delay_s))
        self.progress_milestone_pct = min(50.0, max(5.0, float(self.progress_milestone_pct)))
        self.max_storage_mb = max(32.0, float(self.max_storage_mb))
        self.retention_days = max(0.5, float(self.retention_days))
        self.min_free_disk_mb = max(32.0, float(self.min_free_disk_mb))
        self.max_queue_size = max(4, min(512, int(self.max_queue_size)))
        self.start_at_login = bool(self.start_at_login)
        return self

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_config(root: Path | None = None) -> ObservationConfig:
    path = config_path(root)
    if not path.is_file():
        return ObservationConfig().validated()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ObservationConfig().validated()
    if not isinstance(raw, dict):
        return ObservationConfig().validated()
    known = {k: v for k, v in raw.items() if k in ObservationConfig.__dataclass_fields__}
    return ObservationConfig(**known).validated()


def save_config(cfg: ObservationConfig, root: Path | None = None) -> Path:
    cfg.validated()
    path = config_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cfg.to_dict(), indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(path)
    return path
