# Track 5B: Precision Design, Usability, H2D Printer Intelligence & Purpose-Driven Manufacturing

Baseline commit: `01f39ac6a056cd90e2e4dea6b2a844f08bd0d227`

## Implemented Phases & Commits

| Phase | Commit | Scope |
| --- | --- | --- |
| Phase A | `d3e96e7` | Exploration vs publication separation, manual-review `manual_visual_sha`, Standard-mode slice-before-publish rollback, ComfyUI requirement in workstation benchmark, WebUI objective/slice controls |
| Phase B | `61b7499` | 24-case blinded visual eval dataset (`development` + `held_out`), 120 rendered PNGs, stricter `score_visual_benchmark` |
| Phase C | `176247b` | Shared parametric CAD feature library (`components/library.py`) with `FeatureResult` (`evidence_class="geometric"`, `load_rating="none"`) |
| Phase D | `53ba82e` | Non-destructive parameter editing (`studio/parameters.py`, `parameter_overrides.json`, `.cache/parameter_preview`, rollback on build failure) |
| Phase E | `772c1f6` | Functional validation (`studio/functional.py`, `Design.functional_requirements`, wired into `studio/validate.py`) |
| Phase F | `13470f6` | Multipart assembly intelligence (`studio/assembly.py`, `assembled_dimensions_mm` vs `printable_dimensions_mm`, per-component `print_orientation`) |
| Phase G | `b170ae5` | Spatial printability analysis (`studio/printability.py`, `reports/printability.json`, 3D viewer `Box3Helper` focus) |
| Phases H & I | `bb3c0b2` | WebUI dynamic CAD parameter editor, revision history, artifact stage badges (`studio/serve.py`, `studio/static/index.html`, `studio/static/viewer.js`) |
| Phase J | `61adb50` | Four CPU-verified demo projects (`modular_enclosure`, `adjustable_device_stand`, `display_sculpture_base`, `modular_organizer`) built at `final` quality |
| Addenda 1 & 2 | `bed97e4` | Read-only H2D printer intelligence (`studio/printer_intelligence.py`), purpose-driven planner (`studio/planner.py`, `studio/intent.py`), `#printerCard` WebUI dashboard |

## Architecture Highlights

- **CAD Feature Library (`components/library.py`)**: `heat_set_insert_boss`, `captive_hex_nut_pocket`, `counterbored_hole`, `countersunk_hole`, `sliding_dovetail`, `keyed_alignment_pin`, `keyed_alignment_socket`, `structural_rib`, `structural_gusset`, `support_conscious_chamfer`, `removable_enclosure_lid`, `snap_fit_connector`, and `modular_assembly_interface`.
- **Non-Destructive Parameter Overrides (`studio/parameters.py`)**: Ordinary edits update `parameter_overrides.json` without rewriting `src/design.py`, validate ranges/steps/constraints before building, preview under `.cache/parameter_preview`, and roll back overrides on failure.
- **Functional & Assembly Validation (`studio/functional.py`, `studio/assembly.py`)**: Checks hole/socket geometry, mating clearances, unintended interference, alignment, and per-component print envelopes independently of assembled bounding boxes.
- **H2D Printer Intelligence (`studio/printer_intelligence.py`)**: Read-only telemetry normalization (never sends printer-control commands, never requires Developer Mode, strips credentials before saving `.cache/printer_config.json`), explicit provenance (`reported`, `manually_configured`, `unavailable`, `stale`), build-plate fallback requiring user selection, inventory-aware material matching without unsafe substitution, dual-nozzle routing (`bambu_assignment_verified: False` until sliced), and prepared-project hardware rechecks.
- **Purpose-Driven Design & Manufacturing (`studio/planner.py`)**: Jointly plans geometry and print settings from `DesignBrief` intended-use fields, preserves user calibration profiles, compares up to 3 bounded slicing alternatives, supports a `structural_simulation` hook, and strictly separates `geometric_improvements`, `engineering_estimates` (`load_rating: "unverified"`), `slicer_verified_settings`, and `physical_test_evidence`.

## Verification Status

### CPU-Verified (Cloud VM)
- Full `pytest` suite: **139 passed, 1 skipped** in `169.79s` (the 1 skip is `tests/test_track3b.py::test_original_pixal3d_fixture_regression` due to absent local Pixal3D GLB).
- Real headless Microsoft Edge WebGL + Playwright verification (`tests/test_track5b_webui.py`): parameter editor, preview/apply/rollback, revision restore, artifact stage badges, and `#printerCard` H2D planning.
- All 4 Phase J demo projects built at `final` quality and visually inspected via `previews/contact_sheet.png`.
- All H2D telemetry, material recommendation, dual-nozzle routing, and slicing optimization tests run against **mocked/synthetic payloads** and **mocked/analytical slicer runners**.

### Workstation-Pending (Requires Local Hardware / Software)
The following cannot be verified in the cloud VM and must be run on the RTX 5080 workstation via `.\.venv\Scripts\python.exe -m benchmarks.workstation_validation`:
1. Live Ollama vision model inference and 24-case visual benchmark scoring.
2. Live ComfyUI + `TRELLIS.2` / `Pixal3D` / `FLUX.2 Klein` GPU generation and VRAM handoff.
3. Live Bambu Studio headless slicing (`SLICE_VERIFIED`) and dual-nozzle assignment verification.
4. Live local read-only H2D MQTT / Home Assistant telemetry sync.
5. Physical test prints for dimensional fit, overhang/support behavior, and load/durability validation.
