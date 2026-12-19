"""Run real local Ollama 3-model vision comparison on a real H2D frame."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from benchmarks.track8c1.collect_evidence import emit_receipt
from studio.inspection.service import inspect_image
from studio.observation.configuration import default_observation_root


def gpu_vram_mb() -> int | None:
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5, check=False,
        )
        return int(out.stdout.strip().splitlines()[0]) if out.returncode == 0 else None
    except Exception:
        return None


def main() -> int:
    obs_root = default_observation_root()
    live_dir = obs_root / "track8c1_live"
    frames = sorted(live_dir.glob("h2d_live_*.jpg")) if live_dir.is_dir() else []
    if not frames:
        print("NO_LIVE_FRAME")
        return 2
    frame_path = frames[-1]
    data = frame_path.read_bytes()
    frame_sha = hashlib.sha256(data).hexdigest()

    tags_raw = json.loads(urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=10).read())
    digests = {m["name"]: m.get("digest", "")[:16] for m in tags_raw.get("models", [])}
    sizes_mb = {m["name"]: round(m.get("size", 0) / (1024 ** 2), 1) for m in tags_raw.get("models", [])}

    models = ["qwen3-vl:4b-instruct", "qwen3-vl:8b-instruct", "qwen3.5:9b"]
    rows = []
    for m in models:
        if m not in digests:
            rows.append({"model": m, "available": False})
            continue
        t_utc = datetime.now(timezone.utc).isoformat()
        vram_before = gpu_vram_mb()
        t0 = time.perf_counter()
        cold_res = inspect_image(
            data, occurrence_id="occ-track8c1-live", frame_ids=[f"fr-{frame_sha[:12]}"],
            resource_mode="normal", endpoint="http://127.0.0.1:11434", model=m, timeout_s=120, retries=1,
        )
        cold_s = round(time.perf_counter() - t0, 3)
        vram_after = gpu_vram_mb()

        t1 = time.perf_counter()
        warm_res = inspect_image(
            data, occurrence_id="occ-track8c1-live", frame_ids=[f"fr-{frame_sha[:12]}"],
            resource_mode="normal", endpoint="http://127.0.0.1:11434", model=m, timeout_s=120, retries=1,
        )
        warm_s = round(time.perf_counter() - t1, 3)

        resp_sha = hashlib.sha256(json.dumps(warm_res, sort_keys=True, default=str).encode("utf-8")).hexdigest()
        assessment = warm_res.get("assessment")
        schema_ok = assessment in {
            "INSUFFICIENT_EVIDENCE", "NO_OBVIOUS_VISIBLE_FAILURE",
            "POSSIBLE_ANOMALY", "REPEATED_ANOMALY", "STRONG_VISIBLE_FAILURE_EVIDENCE",
        }
        consistent = cold_res.get("assessment") == assessment
        model_err = warm_res.get("model_error") or (warm_res.get("model_result") or {}).get("error")
        row = {
            "model": m,
            "model_digest": digests[m],
            "size_mb": sizes_mb[m],
            "available": True,
            "cold_inference_s": cold_s,
            "warm_inference_s": warm_s,
            "vram_before_mb": vram_before,
            "vram_after_mb": vram_after,
            "cold_assessment": cold_res.get("assessment"),
            "warm_assessment": assessment,
            "consistent": consistent,
            "schema_valid": schema_ok,
            "response_sha256": resp_sha,
            "frame_sha256": frame_sha,
            "model_error": model_err,
            "observation": str(warm_res.get("observation") or "")[:240],
        }
        rows.append(row)
        print(f"{m}: cold={cold_s}s warm={warm_s}s vram={vram_after}MB assessment={assessment} consistent={consistent} err={model_err}", flush=True)
        emit_receipt(
            capability="vision_inference",
            execution_kind="LOCAL_MODEL_INFERENCE",
            execution_status="SUCCEEDED" if schema_ok and not model_err else "FAILED",
            started_at_utc=t_utc,
            source_paths=[REPO_ROOT / "studio/inspection/service.py", REPO_ROOT / "studio/inspection/ollama.py"],
            observations={
                "model": m,
                "model_digest": digests[m],
                "response_sha256": resp_sha,
                "inference_s": warm_s,
                "cold_inference_s": cold_s,
                "schema_valid": schema_ok,
                "assessment": assessment,
                "frame_sha256": frame_sha,
                "vram_after_mb": vram_after,
                "consistent": consistent,
            },
            limitations=["single_live_frame_no_defect_labels"],
        )

    (REPO_ROOT / "reports" / "track8c1_model_comparison.json").write_text(
        json.dumps({"schema_version": 1, "frame_sha256": frame_sha, "models": rows}, indent=2), encoding="utf-8"
    )
    (REPO_ROOT / "reports" / "track8c1_vision_execution.json").write_text(
        json.dumps({
            "schema_version": 1,
            "frame_sha256": frame_sha,
            "models_executed": len([r for r in rows if r.get("available")]),
            "results": rows,
        }, indent=2),
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
