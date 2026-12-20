"""Run inside the isolated Track 7D.3 worktree. Do not import current optimizer modules."""
from __future__ import annotations

import json
import sys
from pathlib import Path


def main() -> int:
    payload = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    worktree = Path(payload["worktree"])
    sys.path = [str(worktree)] + [p for p in sys.path if Path(p).resolve() != Path(payload["repo"]).resolve()]
    from studio.intent import DesignBrief
    from studio.optimizer.compiler import compile_configuration
    from studio.optimizer.router import run_adaptive_hybrid
    from studio.optimizer.space import propose_candidates
    from studio.slicer import slice_artifact
    import studio.optimizer.router as router

    imported = str(Path(router.__file__).resolve())
    if str(worktree.resolve()) not in imported:
        raise RuntimeError(f"historical import leaked current source: {imported}")

    case = payload["case"]
    brief = DesignBrief(
        description=str(case.get("fixture") or "fixture"),
        material=str(case.get("material") or "pla"),
        support_policy=str(case.get("policy") or "automatic"),
        manufacturing_effort="standard",
        print_quantity=1,
    )
    base = dict(payload["baseline"])
    proposals = propose_candidates(base, brief, {}).get("proposals") or [base]
    compiled_pool = [compile_configuration(base, row) for row in proposals]
    evaluations = []

    def evaluate(candidate: dict) -> dict:
        project = Path(payload["project"]) / str(candidate.get("configuration_fingerprint") or "cand")[:16]
        project.mkdir(parents=True, exist_ok=True)
        try:
            result = slice_artifact(
                project,
                artifact_path=Path(payload["geometry"]),
                material=str(case.get("material") or "pla"),
                support_policy=str(case.get("policy") or "automatic"),
                manufacturing_config=candidate,
                update_project=False,
                force=True,
            )
            stats = result.get("stats") if isinstance(result.get("stats"), dict) else {}
            row = {
                "verified": bool(result.get("verified")),
                "stats": {
                    "prediction_seconds": stats.get("prediction_seconds", result.get("prediction_seconds")),
                    "filament_grams": stats.get("filament_grams", result.get("filament_grams")),
                },
                "sliced_3mf": result.get("sliced_3mf"),
                "fidelity": "slicer_derived",
            }
        except Exception as exc:
            row = {"verified": False, "stats": {}, "error": f"{type(exc).__name__}: {exc}", "fidelity": "unavailable"}
        evaluations.append({"fingerprint": candidate.get("configuration_fingerprint"), **row})
        return row

    native = run_adaptive_hybrid(
        compiled_pool,
        evaluate,
        objective="balanced",
        effort="standard",
        brief=brief,
        enable_history=False,
        persist_history=False,
        history_records=[],
    )
    out = {
        "imported_module": imported,
        "proposal_count": len(compiled_pool),
        "evaluations": evaluations,
        "native_keys": sorted(native)[:20] if isinstance(native, dict) else [],
        "selected": native.get("selected") or native.get("winner") or native.get("best"),
    }
    Path(payload["output"]).write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
