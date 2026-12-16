# Track 7 — Adaptive manufacturing intelligence

Starting commit: `180ce3799cdd9519a66a6115453b6d62b719fd97` (Track 6C). Implementation commit: `fd25ce6ac0972b757d8655d94344510d201ed7be`.

The cloud run did not use the H2D, Bambu Studio, a GPU, live telemetry, or a physical print. Those items stay unverified.

## What changed

Track 6C had two selectors. `planner._candidates_for` built up to three presets and `optimize_slicing_configurations` kept the first feasible member of that family. `manufacturing.prepare_project` separately compared the baseline, ironing off, and a couple of layouts.

Both callers now go through `studio.optimizer`. The Track 6C behavior is the strategy `track6c` and it is still the production default (`PRODUCTION_ENGINE`). Adaptive Pareto Manufacturing Search (`apms`) is selectable. It is not a second production selector running beside the first, and it is not promoted for everyday printing until the workstation gate passes.

Preserved on purpose:

- Strict support-free still needs a clean geometry screen and zero support extrusion.
- Calibration temperature, flow, pressure advance and shrinkage are not search variables.
- Clumping detection stays on for by-layer printing. Beam interlocking stays off without a declared permanent interface.
- Dual-material and dedicated-support assignment still stop with `MANUAL_BAMBU_STUDIO_PREPARATION_REQUIRED`.
- Loaded-only mode with an unknown remaining mass does not pass.
- No print is started. Visual-critic qualification and manual artistic approval are unchanged.
- Artistic `quality_mode` is independent of `manufacturing_effort`.

## Algorithm

APMS is a project-specific loop. It is not NOMAD, DMulti-MADS, NSGA-II, or qNEHVI.

1. Evaluate the purpose-driven baseline with the same verification rules as every alternative.
2. Build a short conditional candidate list from the geometry, the material, the support policy and the locks. Excluded parameters carry a reason. There is no universal grid.
3. Evaluate a few diverse alternatives, then one combined change when two single changes both reached the frontier.
4. Stop on an exhausted list, a trial cap, the discretionary time, three non-improving verified trials, or cancellation. Stopping is not optimality.
5. Select only fully verified feasible candidates with an objective-specific rule. Missing evidence cannot create dominance. A balanced alternative must beat the baseline time by more than 2 percent without using more material or a worse stair-step proxy.
6. Publish only through the existing slice transaction. A provisional trial cannot replace a verified incumbent.

Effort caps, which are product choices and not physical constants:

| Effort | New slice trials | Discretionary seconds |
| --- | ---: | ---: |
| quick | 3 | 90 |
| standard | 8 | 360 |
| exceptional | 18 | 900 |

The baseline is allowed to run even when it will exceed the discretionary target. Safety checks are not skipped to save time.

## Why the other algorithms were not selected

On two synthetic families, budget 8, reference point (500 s, 500 g), five seeds for the stochastic methods:

| Method | Family A regret (s) | Family B regret (s) |
| --- | ---: | ---: |
| Track 6C first feasible | 23.67 | 39.0 |
| APMS | 3.0 | 3.0 |
| Coordinate search | 3.0 | 3.0 |
| Seeded random, mean | 9.47 | 31.0 |
| NSGA-II-style challenger, mean | 11.8 | 48.8 |
| NumPy one-hot Bayesian challenger, mean | 24.6 | 26.8 |

Known optima were 95.33 s and 60.0 s. APMS and coordinate both stopped 3 s short. That remainder is a pattern change whose single-parameter trial was dominated, so neither method tried it on top of the incumbent within the budget. The capped exhaustive scan spent its budget on the infeasible `wall_loops = 3` slice of the grid and selected nothing. The Bayesian challenger's fitting overhead was about 0.022 s per run on this instant evaluator, and its regret was worse.

APMS is kept as the selectable adaptive engine because it matches coordinate search here, beats the first-feasible baseline, and carries the manufacturing constraints. Coordinate search is not a second production implementation. NSGA-II and the NumPy surrogate are benchmark-only. BoTorch, PyTorch and NOMAD are not dependencies.

These numbers are synthetic. They do not show that a real print is better.

The whole synthetic suite took 0.357 s of wall clock on the cloud VM, with a tracemalloc peak of 237 KB for that process section. A 128-triangle cone's geometry features averaged 0.0001 s. That cone is not a dragon. Track 6C's dragon slice was about 52 s plus 18 s of toolpath checks; this cloud run did not repeat it.

## Parameter domains

Searched when the geometry and the policy make them meaningful: layer height on the nozzle's compatible list, infill density and pattern, wall count when no structural floor forbids it, one measured orientation, ironing on or off, Classic or Arachne, brim, and the existing layout alternatives.

Not searched, with a recorded reason: temperature, flow, pressure advance, shrinkage, volumetric speed, ironing calibration, process speeds, variable layer height, filament map mode, support style when removal access is unknown, seam position when no front is declared, and nozzles when a hardware change is not accepted.

Changing layer height recomputes top and bottom shell counts so the physical shell thickness does not shrink, and it rewrites the matching process rows together.

## Constraints and objectives

Constraints are pass, fail, or unknown. Unknown does not count as a pass. Publication requires no failing constraint and no unknown result on a blocking check, including slicer verification, toolpath presence, applied settings, strict support extrusion, structural floors, and a known remaining-filament mass when loaded-only is on.

Objectives stay separate. There is no universal weight. Evidence classes are physically measured, slicer-derived, geometry-derived, research-informed heuristic, surrogate estimate, and unknown. The stair-step value is `layer_height * cos(inclination)` on faces between 5 and 85 degrees from horizontal. It is a geometric proxy, not roughness. A layer-direction note is not a tensile prediction.

## Knowledge and outcomes

Reviewed knowledge is in `studio/knowledge/data/catalog.json` (29 entries at the time of this commit). PLA and PETG are the deep entries. Bambu PETG HF temperatures and the specimen tensile values are stored only on that variant. See `docs/research/MANUFACTURING_INTELLIGENCE.md` and `docs/KNOWLEDGE_MAINTENANCE.md`.

Print outcomes no longer fill missing fields with PLA, 0.4 mm, 0.20 mm, good, clean, or easy. Legacy files keep the raw values and mark those old defaults as unverified. A new outcome can name an older geometry and slice checksum, so a Saturn V print prepared after `dc0339a` is not silently attached to whatever is published today. Recommendations are associations. They do not change calibration or clearances. Fewer than three exact matches are not generalized.

## Integration

- Cursor: the workspace rule tells the agent to use this optimizer and not to invent overrides.
- CLI: `slice` accepts `--effort`, `--engine`, `--objective`, `--max-trials`, and `--max-seconds`. Also `optimize`, `optimize-cancel`, `optimize-resume`, `outcome`, `knowledge`, and `manufacturing-benchmark`.
- WebViewer: effort, engine, and objective sit on the slice card. Cancel asks the journal to stop after the current trial. Outcome fields default to "Not reported". The plan button's Purpose and Objective line is unchanged.

Selecting another manufacturing configuration does not regenerate CAD or an approved mesh. `geometry_change_required` ignores effort and engine.

## Cloud results

| Check | Result |
| --- | --- |
| `tests/test_track7.py` | 22 passed in about 2.6 s |
| Track 6C tests except the studio-backed island test, plus printer and outcome regressions | 15 passed, 1 skipped |
| Synthetic benchmark | APMS regret 3.0 s versus 23.67 s and 39.0 s for first-feasible, tied with coordinate search |
| Bambu Studio 02.09.02.65 | Not installed. `test_strict_rejects_island_before_slicing` raises `FileNotFoundError` before the geometry gate |
| VTK preview tests | Access violation in this VM's PyVista screenshot path. Not a manufacturing result |
| `lib3mf.dll` CAD export | The fresh cloud environment could not load the DLL dependency. Not re-run |
| Browser click-through | Not driven. The slice page markup and viewer script contain the new controls |
| GPU, telemetry, physical print | Not attempted |

## Status

| Area | Status |
| --- | --- |
| Implementation | IMPLEMENTED |
| Unit tests | CLOUD_VERIFIED |
| Synthetic benchmarks | CLOUD_VERIFIED |
| CPU geometry features | CLOUD_VERIFIED on a small cone only |
| Mocked slicer integration | MOCK_VERIFIED |
| Actual slicer integration | WORKSTATION_VERIFICATION_REQUIRED |
| Browser verification | NOT_ATTEMPTED as a click-through |
| Local GPU verification | NOT_ATTEMPTED |
| Live printer telemetry | NOT_ATTEMPTED |
| Physical printing | PHYSICAL_VALIDATION_REQUIRED |
| Production promotion | WORKSTATION_VERIFICATION_REQUIRED |

## Workstation gate

On the H2D machine:

```powershell
.\scripts\Validate-Track7.ps1
```

The harness checks the installed Bambu version, does not contact the printer, does not start a print, and writes `reports/track7_workstation.json`. After that, compare a real slice's embedded settings and toolpaths for a CAD part, a mesh, a hybrid, and both F-1 clusters. Until that report exists, leave the engine on `track6c`.

## Known limits

- Variable layer height and localized modifiers are unsupported until a sliced project can preserve and verify them.
- Support removal access is not measured, so new support structures are not invented.
- Seam position is not searched unless a visible front was declared.
- A cached journal is reused only when the context fingerprint matches. A corrupt journal is quarantined.
- Real slicing is serialized per project. Parallel slicing was not added.
- The 3 s synthetic gap shows that a dominated single-parameter trial can hide a useful combination. The search does not claim to have closed that gap.
- No load rating is inferred from walls, infill, or a mesh.
