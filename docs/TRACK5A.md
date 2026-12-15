# Track 5A — Workstation Validation & Integration Corrections

- **Phase 1 baseline:** `adf6e592c4dc28ef25b0ec548ce7f8f7a8c95693`
- **Pre-workstation hotfix baseline:** `f6cb866b60a7941a112ca35c0cf83172071e6e73`
- **Branch:** `main`
- **Overall Status:** **Cloud integration hotfix complete. Phases 2–6 are not passed. They still require the Windows RTX 5080 workstation.**

> Track 5A is **not** marked complete until Phases 2–6 are executed on the actual Windows 11 + RTX 5080 + Ollama + ComfyUI + Bambu Studio workstation. The cloud environment has no NVIDIA GPU, Ollama, ComfyUI, or Bambu Studio, so those steps stay blocked or pending.

---

## 1. Phase 1 Corrections Implemented (Mocked / Automated-Test Verified)

All 19 Phase 1 items were implemented and verified via automated tests:

1. **Bidirectional GPU Memory Handoff (`studio/comfy_client.py`, `studio/vision.py`, `studio/orchestrator.py`)**:
   - Added `ComfyClient.free_memory()` / `free_comfy_vram()` using ComfyUI's `/free` endpoint (`{"unload_models": True, "free_memory": True}`) ONLY after verifying `/queue` (`queue_running` and `queue_pending`) is empty so unrelated inference jobs are never interrupted.
   - Added `prepare_gpu_for_vision()` and `prepare_gpu_for_comfy()` (checking Ollama `/api/ps` and unloading via `keep_alive: 0`).
2. **Model-Aware VRAM Requirements & GPU Placement Verification (`studio/vision.py`)**:
   - Replaced the arbitrary 2 GB floor with `MODEL_VRAM_REQUIREMENTS_MB` (`qwen3.5:9b`: 6800 MB, `qwen3-vl:8b-instruct`: 6200 MB, `qwen3.5:4b`: 3400 MB) and `required_vram_for_model()`.
   - Added `verify_ollama_gpu_placement()` querying Ollama `/api/ps`. The pre-workstation hotfix raised the production requirement from 70% to effectively full GPU residency (`size_vram / size >= 0.98`). Partial CPU offload is allowed only when `STUDIO_VISION_ALLOW_CPU_OFFLOAD=1`, and that mode is recorded as `partial_cpu_offload`. A placement error is a failure.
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

## 2. Pre-Workstation Integration Hotfix

These defects were present after `f6cb866` and are corrected in this commit. Hardware-dependent steps were not executed and are not marked passed.

1. **Workstation runner.** `--resume` and `--no-resume` are both accepted, and resume stays the default. Vision samples read `eval_views`, which is what dataset materialization writes. The environment step passes only when NVIDIA, the vision backend, ComfyUI, and Bambu Studio are all present. GPU handoff requires a verified inference before unload and another verified inference after ComfyUI is reachable again, and it records measured VRAM release. Results store peak VRAM, system RAM, timing, model identity, and placement. The results fingerprint includes the commit, GPU identity, Python and dependency versions, model digest, prompt and schema versions, and dataset ids. A fingerprint change marks earlier passes stale. Results are written through a temporary file and `os.replace`.
2. **Acceptance coverage.** The runner registers Phase 4 Standard versus Exceptional, Phase 5 orientation publication, Phase 5 dual-material control, and Phase 6 live browser generation. Those steps return `pending_manual` or `blocked`. `all_passed` is true only when every mandatory step status is exactly `passed`. `--phase` and `--step` select individual checks.
3. **Visual benchmark leakage.** Acceptance criteria are built from the shared intended description. The expected defect label is used only by scoring. Unavailable, incomplete, malformed, or failed assessments are abstentions. Construction failures stay in the denominator and force `failed`. The benchmark reports coverage, true and false positives and negatives, abstentions, major-defect recall, false-positive rate, localization accuracy, and sample counts. Passing requires at least 8 defective and 8 control samples, recall of at least 0.80, false-positive rate of at most 0.10, and zero abstentions. Completing the run is not a pass. The current 13-case set is below that sample-size bar, so a live run must report `insufficient_sample` until the set is large enough.
4. **Slicer candidate contract.** Nested slice reports are normalized to top-level verified statistics. Missing print time or filament is rejected rather than treated as zero. The selected id is the candidate id. Unsuccessful slices and unmet manufacturing constraints return `constraints_unmet` and do not publish. The published geometry, slice evidence, selection, and manufacturing project must agree before the verified slice is promoted.
5. **Standard publication.** Generation, visual review, and correction stay in staging. The selected result is published once. Cancellation during review returns `cancelled` before publication and leaves the previous revision in place. A committed job token is not reset.
6. **GPU ownership.** Production mode requires at least 98% GPU residency. Studio-owned vision sessions are the only models unloaded. An already-resident, fully verified vision model is not rejected only because its own allocation lowered free VRAM.
7. **Mandatory visual gate.** Confirmed mandatory failures are ineligible. Missing or incomplete review is `unverified`, not satisfied. Unobservable requirements stay `not_observable`. Automatic acceptance requires `satisfied`.
8. **Report integrity.** A visual or correction report is stamped with the new revision only when its `geometry_sha256` equals the published geometry checksum. A mismatch keeps the original findings, sets `stale`, and does not copy the new revision onto the report. Candidate selection is updated to the slicer winner after visual comparison and ranking.

## 3. Exact Automated Test Counts (Cloud Environment)

Executed on the Windows cloud VM (`.venv`, Python 3.12.10, Mesa3D 26.3.1, Microsoft Edge + Playwright) after the hotfix:

- **Full suite (`.\.venv\Scripts\python.exe -m pytest -q`):** **96 passed, 1 skipped, 0 failed** in `110.57s`.
  - `tests/test_track5a.py`: **14 passed**. These cover the runner schema and flags, benchmark leakage and abstentions, Standard single publication and cancellation, Exceptional slicer ranking and publication, mismatched-report integrity, and fingerprint invalidation.
  - `tests/test_track5.py`: **14 passed**.
  - `tests/test_track5_browser.py`: **1 passed** (Edge/Playwright WebUI verification of the existing interface, not a live generation).
  - `tests/test_webui_hotfix.py`: **7 passed**.
  - Track 1–4B tests: **60 passed, 1 skipped**. The skip is `test_original_pixal3d_fixture_regression` because the local original Pixal3D GLB fixture is not on this machine.

No hardware-dependent Track 5A step was marked passed by this run.

---

## 4. Workstation-Dependent Phases (Phases 2–6) — Pending Execution

| Phase | Scope | Current Status |
| --- | --- | --- |
| Phase 2 | RTX 5080 setup, `ollama pull qwen3.5:9b`, GPU placement, VRAM/RAM, ComfyUI-Ollama handoff | **Not Executed** (Requires RTX 5080 workstation) |
| Phase 3 | Live VLM accuracy benchmark on 13-case dataset + prior artistic candidates | **Not Executed** (Requires RTX 5080 + Ollama) |
| Phase 4 | Live Standard vs. Exceptional comparisons (Camaro, fantasy creature, character bust) | **Not Executed** (Requires RTX 5080 + ComfyUI + Ollama) |
| Phase 5 | Live Bambu Studio `02.09.02.65` orientation slicing & dual-material CLI crash investigation | **Not Executed** (Requires Bambu Studio workstation) |
| Phase 6 | Live end-to-end WebUI generation + Bambu Studio open on workstation | **Not Executed** (Requires RTX 5080 + Bambu Studio) |

### How to Execute on the RTX 5080 Workstation

Run these commands on the Windows workstation with the RTX 5080, Ollama, ComfyUI, and Bambu Studio. This is the only platform these steps are meant to pass on. Resume is the default. `--resume` and `--no-resume` are both accepted. Pass `--phase` or `--step` to rerun one expensive check. A passing result is discarded when the commit, GPU, dependency versions, model digest, dataset, or prompt version changes. `all_passed` stays false while any mandatory step is blocked, pending, failed, insufficient, or unexecuted. Phase 4 stays `pending_manual` even with `--run-live`; start that comparison deliberately on the workstation rather than as an unattended cloud job.

```powershell
git pull origin main
ollama pull qwen3.5:9b
.\.venv\Scripts\python.exe -m benchmarks.workstation_validation --resume
.\.venv\Scripts\python.exe -m benchmarks.workstation_validation --phase 3
.\.venv\Scripts\python.exe -m benchmarks.workstation_validation --step phase2_gpu_handoff
```

Mandatory acceptance inventory:

| Step | Phase | Cloud result |
| --- | --- | --- |
| `phase2_environment` | 2 | Blocked without NVIDIA, Ollama, ComfyUI, and Bambu Studio together |
| `phase2_vision_inference` | 2 | Blocked without the local vision model |
| `phase2_gpu_handoff` | 2 | Blocked until inference succeeds before and after handoff |
| `phase3_vision_accuracy` | 3 | Not passed from execution alone; thresholds and sample size apply |
| `phase4_standard_vs_exceptional` | 4 | Pending manual live generation |
| `phase5_orientation_acceptance` | 5 | Blocked or pending until Bambu Studio orientation publication runs |
| `phase5_dual_material_control` | 5 | Blocked or pending until a native two-filament project is tested |
| `phase6_browser_acceptance` | 6 | Pending manual browser run |

Do not mark these hardware-dependent steps passed in the cloud environment.
