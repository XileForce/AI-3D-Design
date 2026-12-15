# Track 3B — Mesh Reconstruction & Generative Breakthrough

**Status:** Complete (both Pixal3D and TRELLIS.2 are live-GPU verified, manufacturing-geometry validated at 180 mm on the RTX 5080, and interactively slice-verified in Bambu Studio; no physical print was started).

## 1. Baseline and Implementation Identifiers

- **Baseline (`main`):** `b267448b05ea799a8f3eef20ca37e78a3080b01a` (Track 3: `91360b2f6a985c48e90e9123833cc4275576acb2`)
- **Track 3B Implementation:** Recorded on `main` in the commit accompanying this document.

## 2. Root Cause of Original Mesh Fragmentation

- **Preserved fixture:** `projects/benchmark-figurine/archive/fixtures/original_pixal3d_failed.glb` (`10,969,252` bytes, SHA-256 `578e15d9f0ba9d000aa2d9cb2c36f3ce72ad724f180cd4c4d4b24328bca2755d`, ComfyUI prompt `10cf7d6c-d95e-47f6-b647-0f8c8c449c17`).
- **Primary causes (verified by inspection):**
  1. **Raw neural O-Voxel / Flexible Dual Grid output:** `VaeDecodeShapeTrellis` produced `280,848` vertices and `632,974` triangles with **81,095 non-manifold edges** (edge incidence histogram: `{1: 4171, 2: 821144, 3: 71917, 4: 9178}`) and double shells, not UV-seam splitting (`has_uv=False`).
  2. **Bypassed native ComfyUI post-processing:** `studio/generate.py` omitted the official ComfyUI 0.49.0 geometry pipeline (`RemeshMesh(sign_mode="solid")` -> `DecimateMesh` -> `MeshSmoothNormals`), as well as `CFGOverride`, `RescaleCFG`, and `MoGe` FOV estimation.
  3. **Misleading component metric & slow cleanup:** `trimesh.face_adjacency` skips edges shared by `!= 2` faces, splitting 3 vertex-connected shells (45 total including 42 isolated single-vertex points) into `17,822` face-adjacency components. `trimesh.repair.fix_normals()` then spent `41.714 s` out of `44.091 s` traversing that non-manifold graph.

## 3. Official vs Custom Workflow Comparison

Tested on `benchmarks/references/01_figurine.png` (Pixal3D, seed 1, 80 mm):

| Stage / Config | Triangles | Vertices | Face Comp. | Vertex Shells | Open Edges | Non-Manifold Edges | Watertight |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **Config A (Raw custom, `original.glb`)** | 632,974 | 280,848 | 17,822 | 45 | 4,171 | 81,095 | False |
| **Config B — Raw decoded (`_raw`)** | 454,630 | 227,268 | 992 | 3 | 3,060 | 3,050 | False |
| **Config B — Post-Remesh (`_remeshed`)** | 457,284 | 228,648 | 3 | 3 | 0 | 0 | True |
| **Config B — Post-Decimate + Smooth** | 299,990 | 150,001 | 3 | 3 | 0 | 0 | True |

Result: Native `RemeshMesh(sign_mode="solid")` + `DecimateMesh` + `MeshSmoothNormals` ran in `1,693 ms` on the RTX 5080 and produced a clean watertight manifold (`REPAIR_NOT_REQUIRED`).

## 4. Vertex-Welding Experiment Results

Measured on `original_pixal3d_failed.glb` (`632,974` triangles):

| Strategy | Runtime (s) | Vertices | Face Comp. | Top-1 Area Share | Open Edges | Non-Manifold | Watertight |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1. Existing (`process=False`) | 0.0783 | 280,848 | 17,822 | 0.2004 | 4,171 | 81,095 | False |
| 2. Standard (`process=True`) | 0.2045 | 280,806 | 17,822 | 0.2004 | 4,171 | 81,095 | False |
| 3. Weld independent of UV | 0.1626 | 280,806 | 17,822 | 0.2004 | 4,171 | 81,095 | False |
| 4. Weld independent of normals | 0.1772 | 280,806 | 17,822 | 0.2004 | 4,171 | 81,095 | False |
| 5. Combined geom-only (`d=5`) | 0.1189 | 280,806 | 17,822 | 0.2004 | 4,171 | 81,095 | False |
| 6. Scale-aware geom-only (`d=5`) | 0.1170 | 280,806 | 17,822 | 0.2004 | 4,171 | 81,095 | False |

## 5. Native Mesh-Processing Configuration

Implemented in `studio/generate.py` using ComfyUI 0.49.0 `COMFY_DYNAMICCOMBO_V3` flattened inputs:
- `CFGOverride` + `RescaleCFG` (structure: `start_percent=0.667, multiplier=0.7`; shape: `start_percent=0.769, multiplier=0.5`)
- `LoadMoGeModel` (`moge_2_vitl_normal_fp16.safetensors`) + `MoGeInference` + `MoGeGeometryToFOV` for Pixal3D `balanced` / `final`
- `RemeshMesh`: `sign_mode="solid"`, `sign_mode.fill=20.0`, `sign_mode.qef=False`, `band=1.0`, `smooth_iters=4`, `drop_small_components=0.01`
- `DecimateMesh`: `placement_mode="midpoint"` (`150k` / `300k` / `500k` faces)
- `MeshSmoothNormals`: `crease_angle=180.0`

## 6. Selected Reconstruction Fallback

- **Backend:** Pure-Python / PyVista volumetric voxel closing + `scipy.ndimage.binary_fill_holes` + `gaussian_filter(sigma=0.65)` + `pyvista.ImageData.contour([0.5])` marching cubes in `studio/repair.py` (`_voxel_reconstruct`).
- **Why:** Zero new dependencies, completely offline, nozzle- and extent-scaled pitch (`max(nozzle_mm * 0.45, max_ext / 200)` capped at `14M` voxels).

## 7. Pixal3D Inference Evidence

- **Test B (`pixal3d-figurine-180`):** Reference `benchmarks/references/09_figurine_render.png`, `balanced`, `180 mm`, seed 1.
- **Prompt ID:** `39e5d24f-b540-4133-9d47-d7b84d78a308` (server `12,686 ms`, total `24.96 s`).
- **Result:** `VALIDATED_WITH_WARNINGS` (`REPAIR_NOT_REQUIRED`), `299,882` triangles, `1` component, `watertight=True`, `nonmanifold_edges=0`, `112.11 x 170.57 x 180.00 mm`, `583,725.89 mm^3` (overhang warning: `23.5%` > 45 deg).
- **Artifact:** `projects/pixal3d-figurine-180/exports/stl/mesh.stl` | Contact sheet: `projects/pixal3d-figurine-180/previews/contact_sheet.png`

## 8. TRELLIS.2 Inference Evidence

- **Test C (`trellis2-figurine-180`):** Reference `benchmarks/references/09_figurine_render.png`, `balanced`, `180 mm`, seed 1.
- **Prompt ID:** `9da1fd1b-6ac8-425b-89c3-1ffc289d0236` (server `11,723 ms`, total `23.82 s`).
- **Result:** `GEOMETRY_VALIDATED` (`RECONSTRUCTION_SUCCESS`), `144,548` triangles, `1` component, `watertight=True`, `nonmanifold_edges=0`, `99.00 x 99.00 x 180.30 mm`, `468,549.32 mm^3`, overhangs `3.4%`.
- **Test D (`trellis2-max-test`, Maximum Geometry `final`):** `Trellis2UpsampleStage(1536)` + `RemeshMesh(768)` succeeded without OOM (`52,593 ms` server, `64.93 s` total, `GEOMETRY_VALIDATED`).
- **Artifacts:** `projects/trellis2-figurine-180/exports/stl/mesh.stl`, `projects/trellis2-max-test/exports/stl/mesh.stl` | Contact sheet: `projects/trellis2-figurine-180/previews/contact_sheet.png`

## 9. Repair Outcomes

- **Test A (Original Pixal3D GLB fixture at 80 mm):** Repaired in `5.50 s` (down from `44.09 s` failure) via `_voxel_reconstruct(pitch=0.4491 mm)` -> `REPAIR_SUCCESS_WITH_DETAIL_LOSS`, `VALIDATED_WITH_WARNINGS`, `115,512` triangles, `watertight=True`, `nonmanifold_edges=0`, `7,406.88 mm^3`.
- **Native-remeshed Pixal3D & TRELLIS.2 outputs:** Almost all achieved `REPAIR_NOT_REQUIRED` directly from ComfyUI `RemeshMesh(solid)`.

## 10. Geometry Preservation Metrics

- Implemented `evaluate_fidelity` in `studio/repair.py`: deterministic surface sampling, bidirectional surface distance (`median_mm`, `p95_mm`, `hausdorff_p99_mm`), `area_ratio` (floor `0.55`, warning `< 0.70`), `bbox_max_delta_pct` (`<= 15%`), `centroid_shift_mm`, and 3-view `silhouette_iou` (`>= 0.50`).
- **Test A fixture fidelity:** `median_mm=0.2117`, `p95_mm=0.6548`, `hausdorff_p99_mm=2.6399`, `area_ratio=1.1206`, `bbox_max_delta_pct=2.43%`, `silhouette_iou=0.714`.

## 11. Bambu Studio Import and Slicing Evidence

- **CLI probe:** `"C:\Program Files\Bambu Studio\bambu-studio.exe" --slice 0 --export-3mf ...` exited with code `4294967246` and produced no output file. Automated headless slicing is not supported by the installed Bambu Studio `02.00.00.29` binary.
- **Interactive GUI Slicing Verification:** **SLICE_VERIFIED** (confirmed by user screenshot in Bambu Studio).
  - **Imported & sliced artifacts:** `projects/pixal3d-figurine-180/exports/stl/mesh.stl`, `projects/trellis2-figurine-180/exports/stl/mesh.stl`, and `projects/trellis2-max-test/exports/stl/mesh.stl` (all three placed on one plate).
  - **Slicing result:** `930` layers (`0.20 mm` layer height), zero fatal errors, visible sliced layers, and expected cantilever/overhang notice under the collar (`Support -> Tree (auto)` recommended). White vertical lines in Preview were confirmed to be normal Z-seam markers (`Seams` toggle checked).
  - **Combined plate estimates (all 3 models together):** `237.94 m` / `721.12 g` filament, `15h 58m` total time (`8m 16s` prepare + `15h 50m` print).
  - **Physically tested:** Not yet printed (no print job was sent to the printer).

## 12. Benchmark Results

Executed via `.\.venv\Scripts\python.exe -m studio.cli benchmark --run` (cached in `.cache/benchmark/results.json`):

| Run Key | Model | Quality | Status / Readiness | Server (ms) | Total (s) | Tris | Comp |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `s1_pixal3d_balanced_01_figurine_seed1` | pixal3d | balanced | `VALIDATED_WITH_WARNINGS` | 13,539 | 25.63 | 299,994 | 3 |
| `s1_trellis2_balanced_01_figurine_seed1` | trellis2 | balanced | `VALIDATED_WITH_WARNINGS` | 9,390 | 16.26 | 119,064 | 2 |
| `s2_pixal3d_balanced_09_figurine_render_seed1` | pixal3d | balanced | `VALIDATED_WITH_WARNINGS` | 12,189 | 23.64 | 299,882 | 1 |
| `s2_trellis2_balanced_09_figurine_render_seed1` | trellis2 | balanced | `FAILED` (`WinError 10061` ComfyUI stopped) | - | - | - | - |
| `s2_pixal3d_balanced_10_creature_render_seed1` | pixal3d | balanced | `GEOMETRY_VALIDATED` | 13,026 | 23.33 | 299,926 | 1 |
| `s2_trellis2_balanced_10_creature_render_seed1` | trellis2 | balanced | `GEOMETRY_VALIDATED` | 13,658 | 22.12 | 299,880 | 1 |
| `s2_pixal3d_balanced_11_bust_render_seed1` | pixal3d | balanced | `VALIDATED_WITH_WARNINGS` | 13,723 | 25.38 | 299,868 | 1 |
| `s2_trellis2_balanced_11_bust_render_seed1` | trellis2 | balanced | `FAILED` (`WinError 10061` ComfyUI stopped) | - | - | - | - |
| `s3_pixal3d_final_10_creature_render_seed1` | pixal3d | final | `GEOMETRY_VALIDATED` | 84,275 | 102.18 | 274,524 | 1 |
| `s3_trellis2_final_10_creature_render_seed1` | trellis2 | final | `FAILED` (`WinError 10061` ComfyUI stopped) | - | - | - | - |

Note: Standalone runs of `trellis2-figurine-180` (`09_figurine_render.png`, `balanced`, `23.82 s`, `GEOMETRY_VALIDATED`) and `trellis2-max-test` (`09_figurine_render.png`, `final`, `64.93 s`, `GEOMETRY_VALIDATED`) succeeded prior to ComfyUI Desktop stopping during Stage 3.

## 13. Peak VRAM and System RAM Measurements

- **Hardware:** Windows 11, AMD Ryzen 7 5800X3D, 31.91 GB system RAM, NVIDIA RTX 5080 (16,303 MiB VRAM, driver 621.47).
- **Balanced preset:** ~`8,094 - 8,191 MiB` VRAM used (`~50%` of 16 GB), `19.2 - 25.2 GB` system RAM used.
- **Final (1536 upsample) preset:** Completed without OOM on 16 GB (`3,235 - 3,578 MiB` post-GC resting VRAM; `52.6 - 84.3 s` server time).

## 14. Phase-Level Runtime Measurements

- **Pixal3D Balanced (warm):** ~`12.2 - 13.7 s` ComfyUI server execution, `~0.9 s` GLB download, `~7.4 - 9.0 s` mesh load + scale + validation + contact sheet rendering, `~23 - 25 s` total.
- **TRELLIS.2 Balanced (warm):** ~`9.4 - 13.7 s` server execution, `~3.0 - 6.0 s` validation/preview, `~16 - 24 s` total.
- **Final (1536 upsample):** `52.6 s` (TRELLIS.2) to `84.3 s` (Pixal3D) server execution.

## 15. Performance Optimization Results

- **Original 633k-triangle fixture repair:** Reduced from **`44.091 s`** (`41.714 s` in `fix_normals` + `2.064 s` in Python union-find) to **`5.50 s`** total including volumetric reconstruction (**~8.0x speedup**).
- **Topology analysis:** Replaced Python union-find loops in `studio/meshops.py` and `studio/repair.py` with vectorized `scipy.sparse.csgraph.connected_components`.

## 16. Regression Test Results

- **`pytest -q` (`test_foundation.py`, `test_samples.py`, `test_track3.py`, `test_track3b.py`):** **41 passed in 54.93 s** (0 failed, 0 skipped).
- **CAD Samples rebuilt at `--quality final`:**
  - `rounded_tray`: `pass` (`GEOMETRY_VALIDATED`)
  - `mounting_bracket`: `pass` (`GEOMETRY_VALIDATED`)
  - `lidded_enclosure`: `pass` (`VALIDATED_WITH_WARNINGS`)
  - `grip_pull`: `pass` (`VALIDATED_WITH_WARNINGS`)
  - `swivel_clevis`: `pass` (`VALIDATED_WITH_WARNINGS`)
- **Test H (Resize without inference):** `studio repair pixal3d-figurine-180 --height-mm 120` resized to `74.74 x 113.71 x 120.00 mm` without calling ComfyUI and without double-rotating Y-up.

## 17. Remaining Blockers

- **Automated CLI slicing:** `bambu-studio.exe` has no working headless `--slice` CLI flag on this installation (interactive GUI slicing is verified).
- **Text-to-image:** `models/checkpoints` remains empty (no multi-GB checkpoint downloaded).

## 18. Deferred Functionality

- Local text-to-image checkpoint installation, best-of-N candidate selection, full hybrid CAD+mesh CLI orchestration, texture-to-filament painting, structural simulation, and custom slicer integration.

## 19. Recommended Default Backend and Presets

- **Default everyday preset:** `balanced` (`1024` crop, `12/20` steps, `RemeshMesh(512, solid)`, `DecimateMesh(300k)`).
- **Fastest reliable backend:** `trellis2` (`16 - 24 s` total, flat base contact, `GEOMETRY_VALIDATED` on both `09_figurine_render` and `10_creature_render`).
- **Maximum geometry preset:** `final` (`maximum`, `Trellis2UpsampleStage(1536)` + `RemeshMesh(768)` + `DecimateMesh(500k)`).

## 20. Simple Instructions for Generating a Printable Model

```powershell
# Generate a 180 mm figurine from a reference image (Pixal3D or TRELLIS.2)
.\.venv\Scripts\python.exe -m studio.cli generate my-figurine --model trellis2 --quality balanced --image C:\path\to\reference.png --height-mm 180 --seed 1

# Resize an existing generated figurine without rerunning neural inference
.\.venv\Scripts\python.exe -m studio.cli repair my-figurine --height-mm 120

# Open the validated STL in Bambu Studio (never starts a print)
.\.venv\Scripts\python.exe -m studio.cli open my-figurine
```
