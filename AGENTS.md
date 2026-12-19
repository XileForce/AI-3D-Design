# Agent guide

This folder is an intelligent parametric CAD, generative 3D, and hybrid design studio for a Bambu Lab H2D on Windows. The person using it describes parts or sculptures in conversation. You design, preview, validate, slice, and export them. They should never have to open traditional CAD, Blender, or ComfyUI node graphs.

Units are millimeters. `build123d` 0.14 is the parametric CAD kernel. `TRELLIS.2` Balanced is the provisional everyday generative default, with `Pixal3D` equally supported. `FLUX.2 Klein 4B FP8` handles local text-to-image and reference editing.

The studio now supports **Track 5 Visual Intelligence & Real-World Design Quality** (`studio/vision.py`, `studio/preview.py`, `studio/critic.py`, `studio/corrector.py`, `studio/multicolor.py`, `studio/outcomes.py`, and `studio/jobs.py`).

## Layout

| Path | Role |
| --- | --- |
| `projects/<name>/src/design.py` | Editable parametric CAD model. Parameters live at the top. |
| `projects/<name>/references/` | Photos, sketches, and generated reference images. |
| `projects/<name>/candidates/` | Independent Best-of-N candidates before selection. |
| `projects/<name>/previews/` | PNG views, `contact_sheet.png`, and `manifest.json` for the browser viewer. |
| `projects/<name>/exports/step/` | STEP for exact CAD geometry. |
| `projects/<name>/exports/stl/` | Binary STL per printable part. |
| `projects/<name>/exports/3mf/` | 3MF for Bambu Studio (including sliced `.3mf` from `studio slice`). |
| `projects/<name>/reports/` | Validation, repair fidelity, slice report, dimensions, and print sheet. |
| `projects/<name>/archive/` | Previous published revisions, `failed/`, and `review/` candidates. |
| `projects/samples/` & `projects/demos/` | Verified CAD and hybrid demonstration designs. |
| `components/` | Shared features (`features.py`) and fastener helpers (`fasteners.py`). |
| `printer/` | H2D limits, Studio filament profiles, and FDM guidelines. |
| `studio/` | Intent routing, CAD pipeline, ComfyUI clients, repair, slicer, and viewer. |

A rebuild writes a new revision into `archive/` when published. Never delete archives to "clean up."

## Commands

Run from the repo root in PowerShell using `.venv`:

```powershell
.\.venv\Scripts\python.exe -m studio.cli doctor
.\.venv\Scripts\python.exe -m studio.cli new lamp-bracket
.\.venv\Scripts\python.exe -m studio.cli build lamp-bracket --quality final --force
.\.venv\Scripts\python.exe -m studio.cli generate dragon --model trellis2 --quality balanced --image ref.png --height-mm 180
.\.venv\Scripts\python.exe -m studio.cli slice dragon --supports
.\.venv\Scripts\python.exe -m studio.cli view dragon
.\.venv\Scripts\python.exe -m studio.cli open dragon
```

`open` launches Bambu Studio on the published manufacturing file (`3mf` or `stl`) only when `project.json` passes live checksum, validation, and fidelity checks. It never starts a print. `slice` runs headless Bambu Studio slicing with resolved inherited H2D presets and verifies actual G-code and layer counts before marking `SLICE_VERIFIED`.

## Intelligent Design Routing (`studio/intent.py`)

Do not force every request through `src/design.py`, and do not route functional parts to generative AI just because an image was attached:

- **Parametric CAD (`build123d`):** Mounts, brackets, enclosures, organizers, replacement parts, threads, mechanical assemblies, geometric sculptures.
- **Generative AI (`TRELLIS.2` / `Pixal3D` + `FLUX.2 Klein`):** Figurines, creatures, character sculptures, realistic busts, complex organic shapes. Uses native ComfyUI `RemeshMesh(sign_mode="solid")` + `DecimateMesh` + `MeshSmoothNormals`.
- **Hybrid (`studio/hybrid.py`):** Artistic geometry paired with exact functional interfaces (e.g., dragon sculpture on a keyed hexagonal CAD base, or themed controller stand). Keep the mesh as a mesh and the functional interface in CAD; never convert high-poly meshes into STEP solids.
- **Existing mesh modification (`studio/meshops.py`):** Resize, rotate, or re-repair stored assets without rerunning neural inference.

## Quality Modes & CAD Standards

Translate user-facing modes (`quick`, `standard`, `exceptional`) into backend settings.
- For CAD: prioritize intentional proportions, consistent corner radii, clean component alignment, integrated features, and FDM printability. Avoid random fillets or excessive bulk.
- Never invent fit-critical dimensions for functional parts; ask only for missing critical sizes. Choose ordinary defaults (2.4 mm walls, 0.4 mm bed chamfer, 0.25 mm sliding clearance) and state them.
- For conversational revisions, classify scope (`parametric_change`, `deterministic_mesh_change`, `artistic_change`, `manufacturing_change`) so unchanged features are preserved.

## Validation, Fidelity, Visual Review & Slicing

- **Manufacturing eligibility** (`readiness`), **Design fidelity** (`design_fidelity_status`), and **Visual Review** (`studio/critic.py`) are independent gates. `UNACCEPTABLE_RECONSTRUCTION` blocks publication; `REVIEW_REQUIRED` preserves the candidate under `archive/review/` without silently overwriting `exports/`.
- Never claim visual inspection unless neutral clay renders (`studio/preview.py::render_evaluation_views`) were actually inspected by the local vision critic (`studio/vision.py`) or Cursor vision.
- Use bounded closed-loop correction (`studio/corrector.py`) with allowlisted actions and preserve superior previous candidates when a correction regresses.
- `studio/slicer.py` resolves inherited H2D machine/process/filament presets, uses recoverable slice transactions (`publish_slice_transaction`), and verifies generated G-code before setting `SLICE_VERIFIED`. Multi-material requests without verified multi-material slicing must report `MANUAL_BAMBU_STUDIO_PREPARATION_REQUIRED` or `REQUESTED_MATERIAL_ASSIGNMENT_UNVERIFIED`—never silently substitute PLA.
- Never send a print job to the printer, and never call remote/paid generation APIs (`Meshy`, `Tripo`, `Hunyuan` cloud).

## Presentation

Present completed designs concisely for non-CAD users: preview, short description, physical dimensions, recommended material & nozzle, important manufacturing notes (e.g. supports needed), viewer link (`http://127.0.0.1:8765/`), and artifact path. Distinguish `verified`, `estimated`, `SLICE_VERIFIED`, and `assumption`.

## Track 5B Modules

- `components/library.py`: shared parametric CAD feature library (`FeatureResult`, `evidence_class="geometric"`, `load_rating="none"`).
- `studio/parameters.py`: non-destructive `parameter_overrides.json` editing, preview cache, and rollback.
- `studio/functional.py` & `studio/assembly.py`: functional mating/clearance checks and per-component print-oriented exports.
- `studio/printability.py`: spatial printability risk analysis (`reports/printability.json`) with 3D viewer bounding-box focus.
- `studio/printer_intelligence.py` & `studio/planner.py`: read-only H2D telemetry normalization, inventory-aware material matching, dual-nozzle routing, and purpose-driven manufacturing planning. See `docs/TRACK5B.md`.

## Track 6B DfAM & Cursor-to-WebViewer Workflow

- **Support policy (`studio/intent.py`, `studio/planner.py`, `studio/slicer.py`):** Preserve `support_policy` (`automatic`, `prefer_support_free`, `strict_support_free`, `dedicated_support_material`) end-to-end. Under `strict_support_free`, verify `enable_support == "0"` and `support_extrusion_segments == 0` in actual G-code toolpaths (`inspect_gcode_toolpaths`).
- **Material-aware printability & orientation (`studio/printability.py`, `studio/orient.py`):** Use `MATERIAL_OVERHANG_LIMITS_DEG` (angle from horizontal: `0 deg` flat, `90 deg` vertical), localized socket/pocket ray probing, `horizontal_lip` / `printable_bridge` / `shallow_overhang` / `floating_region` classification, and planar-face orientation clustering.
- **H2D plate layout & adaptive surface finishing (`studio/layout.py`, `studio/planner.py`):** Enforce H2D single/dual nozzle X reach, `wrapping_exclude_area`, and sequential `by object` clearance (`96.0 mm` radius / `47.4 mm` rod height). Apply adaptive ironing (`ironing_type`), clumping detection (`enable_wrapping_detection`), beam interlocking (`interlocking_beam`), and Arachne/Classic walls without overwriting calibrated preset parameters.
- **Recommended Cursor-to-WebViewer flow:** Design or revise functional CAD in Cursor (`src/design.py` followed by a final build with automatic preparation), or generate/approve organic & replica meshes in the WebViewer (`http://127.0.0.1:8765/`), enforcing dimensional acceptance (`studio/specs.py`, `studio/candidates.py`), advisory-only visual critique until qualified, and live H2D Home Assistant telemetry sync (`%APPDATA%\AI-3D-Design\printer_credentials.json`). See `docs/TRACK6B.md`.

## Track 6C manufacturing

For ordinary requests use `studio.orchestrator.execute_design_request` with the complete brief and default preparation enabled. For existing CAD or hybrid source run `studio.cli build NAME --quality final`. For a manufacturing-only change use `studio.cli slice NAME --support-policy prefer_support_free` with the requested material, policy and nozzle. Keep accepted geometry through manufacturing-only changes. The WebViewer plan is an estimate until Slice or candidate approval completes.

Check the current slice source checksum, effective settings, warnings, layout and toolpaths. Resolve review findings in `reports/manufacturing_plan.json` before describing strict support-free eligibility. Recheck the prepared project against current hardware and inventory. Never send a print job. See [Track 6C](docs/TRACK6C.md) for the tested scope and limitations.

## Track 7 manufacturing optimization

Ordinary preparation still uses the Track 6C strategy. That is the safe default until `scripts/Validate-Track7.ps1` has been run on the H2D workstation. Adaptive Pareto Manufacturing Search is available with `studio.cli optimize NAME --engine apms` or the viewer engine selector. It does not replace the Track 6C strategy, and it does not claim a global optimum or a measured material property.

Do not write speculative process overrides. Temperature, flow, pressure advance and shrinkage stay on the profile or an explicit calibration. Manufacturing effort (`quick`, `standard`, `exceptional`) is independent of artistic `quality_mode`. See [Track 7](docs/TRACK7.md).

Track 7A hardens adaptive search (`7a.apms.1` in `studio/optimizer/search.py`). A verified slicer flag is not a substitute for `verify_applied_settings` and a toolpath count. Track 7E restored Track 6C as the production default after an independent audit of the fresh Track 7D.3 release population. Hybrid stays selectable with `--engine hybrid`. Historical influence stays off unless a caller enables it. See [Track 7E](docs/TRACK7E.md).

## Track 7D Adaptive Hybrid Manufacturing & Track 7D.2 Quality Contracts

Adaptive Hybrid Manufacturing (`7d2.ahm.1`, `engine="hybrid"`) adds immutable Manufacturing Quality Contracts (`studio/optimizer/quality_contract.py`), independent on-disk artifact and calibration evidence collection (`studio/optimizer/evidence_collector.py`), atomic publication records (`studio/revisions.py`), quality-aware historical filtering (`studio/optimizer/history.py`), geometry-aware opportunity assessment (`studio/optimizer/opportunity.py`), cost-sensitive routing (`studio/optimizer/value.py`), batch production economics (`studio/optimizer/economics.py`), actual Bambu Studio subprocess telemetry (`studio/slicer_telemetry.py`), and Track 8 physical outcome schemas (`studio/physical_outcomes.py`). See [Track 7D.2](docs/TRACK7D2.md).

### Permanent Evidence & Quality Engineering Rules

1. Successful evidence cannot be inferred solely from the presence of an identifier.
2. Checksum comparison requires independently observed values recomputed from disk.
3. Empty mandatory evidence populations cannot pass.
4. Qualification fault injection must cover evidence collection end-to-end upstream of the collector.
5. Applied settings verification cannot replace complete manufacturing quality contract and requirement verification.
6. Historical retrieval alone cannot establish learning effectiveness.
7. Manufacturing improvements must disclose material quality trade-offs (e.g., removing ironing).
8. Physical quality cannot be claimed solely from slicing outcomes.
9. Production promotion must match the exact independently qualified policy.

## Track 8A physical print feedback

`studio/experience/` records physical attempts, photographs, measurements, and advisory diagnoses in a local SQLite store. It does not start a print or change calibration. Slicer verification stays out of physical-success counts. See `docs/TRACK8A.md`.

## Track 8B observation

`studio/observation/` and `studio/inspection/` add read-only H2D status, capture policy, and advisory image checks. They do not control the printer or load vision weights during a deferred session. Track 6C stays the production default. See `docs/TRACK8B.md`.

## Track 8C.1 evidence integrity contract

1. **No hardcoded acceptance booleans:** Report generators and auditors must never hardcode `*_verified: True`, `*_passed: True`, or literal assessment strings.
2. **Three-layer separation:** Execution producers emit typed receipts (`studio/evidence/`), storage keeps immutable redacted JSONL receipts on disk, and `benchmarks/track8c1/independent_audit.py` evaluates gates without invoking producers.
3. **Strict execution class separation:** Never promote `UNIT_TEST`, `SYNTHETIC`, or `REPLAY` evidence to satisfy `LIVE_TELEMETRY`, `LIVE_CAMERA`, `LOCAL_MODEL_INFERENCE`, `REAL_SLICER`, or `PHYSICAL_MANUFACTURING` gates.
4. **Disk checksum verification:** Artifacts referenced by receipts must be re-hashed from disk before acceptance.
5. **Complete denominators:** Always include failed, blocked, and unavailable jobs in denominators; never silently drop them.
6. **Mandatory negative acceptance:** Run `.\.venv\Scripts\python.exe -m studio.cli verify evidence --negative` and require all mutations to be detected.
7. **Production safety defaults:** Keep production engine `Track 6C`, historical influence disabled, printer access read-only, and visual inspection advisory unless independently promoted.

## Track 8C.2 independent verification contract

1. Claims must be backed by actual typed executions. Self-reported booleans, presence-only fields, inferred identifiers, and unchecked summary claims never establish capability success.
2. Independently verify acceptance with `studio.cli verify` before claiming a capability, campaign, or production promotion. Audit-only mode is a reporting mode and is not evidence correction.
3. Use typed semantic contracts and strict validation: booleans are not integers, integers are not booleans, bytes are not strings, null is not zero, and NaN or infinity is not a measurement.
4. Reconcile complete logical-job populations exactly, including failed, blocked, unavailable, skipped, rejected, retried, and unaccounted work in the denominator. Retries must not inflate independent completion or success counts.
5. Enforce relevant scoped source fingerprints, runtime/configuration identity, campaign isolation, protocol chronology, and artifact checksums recomputed from disk.
6. Maintain mandatory negative acceptance, deterministic adversarial mutations, verifier source mutation testing, property-based invariants, and final cross-field challenges. A verifier crash is never counted as mutation detection.
7. Classify evidence honestly as `UNIT_TEST`, `INTEGRATION_TEST`, `SYNTHETIC`, `REPLAY`, `LIVE_TELEMETRY`, `LIVE_CAMERA`, `LOCAL_MODEL_INFERENCE`, `REAL_SLICER`, or `PHYSICAL_MANUFACTURING`; never substitute a weaker class for a stronger requirement.
8. Distinguish smoke tests, probes, single-frame inference, synthetic benchmarks, and full qualification explicitly. Successful smoke evidence is a narrow finding, not population completion.
9. Never promote a production engine, optimizer, vision capability, manufacturing policy, or safety default solely from benchmark summaries or self-generated challenge results.
10. Fast core regression command: `.\.venv\Scripts\python.exe -m pytest tests/evidence/ tests/test_track8c1_evidence.py tests/test_track8c1_queue.py -q`.
