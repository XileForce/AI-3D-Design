"""Build reports/track8c3_algorithm_registry.json.

Documents every registered Track 8C.3 comparison engine: exact Python
module/callable, real source SHA-256 fingerprints (both the controlled adapter
and the native production callable it invokes), native vs controlled mode, and
verified smoke execution results across deterministic track7e2 problems.
"""
from __future__ import annotations

import importlib
import json
import time
from pathlib import Path

from studio.evidence.provenance import sha256_file

from benchmarks.track7e2.problems import Problem
from benchmarks.track8c3.adapters.base import ADAPTER_REGISTRY, build_adapter_trace_registry, run_adapter

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "reports" / "track8c3_algorithm_registry.json"
SMOKE_PROBLEMS = (("separable", 0), ("mixed", 1), ("strong_pair", 2))


def _module_sha(module_name: str) -> dict:
    try:
        module = importlib.import_module(module_name)
        path = Path(str(getattr(module, "__file__", "")))
        return {"module": module_name, "file": str(path), "sha256": sha256_file(path), "importable": True}
    except Exception as exc:
        return {"module": module_name, "importable": False, "error": str(exc)}


def main() -> int:
    started = time.perf_counter()
    trace_registry = build_adapter_trace_registry()
    verify_ok, verify_findings = trace_registry.verify_registration_sources()

    engines = {}
    for engine_id, spec in ADAPTER_REGISTRY.items():
        adapter_mod = _module_sha(spec["module"])
        native_mod = _module_sha(spec["native_module"])
        native_callable_exists = False
        if native_mod.get("importable"):
            module = importlib.import_module(spec["native_module"])
            target_name = spec["native_callable"].split(".")[-1]
            target = getattr(module, target_name, None)
            if target is None and "." in spec["native_callable"]:
                # e.g. Acquisition.choose style references
                head, _, attr = spec["native_callable"].rpartition(".")
                owner = getattr(module, head.split(".")[-1], None) or getattr(module, head, None)
                target = getattr(owner, attr, None) if owner is not None else None
            native_callable_exists = callable(target)

        smoke = []
        for family, seed in SMOKE_PROBLEMS:
            problem = Problem(family, seed)
            result = run_adapter(engine_id, problem, trial_budget=5)
            smoke.append({
                "problem": f"{family}:{seed}",
                "eval_count": result.eval_count,
                "selected_candidate_id": result.selected_candidate_id,
                "trace_verified": result.trace_verified,
                "stopping_reason": result.stopping_reason,
                "error": result.error,
                "evaluation_order": list(result.evaluation_order),
            })
        registration = trace_registry.require(engine_id)
        engines[engine_id] = {
            "engine_id": engine_id,
            "controlled_adapter": {
                "module": spec["module"],
                "callable": spec["callable"],
                "sha256": adapter_mod.get("sha256"),
                "importable": adapter_mod.get("importable"),
            },
            "native_production_callable": {
                "module": spec["native_module"],
                "callable": spec["native_callable"],
                "sha256": native_mod.get("sha256"),
                "importable": native_mod.get("importable"),
                "callable_resolved": native_callable_exists,
            },
            "mode": spec["mode"],
            "note": spec.get("note"),
            "registered_source_fingerprint": registration.source_fingerprint,
            "smoke_results": smoke,
            "smoke_all_traces_verified": all(row["trace_verified"] for row in smoke),
            "smoke_all_error_free": all(row["error"] is None for row in smoke),
        }

    report = {
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "engine_count": len(engines),
        "engine_ids": sorted(engines),
        "trace_registry_source_verification": {
            "ok": bool(verify_ok),
            "findings": [str(f) for f in verify_findings],
        },
        "engines": engines,
        "all_engines": {
            "count": len(engines),
            "all_importable": all(e["controlled_adapter"]["importable"] and e["native_production_callable"]["importable"] for e in engines.values()),
            "all_native_callables_resolved": all(e["native_production_callable"]["callable_resolved"] for e in engines.values()),
            "all_smoke_traces_verified": all(e["smoke_all_traces_verified"] for e in engines.values()),
            "all_smoke_error_free": all(e["smoke_all_error_free"] for e in engines.values()),
        },
        "duration_s": round(time.perf_counter() - started, 2),
    }
    REPORT.write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
    print(json.dumps({"engine_count": report["engine_count"], **report["all_engines"],
                      "registry_sources_ok": bool(verify_ok), "duration_s": report["duration_s"]}, indent=2))
    ok = all(report["all_engines"].values()) and verify_ok
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
