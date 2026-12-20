"""Historical Track 7D.3 / 8C.4 replay preparation. Does not start a print."""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from benchmarks.track8c4.manifest import historical_manifest

ROOT = Path(__file__).resolve().parents[2]
HISTORICAL_REVISION = "7f9213402ca1c98dddb3d78a9ceb285eb34ec211"


def revision_present() -> bool:
    result = subprocess.run(
        ["git", "cat-file", "-t", HISTORICAL_REVISION],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode == 0 and result.stdout.strip() == "commit"


def isolated_worktree_plan(work: Path) -> dict[str, Any]:
    return {
        "historical_revision": HISTORICAL_REVISION,
        "revision_present": revision_present(),
        "worktree": str(work / "historical_worktree"),
        "command": [
            "git", "worktree", "add", "--detach", str(work / "historical_worktree"), HISTORICAL_REVISION,
        ],
        "executed": False,
        "note": "Worktree creation is prepared for the workstation. Cloud harness records the plan and enumerated jobs.",
    }


def prepare_historical(work: Path) -> dict[str, Any]:
    manifest = historical_manifest()
    return {
        "manifest": manifest,
        "worktree_plan": isolated_worktree_plan(work),
        "outstanding_jobs": manifest["historical_engine_jobs"]["count"],
        "status": "PREPARED",
    }
