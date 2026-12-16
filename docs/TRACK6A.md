# Track 6A — Reconstruction Accuracy & Reliable Visual Intelligence

Baseline: `22b43d728758f3f250688e64c035607c0ed1e386`

## 1. Visual Critic Qualification & Production Safeguards (Phase A)

- **Qualification Registry (`benchmarks/critic_qualifications.json`, `studio/critic.py`):** Added `assess_critic_qualification()` and `is_critic_qualified()`, binding critic qualification strictly to `(model_id, model_digest, prompt_version, render_config_sha256, benchmark_results)` against thresholds `min_major_defect_recall = 0.80`, `max_false_positive_rate = 0.10`, `min_evaluation_coverage = 0.95`. Anything unbenchmarked or below threshold fails closed as `unqualified` (`advisory_only = True`).
- **Advisory-Only Enforcement (`studio/candidates.py`, `studio/corrector.py`, `studio/orchestrator.py`):**
  - `visual_requirement_state()` returns `"advisory_unqualified"` when the critic is not qualified—never `"satisfied"` (cannot auto-publish) and never `"failed"` (cannot reject valid geometry).
  - `select_best_candidate()` ignores unqualified severity, finding counts, and blinded comparison winners, falling back to deterministic geometry, repair fidelity, dimensional accuracy, and reference silhouette metrics.
  - `compare_candidates_visually()` returns `winner_candidate_id = None` (moving the pick to `advisory_winner_candidate_id`) when unqualified.
  - `select_correction_action()` and `is_candidate_improvement()` do not run or accept corrections from an unqualified critic.
- **Checksum-Bound Manual Approval (`studio/candidates.py`, `studio/serve.py`):** `manual_visual_approval_matches()` and `publish_candidate(..., manual_visual_sha, manual_requirements_sha)` bind user approval to both `geometry_sha256` and `requirements_sha256`, keeping valid geometry available under `manual_review_required`.

## 2. Visual Critic Failure Diagnosis (Phase B)

Diagnosed on the 13 `development` cases from `.cache/workstation_validation/eval_dataset` (reusing existing rendered STL views; `held_out` kept untouched during tuning):

- **Baseline `qwen3.5:9b` (`track6-critic-v3`, single multi-image JSON call) on 13 dev cases:** `1 TP`, `5 FN`, `1 FP`, `6 TN`.
  - `defective_horizontal_vase` (FN): Hallucinated `"vertical ribs"` despite visible horizontal rings.
  - `cad_defective_horizontal_vase` (FN): Hallucinated `"evenly spaced helical ribs"`.
  - `defective_missing_wheel_vehicle` (FN): Focused on preference-level missing grille/headlights and missed the missing 4th wheel visible in `top.png`.
  - `defective_squashed_vehicle` (FN): Reported `"maintains balanced proportions"` on a tall/narrow squashed body.
  - `defective_blocked_bracket` (FN): Ambiguous criteria mismatch—saw no drilled holes and dismissed the 22 mm obstructing cube on the base plate.
  - `valid_vehicle` (FP): Reported only 2 wheels visible from one-sided 3/4 views.
  - `valid_creature` (TN by schema mismatch): Placed 3 major findings inside `mandatory_requirements_failed` with `confirmed_findings=[]`, causing `validate_critic_report` to downgrade severity to `"none"`.
- **Feature-Specific + View-Targeted Prompting (`v2`) on `qwen3.5:9b` (13 dev cases):**
  - Improved dev recall from `8.33%` (Track 6 overall) to **`50.0%` (`3 TP, 3 FN`)**, `FPR = 28.57%` (`2 FP, 5 TN`) in `83.74s`.

## 3. Local Vision Model Comparison (Phase C)

Evaluated on the RTX 5080 workstation (note: during `qwen3-vl:8b-instruct` `held_out` evaluation, a background workstation game held ~5.5 GB VRAM, so `STUDIO_VISION_ALLOW_CPU_OFFLOAD=1` was used for that split):

| Model | Split | Recall | FPR | Elapsed | Qualified? |
| --- | --- | --- | --- | --- | --- |
| `qwen3.5:9b` (`track6-critic-v3`) | 24-case (Track 6) | 8.33% (1/12) | 25.0% (3/12) | 158.76s | No |
| `qwen3.5:9b` (`feature-v2`) | 13 dev | 50.0% (3/6) | 28.57% (2/7) | 83.74s | No |
| `qwen3-vl:4b-instruct` (`feature-v2`) | 13 dev | 33.33% (2/6) | 14.29% (1/7) | 60.87s | No |
| `qwen3-vl:8b-instruct` (`feature-v2`) | 13 dev | 83.33% (5/6 TP; 6/6 raw) | 28.57% (2/7) | 101.69s | No |
| `qwen3-vl:8b-instruct` (`feature-v2`) | 11 held-out | 0.0% (0/6 TP; 3/6 raw) | 40.0% (2/5) | 95.90s | No |

**Conclusion & Recommended Critic Configuration:** No tested local model (`qwen3.5:9b`, `qwen3-vl:4b-instruct`, `qwen3-vl:8b-instruct`) satisfies both `recall >= 80%` and `FPR <= 10%` across development and held-out cases (`qwen3-vl:8b-instruct` missed subtle connector/assembly defects such as `heldout_missing_pin`, `heldout_misaligned_connector`, `heldout_incorrect_assembly` and had false positives on `heldout_asymmetric_creature_valid` and `heldout_clean_plate_valid`). Per Phase C, autonomous visual acceptance/rejection remains **disabled**; all local VLM findings remain **advisory only**, and publication relies on deterministic geometry, dimensional accuracy, repair fidelity, and checksum-bound user approval.

## 4. Camaro Dimensional Accuracy & Multi-View Reference Consistency (Phases D & E)

- **Root-Cause Inspection (`projects/track6-camaro-bench`):**
  - Inspected `raw.glb` extents before `y_up_to_z_up` and scaling: `pixal3d_multiview` (`0.9499 x 0.4208 x 0.9824`), `trellis2` (`0.7787 x 0.5237 x 1.0018`), `pixal3d` (`0.6077 x 0.4865 x 0.9970`). Orientation (`y_up_to_z_up`), axis mapping, and uniform scaling (`180.0 mm` length) were **not** the cause; distortion was already baked into `raw.glb`.
  - Inspected `references/latest_reference.png` and `references/generated/turnaround_df55e74a/{front,left}.png`: FLUX.2 Klein generated a **2x2 grid of 4 straight-on front views** (triggered by `"in every view"` in `build_view_prompt()`), and `split_turnaround_sheet()` sliced it vertically into two stacked front-view pairs (`front.png` and `left.png`). Single-view models received a front-only view where vehicle length is unobserved, and `pixal3d_multiview` received duplicate stacked front views.
- **Independent Dimensional Acceptance (`studio/specs.py`, `studio/candidates.py`):**
  - Added `KNOWN_OBJECT_PROPORTIONS` (GM 1967 Camaro stock coupe: `4688.8 x 1841.5 x 1308.1 mm`, `108.1 in` / `2745.7 mm` wheelbase; at `180.0 mm` length: `70.7 mm` width, `50.2 mm` height, `105.4 mm` wheelbase) and `assess_dimensional_accuracy()`.
  - All three Track 6 Camaro candidates fail `assess_dimensional_accuracy` with `FAIL_PROPORTIONAL_DISTORTION` (`>50%` secondary-axis error), while stock `180 x 70.7 x 50.2 mm` passes (`<1%` error). `select_best_candidate` ranks accurate geometry ahead of distorted geometry and blocks `automatic_acceptance` on distorted replicas.
- **Enforceable Reference Gates (`studio/image_gen.py`, `studio/multiview.py`, `studio/orchestrator.py`):**
  - Fixed `build_view_prompt()` to request a single isolated camera angle (`"no collage, no grid, no split screen"`).
  - Upgraded `validate_reference_consistency()` to reject multi-panel collages (`_has_multipanel_split`), near-identical orthogonal views (`_mask_correlation > 0.90`), and narrow vehicle side profiles (`aspect < 1.35`).
  - Wired `orchestrator.py` to enforce `consistency["consistent"]` before running `pixal3d_multiview`, falling back to an informative 3/4 view with an explicit limitation when inconsistent, and fixed `"pixal3d_multiview"` backend normalization in corrective generation.

## 5. Fair Reconstruction, Adaptive Quality & GPU Handoff (Phases F, G, H)

- **GPU Handoff Smoke Test (`studio/comfy_client.py`, `benchmarks/workstation_validation.py`):** Replaced the `EmptyImage` smoke graph with a real neural `birefnet.safetensors` (`LoadBackgroundRemovalModel` -> `RemoveBackground` -> `PreviewImage`) graph using `benchmarks/references/01_figurine.png`.
- **Live ComfyUI Blocker:** `C:\Program Files\Comfy Desktop\Comfy Desktop.exe` did not stay running as a headless server on `127.0.0.1:8188` during this session; therefore, live ComfyUI re-generation of the Camaro/creature/bust fair reconstruction benchmark (Phase F), Standard-vs-Exceptional live GPU runs (Phase M), and live `Ollama -> ComfyUI -> Ollama` handoff execution remain **blocked pending ComfyUI Desktop startup**.

## 6. Manufacturing Validation (Phase I)

Executed live Bambu Studio `02.09.02.65` slicing across 3 projects x 3 configurations (`9` slices, recorded in `benchmarks/track6a_manufacturing_bench.json`):
- **Root-Cause Fix (`studio/slicer.py`, `studio/planner.py`):**
  - Fixed `read_embedded_process_settings()` to parse JSON-formatted `Metadata/project_settings.config` inside Bambu Studio `.3mf` outputs (previously returned `{}` because it only checked `.endswith(".json")`).
  - Updated `visual_quality` objective in `studio/planner.py` to set `support_strategy = "none"` for self-supporting decorative vessels (`vase`, `vessel`, `planter`, `cup`, `bowl`).
- **Measured Results (`benchmarks/track6a_manufacturing_bench.json`):**
  - `projects/samples/mounting_bracket` (`strength`): `strength_walls` (`0.20 mm`, `4` walls, `20%` infill -> `34m 14s`, `24.34 g`, `225` layers) vs `strength_layer_bond` (`0.16 mm`, `4` walls, `20%` -> `1h 7m 36s`, `25.74 g`, `281` layers) vs `strength_reinforcement` (`0.20 mm`, `4` walls, `25%` -> `35m 9s`, `25.08 g`, `225` layers).
  - `projects/demos/twisted_ribbed_vase` (`visual_quality`): `visual_fine_layers` (`0.12 mm`, `2` walls, `8%` infill, `enable_support="0"` -> `7h 25m 49s`, `105.76 g`, `1124` layers) vs `visual_seam_control` / `visual_low_infill` (`0.16 mm`, `2` walls, `8%`, `enable_support="0"` -> `5h 2m 30s`, `96.35 g`, `844` layers).
  - `projects/demos/vented_enclosure` (`precision`): 3 evaluated precision variants (`0.16 mm`, `0.20 mm`, `0.12 mm`) with verified embedded `layer_height`, `wall_loops`, and `sparse_infill_density`.
  - Note: Strength optimization is **not** physically validated (requires physical print & load testing).

## 7. H2D Synchronization & Dual-Nozzle Investigation (Phases J & K)

- **H2D Telemetry Setup (`studio/printer_intelligence.py`, `studio/cli.py`):** Added `save_credentials()`, `printer_credential_status()`, and `studio.cli printer-setup` (storing credentials in `%APPDATA%\AI-3D-Design\printer_credentials.json` outside the repository and redacting secrets). Live H2D sync remains **blocked** because `%APPDATA%\AI-3D-Design\printer_credentials.json` is not configured and `paho-mqtt` is not installed in `.venv`.
- **Dual-Nozzle Native 3MF Investigation:** Created a native 2-color PLA H2D `.3mf` project (`swivel_clevis.3mf` with duplicated filament arrays in `Metadata/project_settings.config` and part 2 assigned to `extruder=2` in `Metadata/model_settings.config`) and invoked `bambu-studio.exe --slice 0 --debug 2 --export-3mf ...` **without** `--load-filaments`. Bambu Studio `02.09.02.65` still crashed with exit code `3221225477` (`0xC0000005`). Dissimilar-material CLI slicing was not attempted, and `MANUAL_BAMBU_STUDIO_PREPARATION_REQUIRED` GUI fallback is retained.

## 8. WebViewer Reliability & Browser Verification (Phase L)

- Fixed `#status` stuck on `"Connecting to studio..."` for draft projects (`studio/static/viewer.js`), eliminated repeated `GET /stamp.txt` 404s (`studio/serve.py` `/api/state` now includes `has_preview` and `stamp`), fixed sidebar `Approve` button clipping (`studio/static/viewer.css`), and displayed unqualified critic findings as `(Advisory — Unqualified)` with explicit `Geometry`, `Visual`, `Approved`, `Slicer`, and `Physical test` status indicators.
- **Playwright Verification (`tests/test_track5_browser.py`, `tests/test_track6a_webui.py`):** Both tests passed (`2 passed in 10.43s`) in headless Microsoft Edge (`channel="msedge"`), verifying zero `/stamp.txt` 404s, updated draft `#status`, advisory badge, and unclipped `Approve` button bounding box inside `#sidebar`.

## 9. Regression Suite & Remaining Limitations

- **Regression Counts:** `.\.venv\Scripts\python.exe -m pytest -q`: **164 passed in 146.01s** (`0` failed, `0` skipped; includes Playwright Edge browser verification).
- **Remaining Limitations:**
  - Local VLM critics (`qwen3.5:9b`, `qwen3-vl:4b-instruct`, `qwen3-vl:8b-instruct`) do not meet autonomous qualification thresholds; visual review remains advisory.
  - Live ComfyUI generation benchmarks (Phases F/G/H/M) require `Comfy Desktop` running on `127.0.0.1:8188`.
  - Live H2D telemetry requires user credentials (`studio.cli printer-setup`) and `paho-mqtt` (or Home Assistant).
  - Headless dual-nozzle Bambu Studio `02.09.02.65` CLI slicing crashes (`0xC0000005`); multi-material slicing requires manual Bambu Studio GUI preparation.
