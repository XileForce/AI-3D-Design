"""Local multimodal vision-language adapter for 3D design review.

Distinct from the Qwen3 text encoder used by FLUX.2 Klein in ComfyUI.
Supports local Ollama and OpenAI-compatible llama.cpp servers with bounded context,
sequential GPU memory management, structured output validation, and content-addressed caching.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from PIL import Image

VISION_PROMPT_VERSION = "track6-critic-v3"
VISION_SCHEMA_VERSION = "1.1"

RECOMMENDED_VISION_MODELS = (
    "qwen3.5:9b",
    "qwen3-vl:8b-instruct",
    "qwen3.5:4b",
    "qwen3-vl:4b-instruct",
    "qwen3-vl:8b",
    "qwen3-vl:4b",
)

MODEL_VRAM_REQUIREMENTS_MB: dict[str, int] = {
    "qwen3.5:9b": 6800,
    "qwen3-vl:8b-instruct": 6200,
    "qwen3-vl:8b": 6200,
    "qwen3.5:4b": 3400,
    "qwen3-vl:4b-instruct": 3200,
    "qwen3-vl:4b": 3200,
}

MAX_IMAGES_PER_CALL = 8
IMAGE_TOKEN_ESTIMATE = 280
SUPPORTED_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
FULL_GPU_RESIDENCY = 0.98
PARTIAL_OFFLOAD_FLOOR = 0.70
_OWNED_MODELS: set[str] = set()
_OWNED_LOCK = threading.Lock()


def register_studio_vision_model(model_id: str) -> None:
    """Record a vision model this studio loaded so handoff does not unload unrelated models."""
    with _OWNED_LOCK:
        _OWNED_MODELS.add(model_id)


def studio_owned_vision_models() -> list[str]:
    with _OWNED_LOCK:
        return sorted(_OWNED_MODELS)


def _allow_partial_cpu_offload() -> bool:
    return os.environ.get("STUDIO_VISION_ALLOW_CPU_OFFLOAD", "").strip() == "1"


def required_vram_for_model(model_id: str | None) -> int:
    """Return model-aware minimum VRAM in MB rather than an arbitrary 2 GB floor."""
    if not model_id:
        return 6200
    low = model_id.lower().strip()
    if low in MODEL_VRAM_REQUIREMENTS_MB:
        return MODEL_VRAM_REQUIREMENTS_MB[low]
    for prefix, req in MODEL_VRAM_REQUIREMENTS_MB.items():
        if low.startswith(prefix.split(":")[0]) and prefix.split(":")[1] in low:
            return req
    if "9b" in low or "8b" in low:
        return 6200
    if "4b" in low:
        return 3400
    return 4096


@dataclass
class VisionAvailability:
    available: bool
    backend: str
    base_url: str
    model_id: str | None = None
    model_version: str | None = None
    reason: str = ""
    gpu_vram_free_mb: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _vision_base_url(base_url: str | None = None) -> str:
    raw = (base_url or os.environ.get("STUDIO_VISION_URL") or "http://127.0.0.1:11434").strip().rstrip("/")
    parsed = urllib.parse.urlparse(raw)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or host not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError(
            f"Local vision endpoint must be loopback (127.0.0.1, localhost, or ::1); got '{raw}'."
        )
    return raw


def _preferred_model(model: str | None = None) -> str | None:
    return model or os.environ.get("STUDIO_VISION_MODEL") or None


def _query_free_vram_mb() -> int | None:
    """Query free GPU VRAM via nvidia-smi. Returns None if no NVIDIA GPU/driver is present."""
    try:
        proc = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        if proc.returncode != 0:
            return None
        lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
        if not lines:
            return None
        return int(float(lines[0]))
    except Exception:
        return None


def _http_json(url: str, *, payload: dict[str, Any] | None = None, timeout: float = 10.0) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method="POST" if payload is not None else "GET",
        headers={"Content-Type": "application/json"} if payload is not None else {},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def discover_vision_backend(
    *,
    base_url: str | None = None,
    preferred_model: str | None = None,
    min_vram_mb: int | None = None,
    require_gpu: bool = True,
) -> VisionAvailability:
    """Discover a local multimodal VLM runtime (Ollama or llama.cpp OpenAI-compatible server)."""
    try:
        url = _vision_base_url(base_url)
    except ValueError as exc:
        return VisionAvailability(
            available=False,
            backend="none",
            base_url=str(base_url or ""),
            reason=str(exc),
            gpu_vram_free_mb=None,
        )
    pref = _preferred_model(preferred_model)
    free_vram = _query_free_vram_mb()

    if require_gpu and free_vram is None:
        return VisionAvailability(
            available=False,
            backend="none",
            base_url=url,
            reason="No NVIDIA GPU detected (nvidia-smi unavailable); refusing silent CPU fallback for vision inference.",
            gpu_vram_free_mb=None,
        )

    # 1. Try Ollama /api/tags. A model already resident on GPU is not rejected for low free VRAM.
    try:
        tags = _http_json(f"{url}/api/tags", timeout=2.5)
        models = tags.get("models") or []
        names = [str(m.get("name") or "") for m in models if m.get("name")]
        chosen: str | None = None
        if pref and pref in names:
            chosen = pref
        else:
            for cand in RECOMMENDED_VISION_MODELS:
                if cand in names:
                    chosen = cand
                    break
            if chosen is None and pref:
                # Prefix match (e.g. qwen3.5:9b-q4_K_M)
                chosen = next((n for n in names if n.startswith(pref.split(":")[0])), None)
        if chosen:
            model_req = int(min_vram_mb) if min_vram_mb is not None else required_vram_for_model(chosen)
            if require_gpu and free_vram is not None and free_vram < model_req:
                try:
                    resident = verify_ollama_gpu_placement(base_url=url, model_id=chosen)
                except Exception as exc:
                    resident = {"verified": False, "reason": f"GPU placement check failed: {exc}"}
                if not resident.get("verified"):
                    return VisionAvailability(
                        available=False,
                        backend="ollama",
                        base_url=url,
                        model_id=chosen,
                        reason=(
                            f"Insufficient free GPU VRAM ({free_vram} MB < {model_req} MB required for {chosen}). "
                            f"{resident.get('reason') or 'Model is not already fully resident on GPU.'}"
                        ),
                        gpu_vram_free_mb=free_vram,
                    )
            meta = next((m for m in models if m.get("name") == chosen), {})
            return VisionAvailability(
                available=True,
                backend="ollama",
                base_url=url,
                model_id=chosen,
                model_version=str(meta.get("digest") or "")[:16] or None,
                reason=f"Ollama local vision model '{chosen}' ready.",
                gpu_vram_free_mb=free_vram,
            )
        return VisionAvailability(
            available=False,
            backend="ollama",
            base_url=url,
            reason=f"Ollama is running at {url}, but none of {RECOMMENDED_VISION_MODELS} are installed (found: {names}).",
            gpu_vram_free_mb=free_vram,
        )
    except Exception:
        pass

    # 2. Try OpenAI-compatible /v1/models (e.g., llama-server / llama.cpp)
    try:
        oai = _http_json(f"{url}/v1/models", timeout=2.5)
        data = oai.get("data") or []
        ids = [str(m.get("id") or "") for m in data if m.get("id")]
        if ids:
            chosen = pref if (pref and pref in ids) else ids[0]
            return VisionAvailability(
                available=True,
                backend="openai_compat",
                base_url=url,
                model_id=chosen,
                model_version="local",
                reason=f"Local OpenAI-compatible vision server ready at {url} ({chosen}).",
                gpu_vram_free_mb=free_vram,
            )
    except Exception:
        pass

    return VisionAvailability(
        available=False,
        backend="none",
        base_url=url,
        reason=f"No local vision-language server reachable at {url}. Start Ollama or llama-server with a Qwen3.5/Qwen3-VL model.",
        gpu_vram_free_mb=free_vram,
    )


def unload_vision_model(*, base_url: str | None = None, model_id: str | None = None) -> bool:
    """Offload only studio-owned Ollama vision models. Unrelated models stay loaded."""
    url = _vision_base_url(base_url)
    target = _preferred_model(model_id)
    if target is not None:
        targets = [target]
    else:
        targets = studio_owned_vision_models()
        if not targets:
            return True

    ok = True
    for t in targets:
        try:
            _http_json(
                f"{url}/api/chat",
                payload={"model": t, "messages": [], "keep_alive": 0},
                timeout=5.0,
            )
        except Exception:
            ok = False
        else:
            with _OWNED_LOCK:
                _OWNED_MODELS.discard(t)
    return ok


def verify_ollama_gpu_placement(*, base_url: str | None = None, model_id: str) -> dict[str, Any]:
    """Require effectively-full GPU residency. Partial CPU offload is a separate explicit mode."""
    url = _vision_base_url(base_url)
    ps = _http_json(f"{url}/api/ps", timeout=3.0)
    models = ps.get("models") or []
    entry = next((m for m in models if str(m.get("name") or "") == model_id), None)
    if entry is None:
        return {"verified": False, "gpu_fraction": 0.0, "partial_cpu_offload": False, "reason": f"Model {model_id} not found in Ollama /api/ps."}
    total_size = int(entry.get("size") or 0)
    vram_size = int(entry.get("size_vram") or 0)
    if total_size <= 0 or vram_size <= 0:
        return {"verified": False, "gpu_fraction": 0.0, "partial_cpu_offload": False, "reason": f"Model {model_id} has no measured GPU residency (size={total_size}, size_vram={vram_size})."}
    frac = vram_size / total_size
    if frac >= FULL_GPU_RESIDENCY:
        return {
            "verified": True,
            "gpu_fraction": round(frac, 4),
            "partial_cpu_offload": False,
            "size_vram": vram_size,
            "size_total": total_size,
        }
    if _allow_partial_cpu_offload() and frac >= PARTIAL_OFFLOAD_FLOOR:
        return {
            "verified": True,
            "gpu_fraction": round(frac, 4),
            "partial_cpu_offload": True,
            "size_vram": vram_size,
            "size_total": total_size,
            "reason": f"Advanced mode permits partial CPU offload ({frac * 100:.1f}% on GPU).",
        }
    return {
        "verified": False,
        "gpu_fraction": round(frac, 4),
        "partial_cpu_offload": False,
        "size_vram": vram_size,
        "size_total": total_size,
        "reason": (
            f"Model {model_id} is only {frac * 100:.1f}% resident in GPU VRAM. "
            f"Production mode requires at least {FULL_GPU_RESIDENCY * 100:.0f}%."
        ),
    }


def prepare_gpu_for_vision(
    *,
    comfy_url: str = "http://127.0.0.1:8188",
    vision_url: str | None = None,
    preferred_model: str | None = None,
) -> dict[str, Any]:
    """Safely release idle ComfyUI VRAM before running local vision inference."""
    from studio.comfy_client import free_comfy_vram

    comfy_res = free_comfy_vram(comfy_url)
    vram_after = _query_free_vram_mb()
    return {
        "comfy_release": comfy_res,
        "free_vram_mb": vram_after,
        "required_vram_mb": required_vram_for_model(_preferred_model(preferred_model)),
    }


def prepare_gpu_for_comfy(*, vision_url: str | None = None, model_id: str | None = None) -> dict[str, Any]:
    """Offload studio-owned vision models and report measured VRAM released before the next workload."""
    before = _query_free_vram_mb()
    unloaded = unload_vision_model(base_url=vision_url, model_id=model_id)
    after = _query_free_vram_mb()
    released = (after - before) if (before is not None and after is not None) else None
    return {
        "vision_unloaded": unloaded,
        "free_vram_mb_before": before,
        "free_vram_mb_after": after,
        "vram_released_mb": released,
        "free_vram_mb": after,
    }


def bound_image_budget(
    image_paths: list[Path],
    *,
    max_images: int = MAX_IMAGES_PER_CALL,
    num_ctx: int = 4096,
    reserve_text_tokens: int = 1600,
) -> tuple[list[Path], list[Path]]:
    """Bound image count to fit both `max_images` and the multimodal context window token budget."""
    budget_by_ctx = max(1, (int(num_ctx) - int(reserve_text_tokens)) // IMAGE_TOKEN_ESTIMATE)
    limit = max(1, min(int(max_images), budget_by_ctx))
    valid = [Path(p) for p in image_paths]
    return valid[:limit], valid[limit:]


def _encode_image_b64(path: Path, max_dim: int = 1024) -> str:
    if not path.is_file():
        raise FileNotFoundError(f"Vision input image not found: {path}")
    if path.suffix.lower() not in SUPPORTED_IMAGE_SUFFIXES:
        raise ValueError(f"Unsupported image format '{path.suffix}' for {path}")
    with Image.open(path) as im:
        rgb = im.convert("RGB")
        if max(rgb.size) > max_dim:
            rgb.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
        import io

        buf = io.BytesIO()
        rgb.save(buf, format="PNG")
        return base64.b64encode(buf.getvalue()).decode("ascii")


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    text = raw_text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        obj = json.loads(text[start : end + 1])
        if isinstance(obj, dict):
            return obj
    raise ValueError("Vision model response did not contain a valid JSON object.")


def vision_cache_key(
    *,
    geometry_sha256: str,
    reference_sha256s: list[str],
    render_config_sha256: str,
    requirements_sha256: str,
    model_id: str,
    model_settings: dict[str, Any],
    model_digest: str | None = None,
    image_sha256s: list[str] | None = None,
) -> str:
    payload = {
        "geometry_sha256": geometry_sha256,
        "reference_sha256s": list(reference_sha256s),
        "image_sha256s": list(image_sha256s or []),
        "render_config_sha256": render_config_sha256,
        "requirements_sha256": requirements_sha256,
        "model_id": model_id,
        "model_digest": model_digest or "",
        "model_settings": model_settings,
        "prompt_version": VISION_PROMPT_VERSION,
        "schema_version": VISION_SCHEMA_VERSION,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:20]


def invoke_vision_json(
    prompt_text: str,
    image_paths: list[Path],
    *,
    system_prompt: str = "",
    base_url: str | None = None,
    model: str | None = None,
    num_ctx: int = 4096,
    temperature: float = 0.1,
    timeout_s: float = 90.0,
    max_retries: int = 1,
    cancel_event: Any = None,
    require_gpu: bool = True,
) -> dict[str, Any]:
    """Run bounded multimodal inference against a local VLM and return validated JSON."""
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("Vision evaluation cancelled before start.")
    if not image_paths:
        raise ValueError("At least one image path is required for visual evaluation.")

    avail = discover_vision_backend(base_url=base_url, preferred_model=model, require_gpu=require_gpu)
    if not avail.available or not avail.model_id:
        raise RuntimeError(f"Local vision model unavailable: {avail.reason}")

    bounded_paths, dropped_paths = bound_image_budget(image_paths, num_ctx=num_ctx)
    encoded = [_encode_image_b64(p) for p in bounded_paths]
    last_err: Exception | None = None

    for attempt in range(max(1, max_retries + 1)):
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("Vision evaluation cancelled.")
        started = time.perf_counter()
        try:
            if avail.backend == "ollama":
                messages: list[dict[str, Any]] = []
                if system_prompt:
                    messages.append({"role": "system", "content": system_prompt})
                messages.append({"role": "user", "content": prompt_text, "images": encoded})
                resp = _http_json(
                    f"{avail.base_url}/api/chat",
                    payload={
                        "model": avail.model_id,
                        "messages": messages,
                        "stream": False,
                        "think": False,
                        "format": "json",
                        "options": {"temperature": temperature, "num_ctx": int(num_ctx)},
                    },
                    timeout=timeout_s,
                )
                raw = ((resp.get("message") or {}).get("content")) or ""
            else:
                content: list[dict[str, Any]] = [{"type": "text", "text": prompt_text}]
                for b64 in encoded:
                    content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
                messages = []
                if system_prompt:
                    messages.append({"role": "system", "content": system_prompt})
                messages.append({"role": "user", "content": content})
                resp = _http_json(
                    f"{avail.base_url}/v1/chat/completions",
                    payload={
                        "model": avail.model_id,
                        "messages": messages,
                        "temperature": temperature,
                        "max_tokens": 1200,
                    },
                    timeout=timeout_s,
                )
                choices = resp.get("choices") or []
                raw = ((choices[0].get("message") or {}).get("content")) if choices else ""

            parsed = _extract_json_object(str(raw))
            gpu_placement: dict[str, Any] | None = None
            if require_gpu and avail.backend == "ollama":
                try:
                    gpu_placement = verify_ollama_gpu_placement(base_url=avail.base_url, model_id=avail.model_id)
                except Exception as exc:
                    raise RuntimeError(f"GPU placement verification failed: {exc}") from exc
                if not gpu_placement.get("verified"):
                    raise RuntimeError(gpu_placement.get("reason") or "Ollama did not keep the vision model fully on GPU.")
                register_studio_vision_model(avail.model_id)
            return {
                "ok": True,
                "model_identity": avail.model_id,
                "model_version": avail.model_version,
                "backend": avail.backend,
                "elapsed_s": round(time.perf_counter() - started, 2),
                "attempt": attempt + 1,
                "images_sent": len(bounded_paths),
                "images_dropped": len(dropped_paths),
                "gpu_placement": gpu_placement,
                "data": parsed,
            }
        except Exception as exc:
            last_err = exc
            if cancel_event is not None and cancel_event.is_set():
                raise RuntimeError("Vision evaluation cancelled.") from exc

    raise RuntimeError(f"Vision inference failed after {max_retries + 1} attempt(s): {last_err}")
