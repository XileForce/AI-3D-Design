# Track 5 — Visual Intelligence & Real-World Design Quality

## 1. Baseline and Final Commit

- **Reviewed Baseline:** `06459da573dab90ea31b597936e141c1028a9e04`
- **Branch:** `main`
- **Final Commit:** Recorded on `main` immediately following this report.

### Verification Legend

Throughout this report, every capability is explicitly classified using the required status labels:

- **Implemented**: Code, schemas, APIs, and UI integrated into the repository.
- **Automated-test verified**: Exercised and asserted by `pytest` unit/integration tests (`tests/test_track5.py`, `tests/test_webui_hotfix.py`, and full regression suite).
- **Browser verified**: Exercised end-to-end in headless Microsoft Edge via Playwright (`tests/test_track5_browser.py`).
- **Geometry validated**: Verified via deterministic `trimesh`, `manifold3d`, and `build123d` checks.
- **Requires local RTX 5080 / Ollama / ComfyUI / Bambu Studio**: Requires live GPU, local VLM server, ComfyUI Desktop, or Bambu Studio `02.09.02.65` runtime not present on this Windows Cloud Agent VM.

---

## 2. Completed Reliability Fixes (Phase A)

All Phase A reliability gates are **Implemented** and **Automated-test verified**:

1. **Synchronized Cancellation Commit Boundary (`studio/jobs.py`, `studio/revisions.py`, `studio/candidates.py`, `studio/meshops.py`, `studio/pipeline.py`, `studio/serve.py`)**:
   - Introduced `JobToken` state machine (`running -> cancelling -> cancelled` or `running -> committing -> committed | failed`) with `JobCancelledError`.
   - `publish_staging(..., commit_gate=...)` acquires `project_lock` and invokes `commit_gate.enter_commit_boundary()` before touching published files, and `commit_gate.mark_committed()` upon completion.
   - Cancellation before the commit boundary aborts publication; cancellation after entering the commit boundary cannot falsely report the completed publication as cancelled.
   - Removed shared global `_CANCEL_EVENT` in `studio/serve.py`; per-job `JobToken` instances and `_ACTIVE_JOB_ID` prevent stale callbacks from mutating newer jobs, and `/api/revise` returns HTTP `409` when a generation/publication job is active.
2. **Recoverable Slice Publication (`studio/revisions.py`, `studio/slicer.py`)**:
   - Implemented `publish_slice_transaction` and `recover_slice_publication` with write-ahead journal (`.cache/slice_publish_journal.json`) and backup staging (`.cache/slice_publish_backup/`).
   - Every published slice binds `slice_revision`, `slice_source_checksum`, `slice_transform_checksum`, `slice_printer_config`, `slice_process_config`, `slice_filament_assignments`, `slicer_version`, `slice_artifact_checksum`, `slice_report_checksum`, and `slice_settings_fingerprint`.
   - Tested interruption injection (`fail_after="write_backup"`, `"swap_artifact"`, `"swap_report"`) confirming the previous valid prepared project survives and recovers cleanly.
3. **Strict Slice Cache Integrity (`studio/slicer.py`, `studio/manifest.py`)**:
   - Forced slice rebuilds (`force=True`) write to unique attempt directories `.cache/slice/<cache_key>/attempts/<attempt_id>/` protected by a per-cache-key `cache.lock` and an atomic `latest.json` pointer, preserving historical cache entries.
   - `studio/manifest.py::live_status` distinguishes `slice_verified_stored` from `slice_config_matches` and `slice_verified_live`, rejecting missing mandatory checksums/revisions, corrupt JSON, or changed printer/process/filament settings.
4. **Backend Dispatch & Natural-Language Dimension Revisions (`studio/intent.py`, `studio/orchestrator.py`)**:
   - Fixed `route_design` so existing CAD projects (`has_cad=True`) route to `parametric_cad` on dimension revisions rather than falling through to `generative_text_to_3d`.
   - Fixed `execute_design_request` so `hybrid` with `src/design.py` builds CAD and `mesh_modification` without a mesh returns `status="unsupported"` rather than invoking FLUX or text-to-3D.
   - Implemented `parse_revision_instruction` supporting absolute dimensions (`"Make it 200 mm long"`), relative deltas (`"Make it 20 mm longer"`, `"Reduce its height by 10 mm"`), percentage/ratio scaling (`"10% larger"`, `"half as large"`), component-level CAD edits (`"Make only the base wider"`), localized artistic edits (`"Make the wings shorter"`), ambiguity detection (`needs_clarification=True`), and H2D bounds validation (`5–350 mm`).
   - Added `apply_cad_parameter_revision` in `studio/orchestrator.py` supporting both `Parameters(key=val)` and dict `{"key": val}` syntax, rebuilding via `build_project`, and verifying the dimension delta occurred.

---

## 3. Selected Vision Model and Justification

- **Primary Candidate:** `qwen3.5:9b` (quantized Q4_K_M via local Ollama `/api/chat` or llama.cpp `/v1/chat/completions`), with configured fallbacks `qwen3-vl:8b-instruct`, `qwen3.5:4b`, and `qwen3-vl:4b-instruct`.
- **Rationale:**
  - Native multimodal multi-image reasoning and structured JSON output reliability within the RTX 5080's 16 GB VRAM budget (~6–8 GB VRAM quantized, leaving headroom for display/system overhead when FLUX/Pixal3D/TRELLIS.2 are unloaded).
  - Supports `keep_alive: 0` unloading via Ollama so FLUX.2 Klein, Pixal3D, TRELLIS.2, and the vision critic run sequentially on the RTX 5080 without simultaneous VRAM contention.
  - Distinct from the Qwen3 4B text encoder used inside FLUX.2 Klein.
  - Bounded context (`num_ctx=4096`) and explicit `nvidia-smi` VRAM availability check in `studio/vision.py` (refusing silent CPU fallback).

---

## 4. Model Download and Licensing Information

- **Model:** `Qwen/Qwen3.5-9B` (Ollama tag `qwen3.5:9b`), Apache 2.0 license.
- **Fallback:** `Qwen/Qwen3-VL-8B-Instruct` (Ollama tag `qwen3-vl:8b-instruct`), Apache 2.0 license.
- **Local Install Command (run on RTX 5080 workstation):**

```powershell
ollama pull qwen3.5:9b
```

- **Note:** This Cloud Agent VM has no NVIDIA GPU or Ollama daemon; model weights were not downloaded onto the VM.

---

## 5. Actual Local Vision Inference Evidence

- **Implemented & Automated-test verified:** `studio/vision.py` (model discovery, VRAM pre-check, bounded `num_ctx`, multi-image payload encoding, structured JSON extraction with retries, `keep_alive: 0` unloading, deterministic cache key `vision_cache_key`).
- **Requires local RTX 5080 + Ollama runtime:** Live GPU inference against `qwen3.5:9b` could not be executed on this GPU-less Cloud Agent VM.

---

## 6. Peak VRAM and System RAM

- **VM Environment Measured:** Windows VM with 16 GB system RAM, Virtual Display Driver, no discrete NVIDIA GPU.
- **RTX 5080 (16 GB VRAM) Peak Measurement:** **Requires local RTX 5080 runtime** (not measurable on this VM). `studio/vision.py` enforces `check_vram_available` and sequential scheduling via `unload_vision_model()`.

---

## 7. Evaluation Accuracy and Failure Cases

- **Implemented & Automated-test verified:** `studio/critic.py` enforces `validate_critic_report` (demoting uncorroborated findings with `confidence < 0.65` to `suspected_findings`, allowing explicit `unobservable_requirements` and `insufficient_evidence` / `review_status` without forcing invented defects).
- **Live VLM Accuracy on Held-Out Dataset:** **Requires local RTX 5080 + Ollama runtime** (`benchmarks/visual_eval_dataset.py` is materialized and ready for execution).

---

## 8. Known-Defect Benchmark Results

- **Implemented & Geometry validated:** `benchmarks/visual_eval_dataset.py::materialize_visual_eval_dataset` deterministically constructs a 9-case 3D evaluation dataset covering:
  1. `vase_valid` (vertical ribs control)
  2. `vase_defective_horizontal_ribs` (horizontal misplaced ribs regression)
  3. `vehicle_valid` (4-wheel control)
  4. `vehicle_missing_wheel` (missing wheel defect)
  5. `vehicle_distorted_proportions` (squashed/distorted body)
  6. `figurine_valid` (intact control)
  7. `figurine_missing_arm` (missing appendage)
  8. `stand_valid` (functional stand control)
  9. `stand_bad_support` (missing support/overhang defect)
- **Live VLM Defect Detection Rate:** **Requires local RTX 5080 + Ollama runtime**; mocked VLM unit tests in `tests/test_track5.py` verify report validation, known-defect detection wiring, valid-control handling, and uncertainty handling.

---

## 9. Corrective Iteration Results

- **Implemented & Automated-test verified (`studio/corrector.py`):**
  - Deterministic seed derivation (`derive_candidate_seeds`).
  - Quality-mode iteration budgets (`quick=0`, `standard=1`, `exceptional=3`).
  - Allowlisted corrective actions (`ALLOWED_CORRECTION_ACTIONS`: `select_alternate_candidate`, `try_different_seed`, `try_alternate_backend`, `refine_maximum_quality`, `adjust_mesh_repair_less_destructive`, `adjust_cad_parameter`, `adjust_print_orientation`, `request_cursor_handoff`). No arbitrary code execution from VLM output.
  - Regression guard (`is_candidate_improvement`) preserves the superior original candidate whenever a correction degrades mandatory eligibility or visual findings, recording `reports/correction_history.json`.

---

## 10. Standard vs. Exceptional Visual Comparisons

- **Implemented & Automated-test verified (`studio/orchestrator.py`):**
  - `exceptional` mode runs acceptance criteria (`build_acceptance_criteria`), adaptive seed fallback, standardized neutral clay rendering (`render_evaluation_views`), visual review (`evaluate_candidate_visually`), `final` refinement, blinded A/B comparison with reversed-order consistency (`compare_candidates_visually`), bounded correction loop, and persists `reports/visual_review.json`.
  - Preserves earlier `balanced` candidate when its quality beats the `final` rerun.
- **Live GPU Standard vs. Exceptional Benchmark:** **Requires local RTX 5080 + ComfyUI + Ollama runtime.**

---

## 11. CAD and Hybrid Quality Findings

- **Implemented & Automated-test verified:**
  - `studio/pipeline.py::review_cad_project` renders neutral clay views of CAD builds and runs `evaluate_candidate_visually` when a vision model is available (returning explicit `unavailable` status otherwise).
  - `studio/hybrid.py` records `artistic_mesh_sha256` and `artistic_source_sha256` in `project.json` and exposes `verify_hybrid_component_unchanged` so CAD base revisions can prove the artistic mesh was not regenerated or altered.

---

## 12. Slicer Optimization Evidence

- **Implemented & Automated-test verified (`studio/slicer.py`):**
  - `parse_manufacturing_objectives` parses natural-language constraints (`under 8 hours`, `less than 200 g`, `minimize supports`, `stronger`).
  - `rank_sliced_candidates` ranks eligible sliced candidates without allowing an ineligible or lower-fidelity model to win solely on print time.
  - `publish_selected_orientation` transforms the mesh, validates the transformed geometry, slices it, and publishes geometry + slice consistently via `publish_slice_transaction`.
  - `analyze_sliced_toolpaths` inspects G-code/layer metadata for thin features, support contact, and layer resolution.
- **Live Bambu Studio CLI Slicing:** **Requires local Bambu Studio `02.09.02.65` runtime.**

---

## 13. Multi-Material Investigation Results

- **Implemented & Automated-test verified (`studio/slicer.py`, `studio/multicolor.py`):**
  - Removed silent PLA fallback in `resolve_h2d_profiles` when a multi-material request lacks matching profiles.
  - Added `diagnose_multi_material_profiles` (validating filament slot count, nozzle mapping, and missing profiles) and `manufacturing_status_summary` distinguishing:
    - `GEOMETRY_READY`
    - `SINGLE_MATERIAL_SLICING_VERIFIED`
    - `REQUESTED_MATERIAL_ASSIGNMENT_UNVERIFIED`
    - `MANUAL_BAMBU_STUDIO_PREPARATION_REQUIRED`
    - `MULTI_MATERIAL_SLICING_VERIFIED`
  - Added `studio/multicolor.py` (`ComponentAssignment`, `write_assigned_3mf`, `inspect_3mf_assignments`, and `segment_mesh_by_vertex_colors` PoC) with **Automated-test verified** 3MF material/extruder assignment persistence.
- **Live Bambu Studio `02.09.02.65` Dual-Material CLI Crash Reproduction (`0xC0000005`):** **Requires local Bambu Studio `02.09.02.65` runtime** on the target workstation.

---

## 14. Browser Verification

- **Browser verified (`tests/test_track5_browser.py`)** using headless Microsoft Edge + Playwright against a live `studio/serve.py` HTTP server:
  - Visual Review panel (`#visualReviewCard`, status badge, findings list).
  - Before & After comparison panel (`#compareCard`, deficiency & applied correction summary).
  - Natural-language revision (`#revInput`, `#revBtn`) updating `#revStatus` with `"200.0 mm"` and non-destructive project update.
  - Print Outcome recording (`#recordOutcomeBtn`) persisting to `reports/print_outcomes.json` via `/api/print-outcome`.
  - Live `/api/job-status` returning `elapsed_s` and real job stages.

---

## 15. Regression Test Counts and Results

Executed on Windows VM (`.venv`, Python 3.12.10, Mesa3D 26.3.1 software OpenGL, VC++ x64 runtime):

- **Full Suite (`.\.venv\Scripts\python.exe -m pytest -q`):** **82 passed, 1 skipped, 0 failed** in `85.98s`.
  - `tests/test_track5.py`: **14 passed** (cancellation commit boundary, interrupted slice publication, immutable forced cache rebuild, live slice config mismatch, backend dispatch, natural-language dimension revisions, vision adapter & caching, critic report validation, bounded correction loop & regression guard, multi-material diagnostics & 3MF assignments, print outcomes, hybrid preservation).
  - `tests/test_track5_browser.py`: **1 passed** (live Edge/Playwright WebUI verification).
  - `tests/test_webui_hotfix.py`: **7 passed**.
  - Existing Track 1–4B tests: **60 passed, 1 skipped** (hardware-dependent Bambu CLI smoke test).

---

## 16. Phase-Level Runtime Measurements

- Full CPU + Mesa3D + Playwright regression suite (82 tests): `85.98s`.
- Live Playwright WebUI end-to-end test (`test_track5_browser.py`): `15.63s`.
- Neural generation (FLUX.2 Klein, Pixal3D, TRELLIS.2), Ollama VLM (`qwen3.5:9b`), and Bambu Studio CLI slicing runtimes: **Requires local RTX 5080 + Bambu Studio workstation**.

---

## 17. Remaining Limitations

1. Live GPU benchmarks (Camaro reconstruction, dragon sculpture, `qwen3.5:9b` known-defect accuracy rate, peak VRAM/RAM) could not be executed on the GPU-less Cloud Agent VM and must be run on the RTX 5080 workstation.
2. Bambu Studio `02.09.02.65` dual-material CLI `0xC0000005` crash investigation requires the local Bambu Studio binary; the studio now explicitly flags `MANUAL_BAMBU_STUDIO_PREPARATION_REQUIRED` / `REQUESTED_MATERIAL_ASSIGNMENT_UNVERIFIED` rather than silently substituting PLA.
3. Physical print testing (`PHYSICALLY_TESTED`) requires an actual Bambu Lab H2D print.

---

## 18. Deferred Functionality

- Autonomous full-mesh multi-color painting beyond component/vertex-color PoC.
- Finite-element structural simulation and custom slicer development.
- Cloud/remote inference APIs (prohibited by local-first architecture).
- Automatic model fine-tuning from print outcome records.

---

## 19. Recommended Production Defaults

- **Vision Critic:** `qwen3.5:9b` via local Ollama (`num_ctx=4096`, `keep_alive=0` for sequential GPU handoff).
- **Quality Modes:**
  - `quick`: 0 correction passes, deterministic geometry checks.
  - `standard`: up to 1 bounded correction pass, neutral clay visual review.
  - `exceptional`: adaptive seed fallback, `final` refinement, blinded A/B comparison, up to 3 bounded correction passes, slicer-driven orientation ranking.
- **CAD Defaults:** `2.4 mm` walls, `0.4 mm` bed chamfer, `0.25 mm` sliding clearance.

---

## 20. Simple Everyday Usage Instructions

1. Start the WebUI: `.\.venv\Scripts\python.exe -m studio.cli view` and open `http://127.0.0.1:8765/`.
2. Upload a reference photo (optional), describe your part or sculpture, choose `Quick`, `Standard`, or `Exceptional`, and click Generate.
3. Inspect the **Visual Review** and **Before & After** panels to verify key features and proportions.
4. Request conversational changes in plain English (e.g., `"Make it 20 mm longer"`, `"Reduce its height by 10 mm"`, `"Make it 10% larger"`).
5. Slice for Bambu Lab H2D (`studio slice <project>`) and record real-world print results in **Print Outcome** after printing.
