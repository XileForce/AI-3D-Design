# Track 4B — Exceptional Quality & End-to-End Integration

## Baseline & Implementation
- **Reviewed Baseline:** `65b7e7f57d1a740a6409fa0c325064dc1d01de02` (Hotfix: `39847afe4984f87d165b73fa970b88fe6c19ccf1`)
- **Gitignore Cleanup:** `9ab492a` / `bafcdcb` (ignores `projects/*` except curated `samples/` & `demos/` sources, and untracked generated `projects/samples/*` build outputs)
- **Track 4B Branch:** `main`

## 1. Reliability & Transaction Corrections
- **Atomic Job Admission & Stale Callback Guard (`studio/serve.py`):** `POST /api/generate` validates parameters and atomically checks/reserves `_ACTIVE_JOB_ID`, `_CURRENT_JOB`, and `_JOB_TOKENS` inside one `_JOB_LOCK` acquisition. Stale worker callbacks cannot overwrite newer jobs.
- **Cancellation Commit Boundary (`studio/candidates.py`):** `publish_candidate` checks `cancel_event.is_set()` both on entry and immediately before `publish_staging(...)`.
- **Mandatory Candidate Integrity (`studio/candidates.py`):** Requires `stl_sha256` on every candidate and requires both `allow_review=True` and matching `approved_sha256` for `REVIEW_REQUIRED` candidates. `select_best_candidate` factors in `aspect_agreement` alongside `observed_view_silhouette_iou`.
- **Strict Slice Publication & Live Verification (`studio/slicer.py`, `studio/manifest.py`):** `slice_artifact(..., update_project=True)` always enforces `check_published_sha=True`, records `slice_report_checksum`, recovers gracefully from corrupt cache JSON, and `live_status` verifies `slice_revision`, `slice_report_checksum`, and `slice_settings_fingerprint`.

## 2. Unified Orchestration, Supplied References & Exceptional Mode
- **Explicit Backend Dispatch (`studio/orchestrator.py`):**
  - Existing CAD projects (`src/design.py`) run `build_project` directly.
  - Novel CAD or Hybrid projects without `src/design.py` return `status="needs_cad_agent"` cleanly without falling through to FLUX.
  - Existing mesh modification executes deterministic rescaling without neural inference.
  - Supplied references (`request.references`) skip FLUX, preserve the original file in `project/references/`, and reconstruct directly via TRELLIS.2 / Pixal3D.
  - Unsuitable FLUX references raise a clear error after exhausting attempts rather than silently reconstructing junk.
  - Exceptional Quality runs initial `balanced` candidates (`trellis2`, `pixal3d`), refines the shortlisted winner at `final` (1536-res), and re-ranks all candidates so an inferior refinement never replaces a stronger balanced candidate.

## 3. WebUI Reference Upload & Revision Panel (`studio/static/*`)
- Added `#refUploadInput` + `#uploadPreview` + `#clearRefBtn` backed by `POST /api/upload-reference` (validates decoded image >= 32x32 px and <= 15 MB) and passed into `POST /api/generate`.
- Added "Request a Revision" card (`#revInput`, `#revBtn`, `#revStatus`) backed by `POST /api/revise` (executes deterministic mm rescaling directly or returns Cursor handoff for CAD/artistic edits).

## 4. Verification Results
- **Automated Regression Suite (`tests/test_track4b.py` + existing suites):** Verified via `.\.venv\Scripts\python.exe -m pytest -q` (all tests passing, 0 failed, 0 skipped).
- **Live Browser + GPU Verification (`http://127.0.0.1:8765/`):**
  - Uploaded `camaro_ref.png` (`1024x1024`), submitted `"Camaro Ref Test"` (`180 mm` length, `quick`), confirmed FLUX was bypassed (`routing.method = "generative_image_to_3d"`, `backend = "trellis2"`), verified rendered 3D preview (`92.11 x 180 x 68.7 mm`, `VALIDATED_WITH_WARNINGS`, `NO_MEANINGFUL_DAMAGE`), and tested `"Make the wings shorter"` in the Revision panel (`artistic_change` -> Cursor handoff).
- **Multi-Material Slicing Investigation (`projects/samples/grip_pull`):**
  - Single-filament `grip_pull` sliced in `1.12s` (`60` layers, `20m 25s`, `12.89 g`, Bambu Studio `02.09.02.65`).
  - **Blocked:** Passing two semicolon-separated filament JSONs (`petg;tpu_95a`) to `--load-filaments` in Bambu Studio `02.09.02.65` CLI exited with `-1073741819` (`0xC0000005`), and `Bambu PETG HF @BBL H2D.json` is not present in the local `BBL/filament/` preset directory. Dual-material assignment therefore requires interactive Bambu Studio GUI assignment.
- **Physically Tested / Deferred:** No physical prints were initiated.
