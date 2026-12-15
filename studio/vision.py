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
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from PIL import Image

VISION_PROMPT_VERSION = "track5-critic-v1"
VISION_SCHEMA_VERSION = "1.0"

RECOMMENDED_VISION_MODELS = (
    "qwen3.5:9b",
    "qwen3-vl:8b-instruct",
    "qwen3.5:4b",
    "qwen3-vl:4b-instruct",
    "qwen3-vl:8b",
    "qwen3-vl:4b",
)

SUPPORTED_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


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
    return (base_url or os.environ.get("STUDIO_VISION_URL") or "http://127.0.0.1:11434").rstrip("/")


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
    min_vram_mb: int = 2048,
    require_gpu: bool = True,
) -> VisionAvailability:
    """Discover a local multimodal VLM runtime (Ollama or llama.cpp OpenAI-compatible server)."""
    url = _vision_base_url(base_url)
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
    if require_gpu and free_vram is not None and free_vram < min_vram_mb:
        return VisionAvailability(
            available=False,
            backend="none",
            base_url=url,
            reason=f"Insufficient free GPU VRAM ({free_vram} MB < {min_vram_mb} MB required); unload 3D/image models first.",
            gpu_vram_free_mb=free_vram,
        )

    # 1. Try Ollama /api/tags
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
            meta = next((m for m in models if m.get("name") == chosen), {})
            return VisionAvailability(
                available=True,
                backend="ollama",
                base_url=url,
                model_id=chosen,
                model_version=str(meta.get("digest") or "")[:12] or None,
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
    """Explicitly offload a loaded Ollama vision model from GPU VRAM."""
    url = _vision_base_url(base_url)
    target = _preferred_model(model_id) or RECOMMENDED_VISION_MODELS[0]
    try:
        _http_json(
            f"{url}/api/chat",
            payload={"model": target, "messages": [], "keep_alive": 0},
            timeout=5.0,
        )
        return True
    except Exception:
        return False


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
) -> str:
    payload = {
        "geometry_sha256": geometry_sha256,
        "reference_sha256s": sorted(reference_sha256s),
        "render_config_sha256": render_config_sha256,
        "requirements_sha256": requirements_sha256,
        "model_id": model_id,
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

    encoded = [_encode_image_b64(p) for p in image_paths]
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
            return {
                "ok": True,
                "model_identity": avail.model_id,
                "model_version": avail.model_version,
                "backend": avail.backend,
                "elapsed_s": round(time.perf_counter() - started, 2),
                "attempt": attempt + 1,
                "data": parsed,
            }
        except Exception as exc:
            last_err = exc
            if cancel_event is not None and cancel_event.is_set():
                raise RuntimeError("Vision evaluation cancelled.") from exc

    raise RuntimeError(f"Vision inference failed after {max_retries + 1} attempt(s): {last_err}")
