# AI 3D design studio

This is a local workshop for designing parts and then printing them on a Bambu Lab H2D. You describe the object in Cursor. The studio builds it, checks the geometry, and writes files Bambu Studio can open. It does not start the printer.

You do not need to learn a CAD program. You do not need to operate the ComfyUI node graph for a normal design.

## Track 6C manufacturing

For ordinary requests use `studio.orchestrator.execute_design_request` with the complete brief and default preparation enabled. For existing CAD or hybrid source run `studio.cli build NAME --quality final`. For a manufacturing-only change use `studio.cli slice NAME --support-policy prefer_support_free` with the requested material, policy and nozzle. Keep accepted geometry through manufacturing-only changes. The WebViewer plan is an estimate until Slice or candidate approval completes.

Check the current slice source checksum, effective settings, warnings, layout and toolpaths. Resolve review findings in `reports/manufacturing_plan.json` before describing strict support-free eligibility. Recheck the prepared project against current hardware and inventory. Never send a print job. See [Track 6C](docs/TRACK6C.md) for the tested scope and limitations.

## Track 7 adaptive preparation

The shared optimizer is `studio.optimizer`. Track 6C remains the engine used by an ordinary slice. Ask for adaptive search only when you want it:

```powershell
.\.venv\Scripts\python.exe -m studio.cli optimize dragon --engine apms --effort standard --objective fastest
.\.venv\Scripts\python.exe -m studio.cli optimize-cancel dragon
.\.venv\Scripts\python.exe -m studio.cli knowledge show PETG
.\scripts\Validate-Track7.ps1
```

Adaptive search is not promoted for everyday printing until the workstation harness has been run against the installed Bambu Studio. It does not start a print. See [Track 7](docs/TRACK7.md).

## What is on this computer

The studio was set up on Windows 11 with an NVIDIA RTX 5080 (16 GB), a local ComfyUI Desktop, and Bambu Studio. ComfyUI 0.49.0 is already installed and is reused. Model weights stay in ComfyUI's own folder. They are not copied into this repository.

Installed local 3D weights:

- `pixal3d_int8_convrot.safetensors`
- `trellis_2_int8_convrot.safetensors`
- `trellis_2_shape_vae_bf16.safetensors`
- `trellis_2_texture_vae_bf16.safetensors`
- `dino_v3_L_naf_fp32.safetensors`
- `birefnet.safetensors`
- `moge_2_vitl_normal_fp16.safetensors`

Local FLUX.2 Klein 4B FP8 can generate and edit reference images. Keep simulated views distinct from photographs. The studio does not call Meshy, Tripo, or other paid generation APIs.

Hunyuan3D is not installed as a local model. The Hunyuan 3.6 nodes in ComfyUI are remote services, and this studio does not call them.

## One-time setup

The Python environment is already in `.venv`. From the project folder in PowerShell:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m studio.cli doctor
```

Doctor checks the CAD kernel, a test thread, and that Bambu Studio can be found. It also reports whether ComfyUI is answering on `127.0.0.1:8188`. ComfyUI being closed does not fail the CAD check.

If Bambu Studio is not in `C:\Program Files\Bambu Studio`, set `BAMBU_STUDIO_EXE` to the full path of `bambu-studio.exe`, or create `printer/local.json`:

```json
{ "bambu_studio": "D:\\Apps\\Bambu Studio\\bambu-studio.exe" }
```

That file is ignored by git.

## Start a design

In Cursor, say what you want in normal language, including the size that matters. Example: "A wall hook, 80 mm wide, for a 4 mm screw, in PETG."

The agent writes `projects/<name>/src/design.py`, builds it, and shows you pictures. Useful commands, if you want to run them yourself:

```powershell
.\.venv\Scripts\python.exe -m studio.cli new wall-hook
.\.venv\Scripts\python.exe -m studio.cli build wall-hook --quality final
.\.venv\Scripts\python.exe -m studio.cli view wall-hook
```

`view` opens http://127.0.0.1:8765/ on this computer only. Drag to rotate, scroll to zoom, right-drag to pan. The sliders explode the assembly and cut a section.

Quality levels:

| Name | Use |
| --- | --- |
| `draft` or `fast` | Quick look. Coarser mesh. |
| `balanced` | Everyday check. |
| `final` or `maximum` | The files to keep. Finer mesh and larger pictures. |

`draft` and `final` are the original CAD levels. `balanced` is in between. A higher setting makes a smoother file. It does not make a weak shape strong.

## Look at a design that already exists

```powershell
.\.venv\Scripts\python.exe -m studio.cli view rounded_tray
```

The sample designs are `rounded_tray`, `mounting_bracket`, `lidded_enclosure`, `grip_pull`, and `swivel_clevis`.

## Ask for a change

Say what to change, and the size if the change has one. "Make the tray 20 mm taller" is enough. "Make it bigger" is not, if the new size matters.

The agent edits the design, builds again, and reads the new pictures and the validation report. The previous published files are copied under `projects/<name>/archive/<revision>/` before the new ones replace them.

## Open or slice a model in Bambu Studio

```powershell
.\.venv\Scripts\python.exe -m studio.cli slice wall-hook
.\.venv\Scripts\python.exe -m studio.cli open wall-hook
```

`slice` runs Bambu Studio headlessly with resolved inherited H2D presets, verifies generated G-code and layer counts, extracts print time and filament estimates, and marks the project `SLICE_VERIFIED`. `open` launches Bambu Studio on the published manufacturing file (`3mf` or `stl`) only when live checksum, validation, and fidelity checks pass. Neither command starts a print.

## What the validation states mean

The state is in `project.json` and at the top of `reports/validation.json`.

| State | Meaning |
| --- | --- |
| `DRAFT` | The project exists. Nothing is published. |
| `GENERATED` | A mesh or solid exists and has not passed validation. |
| `VALIDATION_PENDING` | A build is in progress in a staging folder. |
| `VALIDATION_FAILED` | A required check failed, or a critical check did not run. The last good export is left in place. |
| `VALIDATED_WITH_WARNINGS` | Required checks passed. Read the warnings. They are often estimates. |
| `GEOMETRY_VALIDATED` | Required checks passed with no warnings. |
| `SLICE_VERIFIED` | Bambu Studio actually sliced this file and that result was recorded. |
| `PHYSICALLY_TESTED` | You recorded a measurement or a print of this revision. |

None of these states mean the part is strong, food-safe, or guaranteed to print. A watertight mesh is not a structural test. Hole sizes still need a test print.

A check is `verified` when it comes from the solid or an exact boolean, `estimated` when it is a sample (wall thickness, overhangs, clearances), `skipped` when it did not run, or `assumption` when the studio cannot prove it. A skipped critical check is a failure, not a pass.

Failed builds are kept in `archive/failed/<revision>/` so they can be inspected. They do not replace `exports/`.

## Restore an older revision

```powershell
.\.venv\Scripts\python.exe -m studio.cli compare wall-hook
.\.venv\Scripts\python.exe -m studio.cli restore wall-hook 20261214T120000-abcd1234-ef567890
```

Use the folder name `compare` prints. Then build again. The copy taken just before the restore is also under `archive/`.

## A figurine from a picture or description

ComfyUI must already be running (the desktop app is enough). It stays on localhost.

```powershell
.\.venv\Scripts\python.exe -m studio.cli generate dragon --model trellis2 --quality balanced --image C:\path\to\reference.png --height-mm 180 --seed 1
.\.venv\Scripts\python.exe -m studio.cli generate dragon --prompt "a detailed medieval dragon statue" --height-mm 180
```

`--model trellis2` is the provisional everyday generative default (`--model pixal3d` is equally supported). Workflows run geometry-only inference with ComfyUI's native solid remeshing (`RemeshMesh`), decimation, and normal smoothing (`final`/`maximum` also supports `1536` geometry upsampling on the RTX 5080). Local text-to-image uses `FLUX.2 Klein 4B FP8`.

The original file is copied into `generations/<revision>/` and is not modified. A print STL is published only when the repaired mesh passes manufacturing checks at the height you asked for. A failed repair is kept under `archive/failed/` and does not replace the last good STL.

Without `--height-mm` there is no print file, because the generated mesh has no trustworthy unit. Changing the height later scales the stored mesh. It does not run the neural model again.

```powershell
.\.venv\Scripts\python.exe -m studio.cli repair dragon --source generations/<revision>/input.glb --y-up --height-mm 200
```

`--y-up` rotates a glTF once, from Y-up to Z-up. Leave it off for an STL or a mesh that was already converted. If the project has more than one stored mesh, pass `--source`. The command does not guess by picking the first file name.

A text description is saved for you, and image generation is skipped when no local checkpoint is installed:

```powershell
.\.venv\Scripts\python.exe -m studio.cli generate dragon --prompt "a stocky dragon standing on four legs"
```

## An artistic mesh plus an exact part

Keep the figurine as a mesh. Model the base, holes, and pins in `src/design.py` with build123d. `studio/hybrid.py` can union or subtract a tessellated CAD solid and a mesh. The STEP file stays the editable CAD. The mesh is not converted into a huge STEP solid and then called parametric.

## Troubleshooting

- **Build says validation failed.** Open `reports/last_failure.json`. The files in `exports/` are still the previous success if there was one.
- **Open is refused.** The design changed and has not been rebuilt, or validation failed. Rebuild, or use `--diagnostic` only to look.
- **The viewer is blank.** Run `studio view <project>` again. The page only serves files for the active project, from this computer.
- **ComfyUI errors.** Leave the desktop app running. Doctor prints whether port 8188 answers. A CUDA out-of-memory message means the job was too large for 16 GB. Use `--quality draft`. The studio does not automatically submit the job a second time.
- **Bambu Studio is not found.** Set `BAMBU_STUDIO_EXE` or `printer/local.json` as above.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_foundation.py -q
.\.venv\Scripts\python.exe -m pytest tests/test_samples.py -q
.\.venv\Scripts\python.exe -m pytest -q
```

`test_foundation.py` is the fast set: cache, failed builds, mesh repair, and the rule that ComfyUI is not contacted off this machine. `test_track3.py` checks that a failed mesh publish and a crashed publication leave the previous files in place. `test_samples.py` rebuilds the five CAD samples at draft quality. Nothing in the default tests starts a print or a GPU generation.

`studio benchmark` prints the GPU name. It does not download weights or run a model. The pictures in `benchmarks/references/` are simple drawings made for this repo, with no third-party content.

One draft Pixal3D job was run locally against `benchmarks/references/01_figurine.png` (seed 1, 80 mm tall). ComfyUI prompt `10cf7d6c-d95e-47f6-b647-0f8c8c449c17` finished with status success. Server execution was 9.0 seconds after the model loaders, which were already cached. The GLB is about 11 MB. After scaling, the mesh was not watertight, so it was not marked print-ready. TRELLIS.2 was not run in that test.

## Licenses and what is not in git

- build123d, OCP, and the other Python packages are the versions pinned in `requirements.txt`. Their licenses are the upstream ones.
- ComfyUI is GPL-3.0. This studio talks to it over HTTP. It does not vendor ComfyUI.
- TRELLIS.2 weights and code are Microsoft's release. Read the license that shipped with the weights before any commercial use or redistribution.
- Pixal3D weights are Tencent ARC's release. Read that license the same way. The studio does not redistribute the weights.
- Three.js r160 in `studio/static/` is MIT. See `studio/static/THIRD_PARTY.txt`.

Model weights, the virtual environment, `printer/local.json`, and `projects/**/generations/` are not committed.

## Not finished

These are not done. They are not described as working:

- Automated Bambu Studio slicing, time, and filament estimates.
- Turning a photograph's texture into filament assignments. Preview colors are not nozzle assignments.
- Hunyuan3D as a local backend.
- Text-to-image. `models/checkpoints` is empty. A multi-gigabyte download was not started. Remote image APIs are not used.
- A manufacturing-ready file from the first Pixal3D run. That mesh was not watertight. See `docs/TRACK3.md`.
- Live TRELLIS.2 inference. The weights are installed. A job had not been run at the time of the Track 3 note.
- A full quality comparison of Pixal3D and TRELLIS.2 on the eight benchmark pictures. The pictures and the command exist. A scored run has to be started on purpose and was not part of the default tests.
- Physical calibration. The printer's real shrinkage is not guessed. Record a measurement yourself before using it to change a fit.

## Visual intelligence and Track 5 (2026)

- **Local Visual Critic (`studio/vision.py`, `studio/critic.py`):** Uses a local multimodal model (`qwen3.5:9b` via Ollama, sequential with FLUX/Pixal3D/TRELLIS.2) to inspect standardized neutral clay renders (`studio/preview.py::render_evaluation_views`) and compare candidates.
- **Bounded Corrective Iteration (`studio/corrector.py`):** Runs allowlisted improvements (`quick`: 0, `standard`: 1, `exceptional`: up to 3) and preserves the superior previous candidate if a correction regresses.
- **Reliability & Revisions:** Synchronized cancellation commit boundaries (`studio/jobs.py`), recoverable slice transactions (`publish_slice_transaction`), strict cache integrity, and structured natural-language dimension revisions (`"Make it 20 mm longer"`, `"Reduce its height by 10 mm"`, `"10% larger"`).
- **WebUI:** Includes Visual Review, Before & After Comparison, Print Outcome recording, and real job stage/elapsed-time reporting. See `docs/TRACK5.md` for full verification details.

## Track 5B: Precision CAD, Assemblies, H2D Printer Intelligence & Purpose-Driven Planning

- **Parametric Feature Library (`components/library.py`):** Heat-set insert bosses, captive hex nut pockets, counterbored/countersunk holes, sliding dovetails, keyed alignment pins/sockets, structural ribs/gussets, support-conscious chamfers, removable lids, snap-fit connectors, and modular assembly interfaces.
- **Non-Destructive Parameter Editing & WebUI Editor:** Live slider/numeric/enum/boolean parameter editing via `parameter_overrides.json`, preview cache, revision history restore, and spatial printability risk focus in the 3D viewer.
- **H2D Printer Intelligence & Purpose-Driven Planner (`studio/printer_intelligence.py`, `studio/planner.py`):** Read-only telemetry normalization, inventory-aware material matching, dual-nozzle routing, bounded slicing optimization, and strict separation of geometric improvements, unverified estimates, slicer-verified settings, and physical test evidence. See `docs/TRACK5B.md`.

## Track 6B: DfAM, Support Policy, Toolpath Verification & Cursor-to-WebViewer Workflow

- **Recommended Cursor-to-WebViewer Workflow:**
  1. Describe functional parts in Cursor (`src/design.py` -> `studio.cli build` -> `studio.cli slice`) or launch organic/replica jobs in the WebViewer (`http://127.0.0.1:8765/`).
  2. Select a canonical **Support Policy** (`automatic`, `prefer_support_free`, `strict_support_free`, `dedicated_support_material`) in Cursor or the WebViewer dropdown.
  3. Inspect localized DfAM findings (`studio/printability.py`: material-aware overhangs measured from horizontal, bridges vs horizontal lips, socket/pocket wall thickness) and dimensional acceptance (`studio/specs.py`, `studio/candidates.py`).
  4. Review advisory visual findings (unqualified critics never auto-approve or auto-reject), manually approve the candidate checksum in the WebViewer if desired, and slice headlessly in Bambu Studio with G-code toolpath inspection (`studio/slicer.py::inspect_gcode_toolpaths`), adaptive ironing, clumping detection (`enable_wrapping_detection`), and H2D nozzle-reach layout validation (`studio/layout.py`).
- **Live H2D Telemetry:** Read-only Home Assistant or direct LAN MQTT sync reads from `%APPDATA%\AI-3D-Design\printer_credentials.json` (never committed) and maps loaded filaments (e.g., `Generic PETG` in AMS Slot 1) to matching H2D presets. See `docs/TRACK6B.md`.

## Track 7D: Adaptive Hybrid Manufacturing & Experience-Based Optimization

- **Adaptive Hybrid Manufacturing (`7d.ahm.1`, `--engine hybrid`):** Combines Track 6C baseline reliability, opportunity assessment (`studio/optimizer/opportunity.py`), batch production economics (`--quantity`, `--urgency`, `--filament-cost-per-kg`), SQLite/JSONL historical warm starts (`studio/optimizer/history.py`, `studio/optimizer/similarity.py`), and actual subprocess telemetry (`studio/slicer_telemetry.py`).
- **Production Engine Default:** `PRODUCTION_ENGINE = "track6c"` remains the safe default. Track 7D.2 (`7d2.ahm.1`) adds immutable Manufacturing Quality Contracts (`studio/optimizer/quality_contract.py`), independent on-disk artifact and calibration evidence collection (`studio/optimizer/evidence_collector.py`), atomic `reports/publication_record.json` transactions, quality-aware historical filtering, and 20/20 end-to-end fault injection coverage; `hybrid` remains opt-in via `--engine hybrid` or `AI3D_MANUFACTURING_ENGINE=hybrid` (immediate rollback via `--engine track6c` or `AI3D_MANUFACTURING_ENGINE=track6c`). See `docs/TRACK7D2.md`, `docs/TRACK7D2_EVIDENCE_INTEGRITY.md`, `docs/TRACK7D2_MANUFACTURING_QUALITY_CONTRACT.md`, `docs/TRACK7D2_PRODUCTION_ASSESSMENT.md`, and `docs/TRACK8_PHYSICAL_LEARNING_READINESS.md`.
