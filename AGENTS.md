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

`open` launches Bambu Studio on the 3MF. It does not start a print.

`--quality draft` uses a coarser mesh and smaller images. Deliver `--quality final`.

If the source hash and a passing report are unchanged, `build` reuses the last export. Pass `--force` after you change anything that should be visible.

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

`studio/validate.py` records each check as `verified` or `assumption`.

Verified: valid solid, self-intersection probe, watertight mesh, non-manifold edges, single body, mesh volume versus solid volume, sampled wall thickness, bounding box versus `expected_size_mm`, H2D volume, interference, and declared clearance.

Assumptions, always: strength, and the real printed fit after shrinkage. The design can add more in `Design.assumptions`.

Sampled wall thickness uses inward rays and a 5th percentile. It can miss a local thin spot. The section image is there so you can look.

## Cache and speed

The build hash covers the design file, `components/`, and `studio/`. Final STL tolerance is 0.01 mm linear and 0.1 rad angular. Draft is 0.08 mm and 0.3 rad. PyVista renders off-screen through VTK on the installed GPU. Do not add a second CAD kernel for a job build123d can do.

## Errors

A failed fillet names itself in `WARNINGS` and in the validation report. A failed `build()` prints the design path and the traceback. Fix the geometry. Do not hide the error by exporting a stand-in shape.

## Libraries

build123d documentation: https://build123d.readthedocs.io/

When an API is not already used in `studio/` or `components/`, check the current docs before writing the call. The installed versions are pinned in `requirements.txt`.
