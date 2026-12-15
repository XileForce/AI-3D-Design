# Track 4 — Unified Design Intelligence & Manufacturing Optimization

## Baseline & Implementation
- **Reviewed Baseline:** `c69f627a955657e51ce3b055305e997bd88f844a` (Track 3C: `30381e9cc2d0085511531e860644970f67b158de`)
- **WebUI Hotfix Commit:** `39847afe4984f87d165b73fa970b88fe6c19ccf1`
- **Track 4 Branch:** `main`

## 1. WebUI Recovery & Server Lifecycle (`studio/serve.py`, `studio/static/*`)
- **Root Cause:** Port `8765` was occupied by an outdated `studio.serve` process serving newly updated static files from disk while returning `404` on `/api/projects`, `/api/state`, and `/api/job-status`. `viewer.js` previously swallowed fetch errors silently.
- **Permanent Lifecycle & Security Fixes:**
  - `server_fingerprint()` hashes all core backend modules (`serve.py`, `orchestrator.py`, `intent.py`, `slicer.py`, `candidates.py`, `meshops.py`, `repair.py`, `generate.py`, `image_gen.py`, `manifest.py`, `bambu.py`) plus frontend assets (`index.html`, `viewer.js`, `viewer.css`).
  - `_STARTUP_FINGERPRINT` and `_STARTUP_TIME` are captured **once at process startup** and returned by `GET /api/health` (never re-hashing disk files during health checks).
  - Replaced global mutable job flags with per-job tokens/records persisted under `.cache/jobs/<job_id>.json`.
  - Cancelled jobs remain in `state="cancelling"` until execution stops, blocking new jobs (`409`) and preventing `import_and_prepare` from publishing cancelled results.
  - Active slicing operations (`_ACTIVE_SLICES`) block graceful `/api/shutdown` (`409`) alongside active generation jobs.
  - Localhost `Origin` / `Host` checks reject cross-origin `POST` requests (`403`).
  - WebUI (`index.html`, `viewer.js`) displays separate Geometry Readiness, Design Fidelity, and Slice Verification states (`live_status`), provides **Open Prepared** vs **Open Geometry**, supports non-destructive **Preview** vs **Use** on candidates, and surfaces clear `CAD Agent Needed` guidance for functional CAD requests.

## 2. Manufacturing & Publication Integrity (`studio/slicer.py`, `studio/manifest.py`, `studio/bambu.py`, `studio/candidates.py`)
- **Slicing Isolation & Immutable Cache:** `slice_artifact` writes every slice output to content-addressed `.cache/slice/<key>/sliced.3mf` and never writes to `exports/3mf/<project>_sliced.3mf` when `update_project=False`. Cache hits verify the cached 3MF SHA-256 checksum.
- **Transactional Slice Publication:** `_publish_slice_result` acquires `project_lock`, verifies the published `manufacturing_checksum` did not change during slicing, atomically updates `exports/3mf/<project>_sliced.3mf` + `reports/slice_report.json` + `project.json`, and keeps `published_readiness` distinct from `slice_verified`.
- **Multi-Plate / Multi-Filament Parsing:** `parse_sliced_3mf` checks all `Metadata/plate_*.gcode` files and all `<plate>` elements in `Metadata/slice_info.config` (requiring non-empty `G1 ... E` extrusion toolpaths and `outside=false`). `resolve_h2d_profiles` supports `materials: list[str]`.
- **Prepared Artifact Selection:** `open_decision(project, mode="auto|geometry|sliced")` verifies live slice checksums before opening the prepared sliced `.3mf` or geometry artifact in Bambu Studio.
- **Candidate Revalidation:** `publish_candidate` enforces path containment, verifies `candidate.stl` SHA-256, re-runs `assess_print_mesh` live, binds `REVIEW_REQUIRED` approval to `approved_sha256`, and excludes `REVIEW_REQUIRED` candidates from automatic selection.
- **Manifold Topology Preservation (`studio/meshops.py`, `studio/repair.py`):** Skips vertex welding when an imported GLB is already watertight with zero non-manifold edges, separates coincident manifold pinch vertices by `0.002 mm` for STL round-trip preservation, and removes tiny non-manifold micro-fragments (`< max(1.0 mm^2, 0.01% area)`).
- **Dimension Metadata:** Separated `requested_size_mm` and `dimension_axis` from `actual_height_mm` (`extents[2]`).

## 3. Unified Orchestration & CAD Fixes (`studio/intent.py`, `studio/orchestrator.py`, `projects/demos/twisted_ribbed_vase/`)
- **Word-Boundary Routing:** Replaced substring keyword checks with word-boundary regex (`_has_kw`), fixed the `has_mesh` glob-iterator bug, added vehicle `length` axis defaults and `scale_ratio_to_mm`, separated anatomy edits (`artistic_change`) from whole-model resizing, and wired `execute_design_request` into `/api/generate`.
- **Corrected Vase Demonstration:** Replaced 2D `XY` rib sweep and polyline wall in `projects/demos/twisted_ribbed_vase/src/design.py` with smooth `bd.Spline` vessel walls and explicit 3D `XZ` rib paths + parameter-derived expected bounds.
  - **Geometry Verified:** `99.7 x 99.7 x 135.0 mm`, `GEOMETRY_VALIDATED`, visually inspected via `previews/contact_sheet.png`.
  - **Slicer Verified (Bambu Studio `02.09.02.65`):** `675` layers, `3h 10m 45s`, `97.97 g` (`32.33 m`), `Supports used: False`.

## 4. Verification Summary
- **Automated Tests (`pytest -q`):** Automated unit & integration tests covering Track 3B, Track 3C, WebUI hotfix, and Track 4 invariants (`tests/test_track4.py`).
- **Live GPU & Real Browser Verified (`http://127.0.0.1:8765/`):**
  - `1967-camaro` (`180 mm` length, `standard`): FLUX.2 Klein 4B reference + TRELLIS.2 balanced 3D generation + Bambu Studio `02.09.02.65` slicing (`11h 37m 40s`, `292.04 g`, `416` layers).
  - `demos/twisted_ribbed_vase`: Loaded in browser with corrected vertical ribs and `3h 10m 45s · 97.97 g · 675 layers`.
  - Functional CAD request (`"Camaro dashboard mounting bracket"`): Routed to `parametric_cad` and displayed `CAD Agent Needed` without triggering image-to-3D.
- **Physically Tested / Deferred:** Physical test prints are intentionally left to the user (no print jobs are ever sent automatically).
