# Track 6 — Live Workstation Validation & Production Integration

## 0. Summary & Honest Status

Track 6 executed live hardware validation on the RTX 5080 workstation on `main` (baseline `5e16c6b4523fb36a33257f77d94f5ae0e4213ffb`).

| Area | Status | Evidence / Outcome |
| --- | --- | --- |
| Phase A — Workstation Preflight | **Verified** | Windows 11, RTX 5080 (`16,303 MiB` VRAM, driver `621.47`), `34.27 GB` RAM, `257.64 GB` free disk, ComfyUI `0.49.0` (`PyTorch 2.12.1+cu130`), Bambu Studio `02.09.02.65`. |
| Phase B1 — Ollama + `qwen3.5:9b` | **Live GPU Verified** | Ollama `0.40.22` installed; `qwen3.5:9b` (`digest: 56671c2ab9385f9c`, `6.6 GB`) running `100%` on GPU (`gpu_fraction=1.0`, `size_vram == size_total == 5606337412`). Single-image `6.16s`, multi-image `3.21s` after `"think": False` fix. |
| Phase B2 — Pixal3D Multi-View Asset | **Live GPU Verified** | `pixal3d_multiview_int8_convrot.safetensors` (`5.20 GiB`) installed in `ComfyUI-Shared/models/diffusion_models/`; `/object_info/Pixal3DMultiViewConditioning` verified. |
| Phase C/D/E — Native Multi-View & Reference Generation | **Live GPU Verified** | `studio/multiview.py` + `studio/orchestrator.py` wired with `ImageCropToMask`, `RemeshMesh(sign_mode="solid")`, `DecimateMesh`, `MeshSmoothNormals`, `Trellis2UpsampleStage` (`final`), and adaptive 2-view fallback when `avail_ram < 12 GB`. Live `mv-smoke`: 2-view `22.44s` (`14,607 MB` VRAM, `29.14 GB` RAM); 4-view `33.36s` (`GEOMETRY_VALIDATED`, `14,998 MB` VRAM, `31.91 GB` RAM, `2.3 GB` swap). |
| Phase F — 24-Case Visual Critic Benchmark | **Evaluated (Below Threshold)** | `qwen3.5:9b` scored `major_defect_recall = 0.0833` (`1/12` TP, `11` FN) and `false_positive_rate = 0.25` (`3/12` FP, `9` TN) in `158.76s` (`evaluation_coverage = 1.0`, `0` abstentions). Fails `min_recall = 0.80` / `max_fpr = 0.10`; `review_required` gate retained. |
| Phase G — Camaro 180 mm Controlled Comparison | **Live GPU Verified** | Single-view `trellis2` (`IoU=0.8473`, `aspect=0.9408`, `1` comp), single-view `pixal3d` (`IoU=0.7541`, `aspect=0.9375`, `3` comps), 2-view `pixal3d_multiview` (`IoU=0.7144`, `aspect=0.8664`, `4` comps). All `VALIDATED_WITH_WARNINGS` and `NO_MEANINGFUL_DAMAGE`. |
| Phase I — H2D & AMS 2 Pro Telemetry | **Blocked (Not Configured)** | `%APPDATA%\AI-3D-Design\printer_credentials.json` is not configured (`cred_exists=False`). Connection checks remain `connection_verified=False` without weakening security or fabricating telemetry. |
| Phase K — Functional CAD Geometric Enforcement | **Implemented & Test-Verified** | `studio/manufacturing.py::verify_design_features` replaced substring source matching with AST call checks + BRep geometry checks (`is_valid`, `volume > 0`, cylindrical/diagonal brace faces, `check_functional_requirements`). |
| Phase L — Manufacturing Optimization Benchmarks | **Slicer Verified** | `samples/mounting_bracket` (`strength`): `0.2 mm`, `4` walls, `20% gyroid` -> `34m 19s`, `24.34 g`, `225` layers; `demos/twisted_ribbed_vase` (`visual_quality`): `0.12 mm`, `2` walls, `8% adaptive_cubic` -> `7h 26m 48s`, `105.87 g`, `1124` layers; `demos/vented_enclosure` (`precision`): `0.16 mm`, `3` walls, `15% gyroid` -> `3h 46m 47s`, `81.98 g`, `212` layers. |
| Phase M — Dual-Nozzle CLI Control | **Blocked (Upstream Crash)** | `slice_artifact(projects/samples/swivel_clevis, materials=['pla', 'pla'])` crashed Bambu Studio `02.09.02.65` CLI with exit code `-1073741819` (`0xC0000005`) on semicolon-separated `--load-filaments`. Honest manual Bambu Studio preparation fallback retained. |
| Phase N — WebViewer Live Verification | **Verified (With Noted UI Bugs)** | `http://127.0.0.1:8765/` (`/api/health`, `/api/projects`, `/api/state`), `track6-camaro-bench` candidate Three.js r160 preview, and H2D hardware UI verified in live browser. Noted UI bugs: initial `#status` stuck on `"Connecting to studio..."` for draft projects without published geometry, `GET /stamp.txt` 404 polling, and sidebar `Approve` button clipping. |

## 1. Key Fixes Implemented

1. **Ollama Vision Latency & Confidence Parsing (`studio/vision.py`, `studio/critic.py`)**
   - Added `"think": False` to Ollama `/api/chat` requests, reducing `qwen3.5:9b` single-image latency from `163.7s` to `3.84s–6.16s` and multi-image latency to `3.21s–4.74s`.
   - Bumped `VISION_PROMPT_VERSION = "track6-critic-v3"`, added `_parse_confidence()` for string labels (`"high"` -> `0.85`, `"medium"` -> `0.65`, `"low"` -> `0.35`), and clarified neutral-clay shading instructions.
2. **ComfyUI GPU Handoff & Windows Socket Resilience (`studio/comfy_client.py`)**
   - Updated `handoff_smoke_prompt()` to `EmptyImage` -> `PreviewImage` (resolving HTTP `400` on `SaveImage`).
   - Added retry handling for transient Windows socket errors (`10055` / `10048`) in `upload_image()`.
3. **Native Pixal3D Multi-View & Reference Pipeline (`studio/generate.py`, `studio/multiview.py`, `studio/orchestrator.py`)**
   - Registered `"Pixal3DMultiViewConditioning"` in `LOCAL_NODES`.
   - Built `build_multiview_geometry_prompt()` with `RemoveBackground` + `ImageCropToMask`, `CFGOverride` + `RescaleCFG` + `ModelSamplingSD3`, `Trellis2UpsampleStage` (`final`), and `RemeshMesh(sign_mode="solid")` + `DecimateMesh` + `MeshSmoothNormals`.
   - Added `generate_multiview_references()` (`master_then_edit` and `turnaround_sheet`) and `generate_multiview_mesh()`, wired into `exceptional` mode with adaptive 2-view fallback when available system RAM is under `12 GB`.
4. **Geometric CAD Feature Enforcement (`studio/manufacturing.py`)**
   - Upgraded `verify_design_features()` to check AST function calls (rejecting import-only/comment-only matches) together with actual BRep `build123d` solid validity, positive volume, face geometry, and `check_functional_requirements()`.
5. **Benchmark Harness Fix (`benchmarks/workstation_validation.py`)**
   - Fixed anti-leakage check so intended feature names are allowed while ground-truth secret defect strings remain blocked.

## 2. Live Benchmark Measurements

### GPU Handoff & Vision Residency (`benchmarks/workstation_results.json`)
- `phase2_environment`: `passed` (`0.71s`)
- `phase2_vision_inference`: `passed` (`27.26s`, `peak_vram_used_mb=13982`, `peak_system_ram_used_mb=18226`, `gpu_fraction=1.0`)
- `phase2_gpu_handoff`: `passed` (`10.94s`, `vram_released_mb=6565`, `free_vram_mb_before=6865`, `free_vram_mb_after=13430`, ComfyUI prompt `fd7b6734-6abb-4a91-9d7f-64c32a0c4623`)

### 24-Case Visual Critic (`phase3_vision_accuracy`)
- `total=24`, `construction_failed=0`, `abstentions=0`, `evaluation_coverage=1.0`
- `TP=1`, `FP=3`, `TN=9`, `FN=11`
- `major_defect_recall=0.0833`, `false_positive_rate=0.25`, `localization_accuracy=1.0`
- `elapsed_s=158.76`, `vram_used_mb=9218`, `system_ram_used_mb=24170`
- Status: **`failed`** against thresholds (`min_recall=0.80`, `max_false_positive_rate=0.10`). Automated visual critic remains advisory with `review_required` preserved.

### 1967 Camaro 180 mm Comparison (`benchmarks/track6_camaro_comparison.json`)
- `pixal3d_multiview` (2-view `master_then_edit`): `VALIDATED_WITH_WARNINGS`, `NO_MEANINGFUL_DAMAGE`, `IoU=0.7144`, `aspect=0.8664`, `4` comps, `174.05 x 180.00 x 77.10 mm`, `9655 MB` VRAM, `16.97 GB` RAM.
- `trellis2` (single-view): `VALIDATED_WITH_WARNINGS`, `NO_MEANINGFUL_DAMAGE`, `IoU=0.8473`, `aspect=0.9408`, `1` comp, `139.90 x 180.00 x 94.09 mm`, `9517 MB` VRAM, `11.8 GB` RAM.
- `pixal3d` (single-view): `VALIDATED_WITH_WARNINGS`, `NO_MEANINGFUL_DAMAGE`, `IoU=0.7541`, `aspect=0.9375`, `3` comps, `109.72 x 180.00 x 87.83 mm`, `10223 MB` VRAM, `19.45 GB` RAM.

### Regression Suite
- `.\.venv\Scripts\python.exe -m pytest -q`: **151 passed, 2 skipped in 125.07s** (0 failures; 2 expected skips for optional local fixtures).
