# Track 5A — Workstation Validation & Integration Corrections

- **Baseline:** `adf6e592c4dc28ef25b0ec548ce7f8f7a8c95693`
- **Branch:** `main`
- **Overall Status:** **Phase 1 Complete (Cloud-Compatible Corrections & Regression Tests); Phases 2–6 Pending Execution on RTX 5080 Workstation**

> Track 5A is **not** marked complete until Phases 2–6 are executed on the actual Windows 11 + RTX 5080 + Ollama + ComfyUI + Bambu Studio workstation using `.\.venv\Scripts\python.exe -m benchmarks.workstation_validation --resume`.

---

## 1. Phase 1 Corrections Implemented (Mocked / Automated-Test Verified)

All 19 Phase 1 items were implemented and verified via automated tests:

1. **Bidirectional GPU Memory Handoff (`studio/comfy_client.py`, `studio/vision.py`, `studio/orchestrator.py`)**:
   - Added `ComfyClient.free_memory()` / `free_comfy_vram()` using ComfyUI's `/free` endpoint (`{"unload_models": True, "free_memory": True}`) ONLY after verifying `/queue` (`queue_running` and `queue_pending`) is empty so unrelated inference jobs are never interrupted.
   - Added `prepare_gpu_for_vision()` and `prepare_gpu_for_comfy()` (checking Ollama `/api/ps` and unloading via `keep_alive: 0`).
2. **Model-Aware VRAM Requirements & GPU Placement Verification (`studio/vision.py`)**:
   - Replaced the arbitrary 2 GB floor with `MODEL_VRAM_REQUIREMENTS_MB` (`qwen3.5:9b`: 6800 MB, `qwen3-vl:8b-instruct`: 6200 MB, `qwen3.5:4b`: 3400 MB) and `required_vram_for_model()`.
   - Added `verify_ollama_gpu_placement()` querying Ollama `/api/ps` to confirm `size_vram > 0` and `size_vram >= 0.7 * size`, refusing silent CPU offloading.
3. **Bounded Multimodal Context & Image Budgets (`studio/vision.py`, `studio/critic.py`)**:
   - Added `bound_image_budget(image_paths, max_images=8, num_ctx=4096)` and recorded `images_submitted_count`, `images_dropped_count`, `references_submitted`, and `views_examined` in critic reports.
4. **Graceful Vision Failure Handling (`studio/critic.py`)**:
   - `evaluate_candidate_visually` catches timeouts, malformed JSON, memory failures, and backend errors, returning `review_status="incomplete"`, `available=False`, `incomplete_reason=...` while preserving valid generated candidates.
5. **Vision Cache Identity (`studio/vision.py`, `studio/critic.py`)**:
   - `vision_cache_key` now includes `model_digest`, `image_sha256s`, and preserves **ordered** `reference_sha256s` (removing `sorted(...)`).
6. **Candidate Ranking for Unreviewed Candidates (`studio/candidates.py`)**:
   - `select_best_candidate` penalizes `available=False` / `incomplete` visual reviews (`v_unreviewed=1`, `v_sev=1`) so unreviewed candidates are never treated as zero-defect designs.
7. **Blinded A/B Comparison Integration (`studio/candidates.py`, `studio/orchestrator.py`)**:
   - `select_best_candidate` uses `blinded_comparison_winner` as a tie-breaker after hard eligibility, repair fidelity, and mandatory visual defect checks.
8. **Corrective Loop Winner & Regression Guard (`studio/corrector.py`, `studio/candidates.py`)**:
   - Rejected correction candidates are marked `rejected_by_correction_guard=True` and excluded from `select_best_candidate`.
9. **Independent Mandatory Feature Enforcement (`studio/critic.py`, `studio/corrector.py`, `studio/candidates.py`)**:
   - Added `mandatory_requirements_failed` to critic reports; `is_candidate_improvement` and `select_best_candidate` enforce mandatory failures independently of aggregate finding counts or severity.
10. **Standard Mode Visual Review & Bounded Correction (`studio/orchestrator.py`)**:
    - Added `_run_standard_visual_review_and_correction` and wired it into both supplied-reference and text-to-3D Standard mode flows (budget=1).
11. **Aligned Correction Actions (`studio/corrector.py`, `studio/orchestrator.py`)**:
    - Implemented `less_destructive_repair` alongside `try_alternate_backend`, `try_alternate_seed`, and `run_max_resolution`; unimplemented actions explicitly log `unsupported: True` in `correction_history.json`.
12. **Slicer-Driven Exceptional Selection (`studio/intent.py`, `studio/orchestrator.py`)**:
    - Added `manufacturing_objectives` to `DesignRequest`; Exceptional mode slices shortlisted candidates via `slice_artifact(..., update_project=False)` and ranks with `rank_sliced_candidates` when requested.
13. **Recoverable Selected-Orientation Geometry & Slice Publication (`studio/slicer.py`)**:
    - `publish_selected_orientation` now slices the transformed STL in staging *before* `publish_staging`, so a failed slice leaves the previous published project and slice untouched.
14. **Staged CAD Revision Verification & Rollback (`studio/orchestrator.py`)**:
    - `apply_cad_parameter_revision` restores both `src/design.py` and the previous published revision via `restore_revision` if dimensions fail to change.
15. **Revision-Synchronized Reports (`studio/orchestrator.py`)**:
    - `reports/visual_review.json` and `reports/correction_history.json` are stamped with `published_revision` and `published_geometry_sha256` after publication.
16. **Loopback-Only Vision Endpoint (`studio/vision.py`)**:
    - `_vision_base_url` rejects non-loopback hosts (`127.0.0.1`, `localhost`, `::1` only).
17. **Expanded Known-Defect Benchmark (`benchmarks/visual_eval_dataset.py`)**:
    - Expanded from 9 to 13 cases by adding real `build123d` CAD designs (`cad_twisted_ribbed_vase_valid`, `cad_defective_horizontal_vase`, `cad_xbox_controller_stand_valid`, `cad_mounting_bracket_valid`).
18. **Resumable Workstation Validation Runner (`benchmarks/workstation_validation.py`)**:
    - Added `run_workstation_validation` (`--resume`) persisting step outcomes to `benchmarks/workstation_results.json` and never reporting blocked or unexecuted checks as passed.

---

## 2. Exact Automated Test Counts (Cloud Environment)

Executed on Windows Cloud VM (`.venv`, Python 3.12.10, Mesa3D 26.3.1, Microsoft Edge + Playwright):

- **Full Suite (`.\.venv\Scripts\python.exe -m pytest -q`):** **91 passed, 1 skipped, 0 failed** in `102.98s`.
  - `tests/test_track5a.py`: **9 passed** (mocked GPU/slicer/network unit & integration tests for Phase 1 items 1–19).
  - `tests/test_track5.py`: **14 passed**.
  - `tests/test_track5_browser.py`: **1 passed** (live Edge/Playwright WebUI verification).
  - `tests/test_webui_hotfix.py`: **7 passed**.
  - Existing Track 1–4B tests: **60 passed, 1 skipped** (Bambu Studio CLI smoke test).

---

## 3. Workstation-Dependent Phases (Phases 2–6) — Pending Execution

| Phase | Scope | Current Status |
| --- | --- | --- |
| Phase 2 | RTX 5080 setup, `ollama pull qwen3.5:9b`, GPU placement, VRAM/RAM, ComfyUI-Ollama handoff | **Not Executed** (Requires RTX 5080 workstation) |
| Phase 3 | Live VLM accuracy benchmark on 13-case dataset + prior artistic candidates | **Not Executed** (Requires RTX 5080 + Ollama) |
| Phase 4 | Live Standard vs. Exceptional comparisons (Camaro, fantasy creature, character bust) | **Not Executed** (Requires RTX 5080 + ComfyUI + Ollama) |
| Phase 5 | Live Bambu Studio `02.09.02.65` orientation slicing & dual-material CLI crash investigation | **Not Executed** (Requires Bambu Studio workstation) |
| Phase 6 | Live end-to-end WebUI generation + Bambu Studio open on workstation | **Not Executed** (Requires RTX 5080 + Bambu Studio) |

### How to Execute on the RTX 5080 Workstation

```powershell
git pull origin main
ollama pull qwen3.5:9b
.\.venv\Scripts\python.exe -m benchmarks.workstation_validation --resume
```
