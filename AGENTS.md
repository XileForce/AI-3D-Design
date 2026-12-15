# Agent guide

This folder is a parametric CAD studio for a Bambu Lab H2D on Windows. The person using it describes parts in conversation. You design, preview, validate, and export them. They should not have to open a traditional CAD program or edit Python.

Units are millimeters. build123d 0.14 is the modeling kernel. OpenSCAD is optional and secondary.

## Layout

| Path | Role |
| --- | --- |
| `projects/<name>/src/design.py` | The editable model. Parameters live at the top. |
| `projects/<name>/references/` | Photos and sketches the user supplied. |
| `projects/<name>/previews/` | PNG views and `manifest.json` for the browser viewer. |
| `projects/<name>/exports/step/` | STEP for exact geometry. |
| `projects/<name>/exports/stl/` | One binary STL per printable part. |
| `projects/<name>/exports/3mf/` | One 3MF with one object per part, for Bambu Studio. |
| `projects/<name>/reports/` | Validation JSON, dimensions, and the print sheet. |
| `projects/<name>/archive/` | Previous exports, copied when the source hash changes. |
| `projects/samples/` | Five designs that exercise the pipeline. |
| `components/` | Shared features and fastener helpers. |
| `printer/` | H2D limits, Studio filament profiles, and FDM guidelines. |
| `studio/` | Build, validate, render, and viewer code. |
| `openscad/` | Optional `.scad` scripts. |
| `.venv/` | Isolated Python 3.13 environment. |

A rebuild writes a new revision into `archive/` only when the source hash changes. Do not delete archives to "clean up."

## Commands

Run these from the repo root in PowerShell. The virtual environment is already created.

```powershell
.\.venv\Scripts\python.exe -m studio.cli doctor
.\.venv\Scripts\python.exe -m studio.cli new lamp-bracket
.\.venv\Scripts\python.exe -m studio.cli build lamp-bracket --quality final --force
.\.venv\Scripts\python.exe -m studio.cli view lamp-bracket
.\.venv\Scripts\python.exe -m studio.cli open lamp-bracket
```

The same actions exist as `scripts\Test-Environment.ps1`, `New-Design.ps1`, `Build-Design.ps1`, `Start-Viewer.ps1`, and `Open-BambuStudio.ps1`.

`open` launches Bambu Studio on the 3MF only when `project.json` says the published file passed validation and matches the current source. It does not start a print. `--diagnostic` opens a failed or stale file for inspection and still does not print.

`--quality draft` (alias `fast`) uses a coarser mesh. `balanced` is in between. Deliver `--quality final` (alias `maximum`).

A build exports into a staging folder and publishes only when validation is `GEOMETRY_VALIDATED` or `VALIDATED_WITH_WARNINGS`. A failure is kept under `archive/failed/` and does not replace the last good export. Cache reuse also checks artifact checksums. A preview-only change does not retessellate. Pass `--force` after you change anything the cache cannot see.

## Which modeling method

Use parametric CAD (`src/design.py`, build123d) for mounts, brackets, enclosures, organizers, replacement parts, threads, and anything with a dimension that must be exact.

Use local image-to-3D (`studio.cli generate --image`) for figurines, creatures, sculptures, and other shapes that are not defined by dimensions. Pixal3D is the default. TRELLIS.2 is the other local model. Do not call Meshy, Tripo, Hunyuan cloud nodes, or any paid API.

Use both when an artistic mesh needs a precise base, hole, or connector. Keep the mesh as a mesh and the functional part as CAD. Do not convert the mesh into a STEP solid and describe that STEP as editable parametric geometry.

A generated or imported mesh is published with the same rules as CAD. The mesh is repaired and checked in a staging folder. `exports/` changes only when the checks pass. A later failure keeps the last published revision in `project.json` and stores the failed attempt under `archive/failed/`. Repair outcomes (`REPAIR_NOT_REQUIRED`, `CONSERVATIVE_REPAIR_SUCCESS`, `TOPOLOGICAL_REPAIR_SUCCESS`, `RECONSTRUCTION_SUCCESS`, `REPAIR_SUCCESS_WITH_DETAIL_LOSS`, `REPAIR_FAILED`) map onto the existing readiness states. They are not a second vocabulary.

`repair` needs `--source` when more than one mesh is stored. Pass `--y-up` only for a glTF that has not already been rotated. Opening Bambu Studio uses the manufacturing file named in the manifest, after recomputing staleness and the checksum. There is still no local text-to-image checkpoint, so a text description does not generate an image.

Ask for a missing size that changes fit or function. Do not ask the user to pick a modeling engine unless the choice changes the result in a way they would care about.

## How to answer a design request

1. Read the request and any files in the project's `references/` folder.
2. List the sizes you still need. Ask only for those. Choose ordinary manufacturing defaults yourself (2.4 mm walls, 0.4 mm bed chamfer, 0.25 mm per-side sliding gap) and say so.
3. Create or edit `src/design.py`. Keep every important number in `params`.
4. Build at final quality.
5. Open `previews/contact_sheet.png` and the section and exploded images. Fix geometry that looks wrong.
6. Read `reports/validation.json`. Fix every `fail`. Mention every `warn` and every `assumption`.
7. Reply with the measured size, material, orientation, viewer link `http://127.0.0.1:8765/`, and where the STEP, STL, and 3MF files are.

OCP CAD Viewer is installed in Cursor (extension `bernhard-42.ocp-cad-viewer` 4.4.0, loaded from the VSIX because the Cursor marketplace did not list it). The Python side is `ocp_vscode` 4.4.0. The reliable viewer for someone who is not running the extension is the local browser at port 8765, plus OCP Viewer at `http://127.0.0.1:3939/` after `view`. Both orbit, zoom, and pan. The browser page reloads when a new build changes `previews/stamp.txt`, and it has explode and section sliders.

## Modeling

Follow `.cursor/rules/modeling.mdc`. Look at `projects/samples/` before introducing a new kind of feature:

- `rounded_tray` — shell, fillets, finger notch, bed chamfer
- `mounting_bracket` — L-bracket, inside fillet, vertical and horizontal clearance holes
- `lidded_enclosure` — two parts, drop-in lid, clips with designed clearance
- `grip_pull` — PETG body and TPU inlay, two objects in one 3MF
- `swivel_clevis` — three parts exported separately, pin clearance

Threads: `from components.fasteners import external_iso_thread`. The doctor command builds an M6 external thread to prove the kernel path works.

## Printer and materials

Do not guess the H2D build volume. Use `printer/h2d.json`.

Do not guess nozzle and bed temperatures. Use `printer/material_profiles.json`, which was read from this machine's Bambu Studio profiles on 2026-12-14. `studio.specs.recommend_material` picks a starting filament from those profiles. `studio.specs.suggest_print_settings` fills the print sheet.

Material keys include `pla`, `petg`, `abs`, `asa`, `tpu_95a`, `tpu_90a`, `nylon_pa`, `pc`, `pla_cf`, `petg_cf`, `abs_gf`, `pa6_cf`, `paht_cf`, `pa6_gf`, `pva`, `support_pla`, and `support_abs`.

Say when a recommendation is only a starting point. Vitrification temperature is not a safe operating temperature.

## Validation

`studio/validate.py` records each check as `verified`, `estimated`, `skipped`, or `assumption`.

Verified: valid solid, self-intersection probe, watertight mesh, non-manifold edges, body count, mesh volume versus solid volume, bounding box versus `expected_size_mm`, H2D volume in the print pose, and exact CAD interference.

Estimated: sampled wall thickness, overhang area in the print pose, and sampled clearance. Thickness reports a minimum, a 5th percentile, and a median. The pass/fail comparison ignores the shortest grazing hits so a chamfer is not reported as the wall, and those hits are still mentioned.

Skipped: the check did not run. A skipped critical check fails the build.

Assumptions, always: strength, and the real printed fit after shrinkage. The design can add more in `Design.assumptions`.

`Component.print_rotation_deg` is the print pose. Overhangs and the print-volume check use it. The STEP file stays in design coordinates. `Design.intentional_contacts` names pairs that are allowed to touch, up to `contact_overlap_mm3`.

A passing report is not a structural rating and not a promise the print will succeed.

## Cache and speed

Fingerprints are split. Source and geometry include the design, `components/`, the CAD modules, mesh quality, and the pinned CAD package versions. Manufacturing data is the printer and material JSON. Previews are separate, so a report or camera change does not retessellate. Cached files are reused only when their checksums still match. Final STL tolerance is 0.01 mm linear and 0.1 rad angular. Balanced is 0.04 mm and 0.2 rad. Draft is 0.08 mm and 0.3 rad.

Each successful publish is copied to `archive/<revision>/`, with the source and the validation report. Revision names include a hash and a random suffix so two builds in the same second do not collide. Restore with `studio.cli restore`.

PyVista renders off-screen through VTK on the installed GPU. Do not add a second CAD kernel for a job build123d can do. Do not install a second ComfyUI. The client uses the running server at `http://127.0.0.1:8188` only.

## Errors

A failed fillet names itself in `WARNINGS` and in the validation report. A failed `build()` prints the design path and the traceback. Fix the geometry. Do not hide the error by exporting a stand-in shape.

## Libraries

build123d documentation: https://build123d.readthedocs.io/

When an API is not already used in `studio/` or `components/`, check the current docs before writing the call. The installed versions are pinned in `requirements.txt`.
