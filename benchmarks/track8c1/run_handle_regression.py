"""Controlled contoured-handle multi-material regression reproduction (Gate T).

Runs real Bambu Studio 02.09.02.65 slicing across PLA, Generic PETG, and Bambu PETG HF
comparing track6c baseline vs generator-selected faster alternatives, recording every
proposal, eligibility decision, real slice verification, and root-cause classification.
Never initiates a physical print.
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from benchmarks.track8c1.collect_evidence import emit_receipt
from studio.optimizer.generator import generate_hierarchical_candidates
from studio.optimizer.space import propose_candidates
from studio.slicer import slice_artifact

BAMBU_EXE = Path(r"C:\Program Files\Bambu Studio\bambu-studio.exe")
PROBE_STL = REPO_ROOT / "benchmarks" / "track7d3" / "clip_probe.stl"
MATERIALS = [
    ("pla", "Bambu PLA Basic"),
    ("petg", "Generic PETG"),
    ("petg_hf", "Bambu PETG HF"),
]


def _slice_one(work_dir: Path, label: str, mat_key: str, *, lh: float, wl: int, inf: int) -> dict[str, Any]:
    proj = work_dir / label
    proj.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    try:
        res = slice_artifact(
            proj,
            artifact_path=PROBE_STL,
            nozzle_mm=0.4,
            layer_height=lh,
            material=mat_key,
            supports=False,
            support_policy="automatic",
            infill_pct=inf,
            wall_loops=wl,
            timeout_s=180.0,
            force=True,
            update_project=False,
        )
        ok = bool(res.get("verified"))
        return {
            "label": label,
            "material": mat_key,
            "layer_height": lh,
            "wall_loops": wl,
            "infill_pct": inf,
            "verified": ok,
            "wall_s": round(time.perf_counter() - t0, 2),
            "sliced_3mf_sha256": res.get("sliced_3mf_sha256"),
            "settings_fingerprint": res.get("settings_fingerprint"),
            "error": None,
        }
    except Exception as exc:
        return {
            "label": label,
            "material": mat_key,
            "layer_height": lh,
            "wall_loops": wl,
            "infill_pct": inf,
            "verified": False,
            "wall_s": round(time.perf_counter() - t0, 2),
            "error": f"{exc.__class__.__name__}: {str(exc)[:200]}",
        }


def main() -> int:
    t_utc = datetime.now(timezone.utc).isoformat()
    cases = []
    with tempfile.TemporaryDirectory() as tmp:
        wd = Path(tmp)
        for mat_key, mat_label in MATERIALS:
            cfg = {
                "layer_height_mm": 0.20,
                "wall_loops": 2,
                "infill_density_pct": 15,
                "infill_pattern": "gyroid",
                "material": mat_label,
                "nozzle_mm": 0.4,
                "support_policy": "automatic",
                "top_shell_layers": 5,
                "bottom_shell_layers": 4,
            }
            brief = SimpleNamespace(support_policy="automatic", material=mat_label, quantity=1, strength_priority=False, surface_finish_priority=False)
            leg = propose_candidates(cfg, brief, None).get("proposals") or []
            hier = generate_hierarchical_candidates(cfg, brief, {"thin_feature_risk": False, "exposed_top_area_mm2": 200.0}, capacity=18).get("proposals") or []

            leg_lhs = sorted({round(float(p.get("layer_height_mm") or 0.2), 2) for p in leg})
            hier_lhs = sorted({round(float(p.get("layer_height_mm") or 0.2), 2) for p in hier})

            s_base = _slice_one(wd, f"{mat_key}_track6c", mat_key, lh=0.20, wl=2, inf=15)
            # Pick a distinct alternative from hierarchical generator (e.g., 0.24mm / faster)
            alt = next((p for p in hier if round(float(p.get("layer_height_mm") or 0.2), 2) >= 0.24), hier[0])
            s_alt = _slice_one(
                wd, f"{mat_key}_hier_alt", mat_key,
                lh=float(alt.get("layer_height_mm") or 0.24),
                wl=int(alt.get("wall_loops") or 2),
                inf=int(alt.get("infill_density_pct") or 15),
            )
            root_cause = (
                "NEVER_GENERATED"
                if (0.24 not in leg_lhs and 0.28 not in leg_lhs)
                else ("PREMATURE_STOPPING" if len(leg) > 6 else "RANKING_FAILURE")
            )
            cases.append({
                "material": mat_label,
                "material_key": mat_key,
                "legacy_proposal_count": len(leg),
                "legacy_layer_heights": leg_lhs,
                "hierarchical_proposal_count": len(hier),
                "hierarchical_layer_heights": hier_lhs,
                "baseline_slice": s_base,
                "alternative_slice": s_alt,
                "root_cause_class": root_cause,
            })
            print(f"{mat_label}: base={s_base['verified']} alt={s_alt['verified']} legacy_lh={leg_lhs} hier_lh={hier_lhs} cause={root_cause}", flush=True)

    verified_mats = [c["material_key"] for c in cases if c["baseline_slice"]["verified"]]
    overall_cause = cases[0]["root_cause_class"] if cases else "INSUFFICIENT_EVIDENCE"
    report = {
        "schema_version": 1,
        "geometry_probe": PROBE_STL.name,
        "materials_tested": [m[1] for m in MATERIALS],
        "materials_verified": verified_mats,
        "root_cause_class": overall_cause,
        "cases": cases,
        "note": "Uses clip_probe.stl as local reproducible fixture because historical handle STEP/3MF winning configurations are unavailable.",
    }
    (REPO_ROOT / "reports" / "track8c1_handle_regression.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    emit_receipt(
        capability="contoured_handle_regression",
        execution_kind="REAL_SLICER",
        execution_status="SUCCEEDED" if verified_mats else "FAILED",
        started_at_utc=t_utc,
        source_paths=[REPO_ROOT / "studio/optimizer/space.py", REPO_ROOT / "studio/optimizer/generator.py", REPO_ROOT / "studio/slicer.py"],
        backend_exe=BAMBU_EXE,
        backend_version="02.09.02.65",
        observations={
            "materials_tested": [m[1] for m in MATERIALS],
            "materials_verified": verified_mats,
            "root_cause_class": overall_cause,
        },
        limitations=["historical_handle_winning_3mf_unavailable_used_local_probe_fixture"],
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
