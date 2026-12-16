# Track 5C — Unified Printer-Aware Manufacturing and Multi-View References

Baseline: `281c10c052b58963f7358ff286a430e7636a7d87`

This track connects the purpose-driven planner to the design brief, CAD handoff, slicer settings, and prepared-project check. It also adds a real multi-view reference contract for Pixal3D. It does not add another generative model.

## Manufacturing integration

`DesignRequest` and `DesignBrief` now carry the same intended-use fields: purpose, loads and load direction, impact, flexibility, temperature, outdoor exposure, accuracy, surface, lifespan, material and color preferences, time and filament limits, the manufacturing objective, loaded-filament-only, and whether a hardware change is acceptable. `brief_from_request` copies them. `persist_design_brief` writes `reports/design_brief.json` and keeps the previous brief.

Canonical objectives are `automatic`, `strength`, `visual_quality`, `precision`, `balanced`, `fastest`, and `minimum_material`. Aliases such as `fastest_acceptable` and `maximum_visual_quality` map to those names. Any other name raises `ValueError`. Automatic infers precision, visual quality, strength, fastest, minimum material, or balanced from the brief. It does not turn an unknown name into balanced.

`plan_purpose_driven_manufacturing` runs before a CAD build. A strength or precision request that the current `design.py` does not implement, and that has no matching parameter, returns `needs_cad_agent` with the feature-library functions and acceptance criteria. If the design already declares `gusset_thickness_mm`, `wall_loops`, or a clearance parameter, that value is applied through `parameter_overrides.json` and the part is rebuilt. The planner does not rewrite arbitrary CAD.

Strength plans keep at least four walls and gyroid infill. They are not thinned to print faster. Visual-quality plans use a 0.12 mm layer and lower infill. A 0.2 mm nozzle is proposed only when it is installed or the user accepts a hardware change. Variable layer height can be proposed. It is marked applied only when the sliced 3MF actually contains it.

## Settings that are applied

Supported project overrides, when the matching H2D preset exists:

- Layer height, and only a height listed for that nozzle
- Wall count
- Top and bottom shell counts
- Infill density and pattern
- Seam position
- Brim
- Support on/off and support type

These are written into the resolved process profile and must appear in the sliced 3MF (`Metadata/process_overrides.json` or `Metadata/project_settings.config`). A setting that exists only in the plan JSON is not treated as applied.

## Settings that are not applied

- Nozzle temperature, flow ratio, pressure advance, and shrinkage are not invented and are not written over a calibration profile.
- A saved calibration profile is referenced and left unchanged. `calibration_applied_as_override` stays false. Global Bambu user profiles are not edited.
- Variable layer height is unsupported until a sliced project contains it.
- An exact requested filament preset is not replaced with PLA. If the preset is missing, resolution fails.

## Estimates

The old 45-minute / 28-gram formula is gone. Without a verified slice, time and filament are `unavailable`, or a mesh-volume figure is returned with `authoritative: false` and a written uncertainty. That figure is never selected. If every candidate misses a hard limit, or none is verified, the result is `constraints_unmet` or `verification_unavailable` and `selected` is null.

## Printer telemetry

`fetch_printer_telemetry` reads one configured source:

1. Direct local MQTT, subscribe only, to `device/<serial>/report` on port 8883. It does not publish. Credentials live in `%APPDATA%\AI-3D-Design\printer_credentials.json`, not in the repo. `paho-mqtt` is optional.
2. Home Assistant, a single GET of one entity. The token stays in that same credentials file.
3. Manual configuration.
4. A fixture file for cloud tests.

A later message that omits a nozzle or tray does not erase a known value. Missing left/right routing stays unknown. Submitted, manual, and fixture results set `connection_verified` to false. Only a successful direct or Home Assistant read sets it true.

Material choice uses the filament variant, requested color, nozzle hardness, an explicit AMS-compatibility flag when the spool has one, remaining grams, and inventory freshness. Unknown remaining quantity is not treated as enough. A different polymer is not substituted for a requested one. Unsuitable loaded filament produces `status: blocker`. Temperature and impact comments cite profile guidance and are not certifications.

## Prepared projects

`reports/prepared_project.json` records the geometry revision and checksum, printer snapshot, nozzles, filament, calibration reference, process overrides, slicer version, sliced checksum, and verification. Older records stay in `reports/prepared_history/`. Open Prepared runs `recheck_prepared_project` first. A nozzle, plate, stale-inventory, or missing-filament mismatch is reported and the old project is not opened. Nothing starts a print.

The same configuration is what CLI `slice` uses when `reports/manufacturing_config.json` exists (`--ignore-plan` skips it), what the WebUI plan uses, and what orchestration passes into `slice_artifact`.

Changing only the manufacturing objective on an existing project updates the plan and does not regenerate geometry.

## Multi-view references

Official ComfyUI `Pixal3DMultiViewConditioning` (`comfy_extras/nodes_trellis2.py`) expects optional square images named `front`, `left`, `back`, and `right`. Azimuths are 0, 90, 180, and 270 degrees, elevation 0, Z-up. Synthesized rigs use a 20 degree horizontal FOV. The checkpoint name used for that graph is `pixal3d_multiview_int8_convrot.safetensors`. DINOv3, the TRELLIS.2 shape VAE, and the existing single-image Pixal3D and TRELLIS.2 checkpoints stay in use. The single-image `Pixal3DConditioning` graph is unchanged.

`studio/multiview.py` chooses an informative three-quarter view instead of a straight-on front view, especially for vehicles. Quick mode asks for one informative view. Standard and Exceptional ask for the four cardinal views when the subject is a vehicle, creature, bust, or character, and for native multi-view only when the node and checkpoint are both present. Otherwise the label is `independent_single_view_candidates`, which is explicitly not multi-view geometry reconstruction. A three-quarter image cannot be placed in a cardinal slot.

Reference records keep every image, its view label, camera, checksum, and whether it is a supplied photograph or a synthesis. Supplied photographs are the factual source. Synthesized hidden surfaces are not marked as verified geometry. Consistency checks compare framing and can call the visual critic. Known length, width, height, and wheelbase are acceptance criteria only when supplied. Matching length alone is not an accurate reconstruction. Missing dimensions are not invented.

`benchmarks` are not run here. `benchmark_template()` lists the 1967 Camaro, fantasy creature, and character bust under single front, single three-quarter, and native multi-view. Every condition is `not_executed`.

FLUX master-then-edit and turnaround-sheet prompts are both described. Neither is treated as the better method.

## Verification in this cloud VM

Full suite: **148 passed, 1 skipped** in 158.19 seconds. The skip is still `tests/test_track3b.py::test_original_pixal3d_fixture_regression` because the local Pixal3D GLB fixture is absent.

Covered with fixtures, not a printer or a GPU:

- Strong bracket: gusset parameter applied, feature present, sliced 3MF contains the requested walls, infill, and layer height, load rating unverified.
- Decorative plan: 0.12 mm layers, lower infill, variable layer height not marked applied.
- Precision plan: clearance and calibration reference without writing calibration overrides.
- Inventory: color match, short spool, stale inventory, missing ASA, omitted nozzle retained, unknown routing left unassigned, fixture not marked live.
- Impossible time and filament limits: `constraints_unmet`, nothing selected.
- Nozzle changed after preparation: Open Prepared refuses and does not open the file.
- WebUI plan text includes the purpose and the objective (headless Edge).
- Multi-view graph construction, capability detection, and the benchmark template.

`studio.cli doctor` still reports Bambu Studio missing. That is expected here.

## Still required on the RTX 5080 workstation

- Live Ollama, ComfyUI, TRELLIS.2, Pixal3D, and FLUX runs, including a real `Pixal3DMultiViewConditioning` job once `pixal3d_multiview_int8_convrot.safetensors` is installed.
- Comparison of master-then-edit against a turnaround sheet.
- The Camaro, creature, and bust benchmark measurements, including peak VRAM and RAM.
- Live Bambu Studio slicing and confirmation that exported 3MF metadata matches the plan.
- A read-only MQTT or Home Assistant sync against the physical H2D, then a hardware-change recheck.
- A physical print before any fit, strength, or durability claim.

No live multi-view generation, live slice, or live printer connection was marked successful in this environment.
