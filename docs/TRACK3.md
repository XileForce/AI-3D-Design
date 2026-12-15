# Track 3 — Generative fidelity and manufacturing reliability

Baseline: `ccda855426b6b1f09df3e6eef0a23aa65e489ed3` on `main`.

Implementation commit: `91360b2f6a985c48e90e9123833cc4275576acb2`. This note was updated in the following commit so the hash could be recorded. The track is not complete. See Blocked.

This note says what was implemented, what was run on this machine, and what is still blocked. A valid mesh is not a print, and a ComfyUI success is not a manufacturing success.

## Implemented and exercised by local tests

Publication now uses one path for CAD and for meshes.

- A mesh import or repair copies the input into `generations/<revision>/` and works in `.cache/staging/<revision>/`.
- `exports/`, `reports/`, and `previews/` are replaced only when the mesh passes the manufacturing checks.
- A failure is moved to `archive/failed/<revision>/`. `project.json` keeps `published_revision` and `published_readiness` from the last success, and records the failed attempt as `latest_revision`.
- `publish_staging` writes a journal of directories it actually backed up or replaced. Rollback restores only those. A directory that was never touched is not deleted.
- A journal left by a crash is applied on the next publication.
- One project lock is held during publication. On Windows, a lock is treated as stale only when that process is gone.
- Bambu Studio open uses the file named by `manufacturing_artifact`, then checks the checksum and recomputes staleness. CAD projects that predate the field still open their named 3MF. `--diagnostic` prints that path. Nothing starts a print.
- `validate` on a project without `src/design.py` checks the published mesh instead of requiring a CAD build.
- `repair` does not rotate Y-up unless `--y-up` is passed, and it does not pick the first file in a folder when several meshes are stored.
- ComfyUI HTTP redirects are refused unless the next URL is localhost. Output downloads refuse a filename that is not a single file name.
- The prompt id is written to `generations/<id>/prompt.json` immediately after submission.

Repair is staged: weld and drop degenerate faces, fill a boundary only when it is small relative to the object and the mesh is watertight afterward, then try the installed manifold kernel. A result that loses most of the surface area is rejected. Outcomes use the existing readiness states.

Tests, without a GPU:

- `tests/test_track3.py` — failed mesh publish keeps the previous STL and checksum; rollback after an export replacement and after a report replacement; crash recovery; a missing triangle is closed; an already solid box is not rewritten; a public redirect is refused; a `..` output name is refused.
- `tests/test_foundation.py` — 15 passed, including the CAD failure that must not replace an STL.
- `tests/test_samples.py` was run earlier in this track and passed at draft. After that run the samples were rebuilt at final quality:

| Sample | Result | Readiness |
| --- | --- | --- |
| rounded_tray | pass | GEOMETRY_VALIDATED |
| mounting_bracket | pass | GEOMETRY_VALIDATED |
| lidded_enclosure | pass | VALIDATED_WITH_WARNINGS |
| grip_pull | pass | VALIDATED_WITH_WARNINGS |
| swivel_clevis | pass | VALIDATED_WITH_WARNINGS |

Warnings on the last three are the existing overhang and material-pairing estimates. They are not new failures.

## The first Pixal3D mesh

Prompt `10cf7d6c-d95e-47f6-b647-0f8c8c449c17`, draft, seed 1, image `benchmarks/references/01_figurine.png`. ComfyUI reported success. Server execution was 9011 ms with the loaders already cached. The GLB is 10,969,252 bytes and is still at `projects/benchmark-figurine/meshes/original/original.glb` (gitignored). The earlier repair left it not watertight, with on the order of 17,000 components, so it was not published as printable.

Progressive repair was run on that GLB in this track (about 55 seconds, no new ComfyUI job):

- 632,974 triangles, not watertight, extents about 0.32 x 0.86 x 0.97 in the file's own units.
- 17,822 components and 4,171 open edges. The open-edge perimeter was 6.8 in those units, which is too large to treat as a crack, so hole filling was not counted as a repair.
- The manifold kernel did not return a watertight solid. Outcome `REPAIR_FAILED`, readiness `VALIDATION_FAILED`.
- The file was not published.

Pixal3D is therefore not manufacturing-verified. The inference succeeded. The mesh is not a printable solid.

## Blocked

- Text-to-image. `models/checkpoints` has no checkpoint. A FLUX-class download is several gigabytes and was not started. `generate --prompt` still only writes a reference prompt and returns blocked.
- TRELLIS.2 live inference has not been run. The INT8 weights and the local nodes are installed. No manufacturing file from TRELLIS.2 exists.
- Best-of-N selection, a scored benchmark, and a hybrid figurine with a dimensioned hexagonal base are not done. They depend on a mesh that passes manufacturing checks first.
- Automated slicing. `bambu-studio.exe --help` produced no slice flag. Opening a file is not a slice and not a print.
- No physical print was made.

## Deferred

Extra 3D backends, a new frontend, texture-to-filament, multicolor painting, structural simulation, and a custom slicer. The viewer is still the existing browser page. A generative project opens there without loading `design.py`. OCP is used only when a parametric solid exists.

## Recommended next track

Get one watertight, scaled, validated STL from each of Pixal3D and TRELLIS.2 on this GPU, with measured VRAM. Only then add a local image checkpoint (after an explicit download approval), best-of-N, and a hybrid base on a mesh that actually passed.
