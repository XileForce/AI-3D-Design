# Track 3C & Bambu Studio Slicing Addendum — Artistic Intelligence & Intelligent Design Studio

**Status:** Implemented & verified across automated tests (49/49), advanced CAD demos (4/4), hybrid demos (2/2), Best-of-N live GPU selection, and headless Bambu Studio `02.09.02.65` CLI slicing. Local Text-to-Image / Text-to-3D (`FLUX.2 Klein 4B FP8` + `qwen_3_4b.safetensors`) workflow & orchestrator are implemented and test-verified; live T2I inference is pending completion of the active `qwen_3_4b.safetensors` download (`flux2-vae.safetensors` complete, `flux-2-klein-4b-fp8.safetensors` at >91%). No physical print was started.

## 1. Baseline and Implementation Identifiers

- **Baseline (`main`):** `b7ee99ae6e29fcf7a1f46cdb1dcd2507fdc41dba` (Track 3B: `e0689f28fc0b1428034e98c2f47e9975a9c13477`)
- **Track 3C Implementation:** Recorded on `main` in the commit accompanying this document.

## 2. Completed Functionality

- **Repair fidelity publication gating** (`studio/repair.py`, `studio/meshops.py`): independent `design_fidelity_status` (`NO_MEANINGFUL_DAMAGE`, `MINOR_ACCEPTABLE_CHANGES`, `REVIEW_REQUIRED`, `UNACCEPTABLE_RECONSTRUCTION`, `FIDELITY_NOT_ASSESSED`), directional surface-distance metrics, feature-sensitive sampling, 128x128 PIL triangle-rasterized silhouette masks, and `archive/review/` preservation.
- **Transactional publication & live verification** (`studio/revisions.py`, `studio/manifest.py`): single `project_lock` + write-ahead journal covering directory swaps AND `project.json`/cache updates, `validation_checksum` & revision verification, and cross-project path containment.
- **Automated Bambu Studio CLI slicing** (`studio/slicer.py`, `studio/cli.py`): inherited H2D profile resolution (`0.2`/`0.4`/`0.6`/`0.8` nozzles), `-50` exit-code normalization, 3MF G-code & `slice_info.config` verification, slice caching, and slicer-aware orientation optimization.
- **Unified design intent & routing** (`studio/intent.py`, `AGENTS.md`, `.cursor/rules/workspace.mdc`, `README.md`): `DesignBrief`, `route_design`, `classify_revision`, `quick`/`standard`/`exceptional` quality modes.
- **Local Text-to-Image & Text-to-3D** (`studio/image_gen.py`, `studio/orchestrator.py`, `studio/resources.py`): `FLUX.2 Klein 4B FP8` T2I + reference editing, deterministic `assess_reference_image`, continuous `ResourceMonitor` (VRAM/GPU/RAM peaks), and end-to-end `run_text_to_3d`.
- **Advanced CAD & Hybrid demonstrations** (`components/features.py`, `projects/demos/`, `studio/hybrid.py`): 4 advanced CAD demos + 2 hybrid demos (`dragon_display_base`, `dragon_controller_stand`) with stdlib multipart 3MF export.
- **Best-of-N candidate selection** (`studio/candidates.py`): isolated candidate storage, observed-view reference silhouette fidelity, hierarchical selection, and non-destructive `publish_candidate`.
- **Upgraded local design-review web UI** (`studio/serve.py`, `studio/static/`): plain-language status, project selector, Slice & Open Bambu controls, camera presets, Ortho/Persp, Clay/Color/Wire, H2D build-plate grid, candidate switcher, and generation drawer.

## 3. Remaining Track 3B Fixes

- `UNACCEPTABLE_RECONSTRUCTION` blocks publication even if watertight; `REVIEW_REQUIRED` (`REPAIR_SUCCESS_WITH_DETAIL_LOSS`) moves to `archive/review/` rather than silently overwriting `exports/`.
- Directional distances (`orig_to_rep_*` and `rep_to_orig_*`), 128x128 shared-framing silhouette masks, and physical-size-aware tolerances replace coarse 24x24 occupancy grids and universal floors.
- `publish_staging` now backs up and restores `project.json` inside the same write-ahead journal as `exports/`, `reports/`, and `previews/`.

## 4. Design-Routing Architecture (`studio/intent.py`)

Routes requests from intent, functional/artistic cues, references, and existing project files:
- `parametric_cad` (`build123d`): functional parts, mounts, brackets, enclosures, threads, and functional reference images.
- `generative_image_to_3d` (`trellis2` provisional default, `pixal3d` supported): organic figurines/creatures with reference images.
- `generative_text_to_3d` (`flux2_klein+trellis2`): organic sculptures from text descriptions.
- `hybrid` (`trellis2+build123d`): organic artwork paired with exact CAD functional interfaces.
- `mesh_modification` (`meshops`): deterministic resize/reorient/repair without rerunning neural inference.

## 5. Local Image-Model Selection & Asset Status

- **Selected model:** **FLUX.2 Klein 4B FP8** (`Apache-2.0` / ComfyUI 0.49.0 native `image_flux2_klein_text_to_image.json` & `image_flux2_klein_image_edit_4b_distilled.json`), 4-step distilled sampling (`CFG=1.0`), supporting both T2I and `ReferenceLatent` image editing on 16 GB VRAM.
- **Assets (`C:\Users\rdagu\AppData\Local\Comfy-Desktop\ComfyUI-Shared\models\`):**
  - `vae/flux2-vae.safetensors` (`336,213,556` bytes): **Complete**.
  - `diffusion_models/flux-2-klein-4b-fp8.safetensors` (`2.78 GB` / `2,986 MB`): **Downloading (>91% complete in background)**.
  - `text_encoders/qwen_3_4b.safetensors` (`8.04 GB`): **Queued after UNET in `curl.exe`**.

## 6 & 7. Text-to-Image & Text-to-3D Inference Evidence

- **Implemented & Automated-test verified:** `build_t2i_prompt`, `build_image_edit_prompt`, `build_reconstruction_prompt`, `assess_reference_image`, and `run_text_to_3d` pass unit tests in `tests/test_track3c.py`.
- **Live GPU verified:** **Pending** completion of `flux-2-klein-4b-fp8.safetensors` + `qwen_3_4b.safetensors` download. Once complete, run:
  ```powershell
  .\.venv\Scripts\python.exe -m studio.cli generate medieval-dragon --prompt "a highly detailed medieval dragon sculpture" --height-mm 180
  ```

## 8. Advanced CAD Demonstration Results (`--quality final`)

| Demo Project | Readiness | Highlights |
| --- | --- | --- |
| `projects/demos/xbox_controller_stand` | `VALIDATED_WITH_WARNINGS` | Ergonomic cradle, twin palm hooks, cable slot; **slice-verified** (`545` layers, `2h 47m 39s`, `118.09 g`) |
| `projects/demos/vented_enclosure` | `VALIDATED_WITH_WARNINGS` | Hexagonal lid vents, 4 PCB standoffs, `0.25 mm` lip clearance, zero interference |
| `projects/demos/sliding_dovetail_clamp` | `VALIDATED_WITH_WARNINGS` | Dovetail rail + sliding carriage with `0.25 mm` per-side clearance, zero interference |
| `projects/demos/twisted_ribbed_vase` | `VALIDATED_WITH_WARNINGS` | Revolved `2.8 mm` vessel wall + 12 swept architectural ribs |

## 9 & 10. Best-of-N & Reference-Fidelity Results (Live GPU Test E)

Run on `benchmarks/references/10_creature_render.png` (`180 mm`, `balanced`, `projects/best-of-n-creature`):
- `trellis2` seed 1: `VALIDATION_FAILED` (`UNACCEPTABLE_RECONSTRUCTION`, `ref_iou=0.6438`, `peak_vram=8813 MB`) — **Rejected by hard gate**.
- `trellis2` seed 2: `GEOMETRY_VALIDATED` (`NO_MEANINGFUL_DAMAGE`, `ref_iou=0.6839`, `peak_vram=8597 MB`) — **Ranked #2**.
- `pixal3d` seed 1: `GEOMETRY_VALIDATED` (`NO_MEANINGFUL_DAMAGE`, `ref_iou=0.7771`, `peak_vram=8632 MB`) — **Selected Winner (#1)**.
- **Sliced winner:** `900` layers, `6h 15m 11s`, `306.51 g` (`Bambu Studio 02.09.02.65`).
- Reference fidelity compares observed front-view silhouette IoU (`kind="observed_view_only"`) and never claims unseen rear ground truth.

## 11. Hybrid Manufacturing Demonstrations

- **`projects/demos/dragon_display_base` (Test F & Test G):** `VALIDATED_WITH_WARNINGS`, STEP + STL + multipart 3MF (`dragon_display_base.3mf`). Revised base radius `68 mm -> 84 mm` (`20261215T073509-dragon_d-d8a77040`) with **zero neural inference**. **Slice-verified:** `700` layers, `4h 12m 0s`, `232.46 g`.
- **`projects/demos/dragon_controller_stand`:** `VALIDATED_WITH_WARNINGS`, functional controller cradle + rear creature accent (`dragon_controller_stand.3mf`).

## 12. User Interface

- Implemented in `studio/serve.py` and `studio/static/{index.html,viewer.css,viewer.js}` (`http://127.0.0.1:8765/`): project selector, plain-language status badges, Estimate Print (Slice), Open in Bambu Studio, camera presets, Ortho/Persp, Clay/Color/Wire, H2D `325x320 mm` plate grid, candidate switcher, and generation drawer. Verified via automated HTTP API tests in `tests/test_track3c.py`.

## 13, 14 & 15. Runtime, Resource Peaks & Model Benchmark Results

- **Root cause of Track 3B `-50` (`4294967246`) CLI slicer error:** Missing `--load-settings` and `--arrange 1` caused centered STLs to fall outside the printable bed (`outside=true`). With resolved inherited H2D presets (`studio/slicer.py`), Bambu Studio `02.09.02.65` slices headlessly with `rc=0` and verified `Metadata/plate_1.gcode` + `Metadata/slice_info.config`.
- **Headless CLI Slicing Evidence (`Bambu Studio 02.09.02.65`, H2D `0.4 mm` nozzle, PLA):**
  - `rounded_tray` (CAD): `160` layers, `1h 10m 18s`, `57.63 g` (`19.02 m`), `1.76 s`
  - `grip_pull` (dual-material CAD): `60` layers, `20m 25s`, `12.89 g` (`4.25 m`), `1.08 s`
  - `pixal3d-figurine-180`: `900` layers, `3h 39m 39s`, `170.17 g` (`56.15 m`), `10.65 s`
  - `trellis2-figurine-180`: `901` layers, `3h 54m 39s`, `145.17 g` (`47.90 m`), `10.35 s`
  - `xbox_controller_stand`: `545` layers, `2h 47m 39s`, `118.09 g`
  - `dragon_display_base` (hybrid): `700` layers, `4h 12m 0s`, `232.46 g`
  - `best-of-n-creature` (winner): `900` layers, `6h 15m 11s`, `306.51 g`
- **Continuous `ResourceMonitor` peaks (RTX 5080 16 GB):**
  - `s2_trellis2_balanced_09_figurine_render_seed1`: `21.51 s`, `GEOMETRY_VALIDATED`, peak VRAM `9,705 MB`, peak RAM `22.19 GB`.
  - `s2_trellis2_balanced_11_bust_render_seed1`: `22.25 s`, `GEOMETRY_VALIDATED`, peak VRAM `9,727 MB`, peak RAM `23.18 GB`.
  - `best-of-n-creature` (3 candidates): `8,597 - 8,813 MB` peak VRAM, `13.9 - 14.3 s` ComfyUI execution per candidate.

## 16. Regression Test Results

- **`pytest -q` (`test_foundation.py`, `test_samples.py`, `test_track3.py`, `test_track3b.py`, `test_track3c.py`):** **49 passed in 50.16 s** (0 failed, 0 skipped).

## 17. Bambu Studio Verification

- Both headless CLI slicing (`studio/slicer.py`) and interactive GUI slicing are verified on Bambu Studio `02.09.02.65` with zero fatal errors. Physically tested: **Not yet** (no print job sent).

## 18. Licensing & Dependencies

- No new Python packages were added to `requirements.txt` (all new features use existing `.venv` packages + Python stdlib). `FLUX.2 Klein 4B FP8` is Apache-2.0 (`black-forest-labs/FLUX.2-klein-4b-fp8`).

## 19. Outstanding Limitations

- Live FLUX.2 Klein 4B T2I / Text-to-3D execution awaits completion of the active `qwen_3_4b.safetensors` download.
- Physical print fit and strength remain unverified until test-printed on the H2D.

## 20. Simple Everyday Usage

```powershell
# Parametric CAD or Generative Image-to-3D / Text-to-3D
.\.venv\Scripts\python.exe -m studio.cli generate my-dragon --prompt "a detailed medieval dragon statue" --height-mm 180
.\.venv\Scripts\python.exe -m studio.cli slice my-dragon --supports
.\.venv\Scripts\python.exe -m studio.cli view my-dragon
.\.venv\Scripts\python.exe -m studio.cli open my-dragon
```
