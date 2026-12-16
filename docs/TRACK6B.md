# Track 6B & DfAM Addenda — Practical Production Readiness Report

**Baseline:** `1b382e6f4d7e7b3deb6e3ff42cb61e27502146ea` (plus user commit `dc0339a`)  
**Workstation:** Windows 11, NVIDIA GeForce RTX 5080 (16,303 MiB VRAM), Bambu Lab H2D (`02.09.02.65` Bambu Studio)

---

## 1. Regression Test Summary

- Full suite: `178 passed in 164.64s (0:02:44)` (0 failed, 0 skipped) after all final edits.
- Track 6B DfAM & WebUI suite (`tests/test_track6b_dfam.py`, `tests/test_track6b_webui.py`): `13 passed in 11.05s` (including live Bambu Studio PETG F-1 slice, live adaptive ironing `.3mf` + G-code `; FEATURE: Ironing` verification, all 13 Addendum Phase O cases, and Playwright Edge WebUI verification).

---

## 2. Live ComfyUI Operation & Hardware VRAM Telemetry

- Started local ComfyUI `0.49.0` (`pytorch 2.12.1+cu130`) on `127.0.0.1:8188` using the Desktop venv and shared `extra_model_paths.yaml`.
- Confirmed native nodes present: `Pixal3DMultiViewConditioning`, `RemeshMesh`, `Trellis2UpsampleStage`, `RemoveBackground`, `UNETLoader`.
- Fixed `handoff_smoke_prompt()` in `studio/comfy_client.py` to insert `MaskToImage` between `RemoveBackground` (`MASK`) and `PreviewImage` (`IMAGE`).
- **Live ComfyUI BiRefNet smoke result:** `run_comfy_inference(smoke_image=Path('benchmarks/references/01_figurine.png'))` -> `{'ok': True, 'prompt_id': '3d7e72a1-4ced-4682-9fdd-4bbb9b16590a', 'status': 'success'}`.
- **Live GPU VRAM contention (`nvidia-smi`):** `NVIDIA GeForce RTX 5080, 16303 MiB total, 13432 MiB used, 2546 MiB free` (external user application holding ~13.4 GB VRAM). Because < 8,000 MiB free VRAM remained, full 3D neural inference (`TRELLIS.2` / `Pixal3D` on `camaro_6b` / `dragon_6b`) was not forced into CUDA OOM; user applications were left untouched and this hardware contention is recorded honestly as a live GPU blocker.

---

## 3. Dimensional Acceptance & Reference Quality Enforcement

- **`studio/specs.py`:** Tightened `KNOWN_OBJECT_PROPORTIONS["1967_camaro"]["keywords"]` so unrelated vehicles (e.g. `2024 Porsche 911 GT3RS`) do not inherit 1967 Camaro dimensions. Added `requirement_class` (`strict_dimension`, `approximate_proportion`, `aesthetic_preference`) and `wheelbase_expected_mm` / `wheelbase_measured_mm` / `wheelbase_verified` fields to `assess_dimensional_accuracy()`.
- **`studio/candidates.py` & `studio/serve.py`:** Enforced dimensional acceptance at `publish_candidate()` (and `/api/select-candidate`) so confirmed dimensional failures cannot be silently overridden by `manual_visual_sha`. Preserved prior dimensional failures when live revalidation lacks description context, and added explicit user-approved dimension revision (`approved_dimension_revision=True` + non-empty `dimension_revision_reason`).
- **`studio/orchestrator.py`:** Enforced dimensional validation in `_commit_standard_result()` while preserving failed candidates for inspection (`reports/dimensional_acceptance.json`, `reports/manual_review_pending.json`), and enforced `validate_reference_consistency` + `_has_multipanel_split` on uploaded multi-view sets without equating side profiles to `three_quarter` views.

---

## 4. Design-for-Additive-Manufacturing (DfAM), Support Policy & Layout

- **Canonical Support Policy (`studio/intent.py`, `studio/planner.py`, `studio/slicer.py`):** Added `support_policy` (`automatic`, `prefer_support_free`, `strict_support_free`, `dedicated_support_material`) propagated through `DesignRequest`, `DesignBrief`, `plan_purpose_driven_manufacturing()`, `slice_artifact()`, and WebViewer controls.
- **Dedicated Support Material (`studio/printer_intelligence.py`):** Added `SUPPORT_MATERIAL_COMPATIBILITY` and `recommend_support_filament()`, fixed `_material_key_from_type()` to classify support/PVA filaments before base polymer names, and added `"tungsten_carbide"` acceptance in `_nozzle_accepts()`.
- **Material-Aware Printability (`studio/printability.py`):** Added `MATERIAL_OVERHANG_LIMITS_DEG` (measured from horizontal: `0 deg` flat, `90 deg` vertical; `PLA: 38.0`, `PETG: 43.0`, `ABS/ASA: 45.0`, `TPU: 48.0`, `PA/PA-CF: 42.0`, `DEFAULT: 40.0`) and `resolve_overhang_threshold_deg()`, distinct risk categories (`horizontal_lip`, `printable_bridge`, `shallow_overhang`, `floating_region`), `merge_vertices()` before shell splitting, targeted pocket/socket ray probing (`unprintable_below_nozzle` < `nozzle * 1.05`), and `surface_metrics` (`exposed_horizontal_top_area_mm2`, `topmost_horizontal_area_mm2`).
- **Orientation Optimization (`studio/orient.py`):** Extended `compare_orientations()` with significant planar-face clustering (`planar_face_0`, etc.) and objective/support-policy scoring.
- **H2D Build Plate Layout (`studio/layout.py`):** Implemented H2D nozzle reach (`single_left [0, 325]`, `single_right [25, 350]`, `dual_shared [25, 325]`), `WRAPPING_EXCLUDE_AREA = (145.0, 310.0, 256.0, 326.0)`, `evaluate_sequential_printing()` (`96.0 mm` radius, `47.4 mm` rod height; defaults to `by layer` when incompatible), `inspect_native_3mf_layout()`, and `plan_build_plate_layout()`.

---

## 5. Adaptive Surface Finishing & Slicer Toolpath Verification

- **Verified Bambu Studio `02.09.02.65` Keys (`studio/planner.py`, `studio/slicer.py`):** Added `SUPPORTED_PROCESS_KEYS` for `ironing_type`, `enable_wrapping_detection`, `interlocking_beam`, `wall_generator`, `top_surface_pattern`, `detect_thin_wall`, `elefant_foot_compensation`, `fuzzy_skin`, `print_sequence`, and `filament_map_mode` (`Auto For Flush`), preserving calibrated ironing speed/flow/spacing/inset from presets.
- **G-code Toolpath & Warning Inspection (`studio/slicer.py`):** Implemented `inspect_gcode_toolpaths()` (parsing both `; FEATURE:` and `; TYPE:` tags in `Metadata/plate_*.gcode` for `Support`, `Support interface`, `Bridge`, `Overhang wall`, `Ironing`, `Brim`) and `parse_slicer_warnings()` (noting CLI exit code 0 does not guarantee GUI-only warnings are absent). Mapped `Generic PETG @BBL H2D.json` when live AMS reports `Generic PETG`.
- **Live Adaptive Ironing Verification (`test_adaptive_ironing_and_clumping_verified_in_live_3mf_and_gcode`):** `40 x 40 x 12 mm` precision block (`1600 mm^2` exposed top) sliced live in Bambu Studio `02.09.02.65`, verifying `ironing_type` (`topmost`/`top`), `enable_wrapping_detection: "1"`, and `ironing_extrusion_segments > 0` in actual G-code.

---

## 6. Mandatory F-1 Engine Cluster Regression (Archived Failing vs Corrected Inverted)

| Metric / Outcome | Archived Failing (`f1_engine_cluster.stl`) | Corrected Print (`f1_engine_cluster_print.stl`) |
| --- | --- | --- |
| Extents (mm) | `16.50 x 16.49 x 14.60` | `16.50 x 16.49 x 9.40` |
| Bed contact area (`mm^2`) | `108.34` | `197.84` |
| Overhang (`< 43.0 deg` PETG) | `185.06 mm^2` shallow overhang (down to `37.0 deg`) | `0.00 mm^2` overhang findings |
| Live Bambu Studio PETG slice (`strict_support_free`) | Not support-free | `verified: True`, `Generic PETG @BBL H2D.json`, `enable_support: "0"`, `support_extrusion_segments: 0`, `enable_wrapping_detection: "1"` |

---

## 7. Live Practical Design Acceptance

### Functional CAD (`projects/headphone_stand_6b`)
- **Geometry:** Parametric `build123d` PETG headphone stand (`110.00 x 95.00 x 235.00 mm`) with `0.6 mm` bed-chamfered weighted base, gusseted upright stem, and flared retention-lip cradle (`studio.cli build headphone_stand_6b --quality final --force`).
- **Parameter Editing:** Verified non-destructive `preview_parameter_overrides(proj, {'total_height': 240.0})` -> `status: "preview"`.
- **Live Bambu Studio PETG `strict_support_free` Slice:**
  - Slicer: Bambu Studio `02.09.02.65`, `Generic PETG @BBL H2D.json` (resolved from live HA AMS Slot 1).
  - Toolpath & Stats: `1175` layers, `6h 40m 4s` (`24004 s`), `135.0 g` (`44.2 m`), `plate_count: 1`, `support_used: false`, `support_extrusion_segments: 0`, `enable_support: "0"`, `enable_wrapping_detection: "1"`, `wall_generator: "classic"`, `top_surface_pattern: "monotonicline"`, `print_sequence: "by layer"`.

### Live H2D Synchronization & Dual-Material Status
- **Home Assistant Sync (`fetch_printer_telemetry()`):** `connection_verified: True`, `telemetry_source: "home_assistant"`, `connection_class: "live_home_assistant"`, `printer_name: "Ryan’s H2D"`, `left: 0.4 mm tungsten_carbide (standard)`, `right: 0.4 mm hardened_steel (high_flow)`, AMS Slot 1: `Generic PETG`. Credentials remain outside the repo in `%APPDATA%\AI-3D-Design\printer_credentials.json`.
- **Dual-Material Status:** Headless multi-filament CLI slicing remains blocked upstream in Bambu Studio; `MANUAL_BAMBU_STUDIO_PREPARATION_REQUIRED` / `REQUESTED_MATERIAL_ASSIGNMENT_UNIFIED` fallback is preserved without silently substituting PLA.

### WebViewer Playwright Verification (`tests/test_track6b_webui.py`)
- Verified Edge headless browser load with zero `/stamp.txt` 404s, `#newProjSupportPolicy` defaulting to `"automatic"` and switching cleanly to `"strict_support_free"`, and advisory visual review / manual approval controls intact.

---

## 8. Remaining Hardware & Physical Validation Requirements

1. Physical test prints of `headphone_stand_6b` and `f1_engine_cluster_print.stl` in `Generic PETG` on the H2D to confirm empirical surface finish, overhang behavior, and fit tolerances.
2. Live `TRELLIS.2` / `Pixal3D` Camaro & Dragon 3D generation benchmarks once external GPU VRAM usage (< 8 GB free) is released on the workstation.
3. Manual GUI verification of Bambu Studio dual-material projects when dedicated support filament or multi-color filament mapping is required.
