"""Read-only H2D observation, lifecycle, evidence, and persistent worker package.

This package contains zero printer-control capabilities.
"""

from studio.observation.association import associate_job
from studio.observation.camera import capture_h2d_snapshot
from studio.observation.configuration import ObservationConfig, default_observation_root, load_config, save_config
from studio.observation.health import build_health_report
from studio.observation.lifecycle import PrintLifecycle, STATES, reduce_state
from studio.observation.providers import ReplayProvider, home_assistant_capabilities, live_status
from studio.observation.repository import ObservationRepository
from studio.observation.retention import housekeeping, next_capture_due
from studio.observation.supervisor import set_login_startup, start_observer, stop_observer

__all__ = [
    "ObservationConfig",
    "ObservationRepository",
    "PrintLifecycle",
    "ReplayProvider",
    "STATES",
    "associate_job",
    "build_health_report",
    "capture_h2d_snapshot",
    "default_observation_root",
    "home_assistant_capabilities",
    "housekeeping",
    "live_status",
    "load_config",
    "next_capture_due",
    "reduce_state",
    "save_config",
    "set_login_startup",
    "start_observer",
    "stop_observer",
]
