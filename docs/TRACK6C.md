# Track 6C manufacturing and artistic acceptance

Windows, 16 December 2026. Baseline `1e8dff660de823cf104a01696a02f3a90f62e6fd`, RTX 5080, Bambu Studio 02.09.02.65, H2D, algorithm `6c.6`. Tests used local inference and headless slicing. No physical print was initiated. All print durations and masses below are slicer estimates.

## Ordinary use

Describe the part through `execute_design_request`, use a normal balanced or final CLI build, or generate and approve in the WebViewer. `studio.cli slice` and the viewer Slice action prepare existing geometry. The printer planning endpoint measures the geometry and returns recommendations without launching speculative slices. Draft, explicitly unsliced and pending-review work can stop before preparation.

The common preparation path resolves intended use and printer settings, checks the current artifact checksum, screens orientations, measures the supplied pose and one shortlisted alternative per component, plans from the measurements, and runs bounded Bambu trials. Prefer support-free can change an unconstrained single-part pose when the alternative clears the measured risks. Strict checks the requested print pose. Supplied assembly orientations remain authoritative. A changed manufacturing objective or policy can reuse accepted geometry. The viewer defaults to the saved policy or description. An explicit selection takes precedence.

See `reports/manufacturing_plan.json` for localized evidence, suggested edits and constraints, `reports/slice_report.json` for applied settings, alternatives, warnings and extrusion evidence, and `reports/prepared_project.json` for hardware rechecks. A failed new request can leave an older successful export on disk. Check its current status before use. Cache identities include artifact content, component poses, revision, brief, policy, hardware and inventory, plate, calibration, effective profiles, overrides, layout, algorithm and slicer version. Geometry measurements use a narrower key for reuse. Cached analysis timings describe the original computation.

## Acceptance runs

The F-1 inputs were imported into separate projects. Existing stand, sculpture and batch workflows ran on isolated copies under `.cache/6c`. Original projects and failed revisions were retained. The generated artwork, large exports and run logs remain local.

### F-1 engine cluster and joints

The CLI imported the failed 14.6 mm cluster from `projects/saturn_v_180_petg/archive/failed/20261216T060140-421dafec-c680a553/exports/stl/f1_engine_cluster.stl` and the 9.4 mm corrected `exports/stl/f1_engine_cluster_print.stl` at original height. Strict PETG preparation blocked the archived part before slicing for shallow overhangs, a variable-width wall and unsupported horizontal geometry. No new slicer warning data exists for that rejected attempt.

The corrected `track6c-f1-corrected` passed at 0.4 mm nozzle diameter with Generic PETG, 78 layers, 1,016 s, 1.34 g, support setting 0, zero support extrusion, clumping protection on, 197.84 mm² measured contact and no captured CLI warnings. The minimum sampled socket region was 0.7671 mm. This is above the single-perimeter screening threshold and below a nominal two-bead 0.8 mm target. Check socket durability and actual perimeter continuity physically. An earlier trial exposed a mismatch between requested adaptive cubic and embedded cubic. The planner now requests the supported cubic setting and checks the exported value.

The original assembly CAD gave zero positive-volume intersections across all six pairs. The base ends at Z 19.9, the cluster spans 17.5–26.9, the coupler 24.6–32.6 and the body 26.9–197.5 mm. The cluster flips 180° about X for printing. The 2.5 mm post enters a 3 mm socket by 2.4 of 2.5 mm. A 4 mm coupler enters 4.5 mm sockets by 2.3 of 2.4 and 5.7 of 6 mm before the roofs. Both joints have 0.25 mm radial clearance. These are geometric checks only.

### Stand and correction

The headphone stand initially measured 110 × 95 × 235 mm. Automatic PETG preparation produced 1,175 layers, 21,203 s and 108.21 g. A conversational 240 mm height revision changed the declared height parameter and automatically prepared 1,200 layers, 21,580 s and 109.04 g. Measured bed contact was 10,093 mm². Support was enabled with zero deposited support moves. Check tipping under off-center headphones, load, creep and layer adhesion on hardware.

A separate ordinary strict PETG tray request failed CAD validation at 0.27 mm wall thickness. The studio archived the failure, staged the declared wall parameter at the H2D design minimum of 1.2 mm, validated and sliced in isolation, then published an override and sliced again. The staged correction took 8.71 s and left the source unchanged. Correction is bounded to one attempt. Multiple components, constrained fits and unknown joint edits require review. Inspect the failed checks, coordinate regions and preserved requirements before redesigning interfaces.

### Decorative base and manufacturing-only revision

The design request for a 60 × 48 × 6 mm rounded display base measured 2,858.41 mm² of exposed topmost surface. Both policies used Generic PETG and selected topmost ironing. Changing only the policy returned `manufacturing_updated` with geometry regeneration false and the same artifact hash prefix `e5e1bc5caf70e851`.

| Policy | Ironing | Actual ironing moves | Seconds | Grams |
|---|---|---:|---:|---:|
| Automatic | Topmost | 789 | 1731 | 10.04 |
| Automatic | Off | 0 | 1105 | 9.97 |
| Strict | Topmost | 629 | 1739 | 10.13 |
| Strict | Off | 0 | 1114 | 10.06 |

The automatic surface choice costs 626 seconds. Appearance still needs a physical comparison. Fit constraints, hidden faces, flexible filament and explicit opt-out suppress automatic ironing. Time and material limits can eliminate the ironed trial.

### Supported sculpture

The existing 180 mm medieval dragon ran through the CLI in Automatic PETG mode. Bambu produced 1,499 layers, 39,810 s, 119.04 g and 156,952 support extrusion segments. Slicing took 53.28 s and toolpath verification 20.56 s. Changing to strict on the same project blocked horizontal lips, shallow overhangs, thin features and unsupported horizontals. The earlier automatic export remained intact and the live manifest check returned false for the changed requirements.

### Hybrid assembly

An isolated copy of the existing `projects/demos/dragon_display_base` hybrid went through ordinary CLI preparation with Automatic supports and PETG. The published mesh and removable CAD base were preserved. The native two-plate slice passed with 1,315 reported layers, 22,818 support moves, 14,842 ironing moves, 50,117 s and 221.57 g. The comparison with ironing disabled had zero ironing moves, 43,884 s and 221.17 g. No CLI warnings were captured. The selected trial took 18.02 s to slice and 12.66 s to verify. This exercised an existing hybrid manufacturing file and per-plate toolpath analysis. It did not test creating a new hybrid assembly from text or physically mating the base.

### Multipart batch

All four Saturn V parts fit one plate with clumping detection enabled. The CLI sliced three arrangements and retained native placement. Time improvement must exceed 2% without higher mass on equal plate counts.

| Arrangement | Plates | Travel mm | Seconds | Grams |
|---|---:|---:|---:|---:|
| Native | 1 | 51155.22 | 9428 | 32.74 |
| Shelf | 1 | 57867.43 | 9434 | 32.71 |
| Quarter turn | 1 | 55812.52 | 9440 | 32.78 |

Reopening the selected file using Bambu Studio with `--arrange 0 --export-3mf` returned 0. All four native build transforms retained identical rotation and XY values. Maximum absolute Z drift was 0.0000038 mm. The existing interactive session had unsaved work and was left alone. GUI-only diagnostics and interactive re-arrangement remain unverified.

The optimizer uses conservative component bounds, support and brim margins and actual deposited envelopes. It checks nozzle reach and exclusions, occupied wipe tower bounds and single-plate object transforms. Multi-plate extrusion is inspected plate by plate. Full object transform verification is limited to single plates. The two fixed trials cover compatible simple layouts. Arbitrary nesting, cooling simulation, general multi-material placement and sequential collision clearance remain outside the verified scope. Sequential printing is rejected.

### WebViewer dragon

Headless Edge uploaded the synthetic reference through the viewer, generated the Standard dragon and displayed the candidate before approval. Inspection included all eight neutral evaluation views. The winged dragon on its plinth has fine spines and possible merged forelimb detail. Approval was limited to this benchmark. The approval response and subsequent viewer Slice response both matched the reviewed STL SHA-256 `518851e0d651886cad9f5a7e075e30925b934b763ea27c5f7475009fd901bcd9`.

The final `track6c-web-dragon` Bambu PLA Basic trial yielded 1,499 layers, 37,573 s, 123.31 g, 165,557 support extrusion segments and no captured CLI warnings. Orientation took 2.94 s, localized analysis 17.86 s, total planning 21.39 s including those measurements, slicing 52.31 s and verification 17.73 s. For comparison the corrected F-1 took 0.12, 0.74, 0.89, 1.40 and 0.32 s respectively. PLA was not reported loaded. The slice is offline preparation only.

## Printer, calibration and material boundaries

Read-only Home Assistant synchronization succeeded at 2026-12-16T08:15:54Z and reported fresh telemetry. Both nozzles were 0.4 mm. The left was standard-flow tungsten carbide and the right high-flow hardened steel. The selected and reported plates were textured PEI. AMS 1 slot 1 reported blue Generic PETG, the other three slots empty. The reported estimate was 0 g with unknown percentage. Treat usable quantity as unverified. Routing was unknown. The active nozzle cannot establish persistent routing. Credentials remain outside the repository.

Inventory, nozzle variants, plate and freshness participate in prepared checks. Manual configuration remains available. A loaded-only request requires adequate reported mass. Preserve inherited temperature, flow, ironing and dimensional settings. Explicit supported scalar calibration values are merged and read back. Unsupported calibration including unverified pressure advance requires manual handling. The live run did not establish equivalence to every GUI user preset.

Installed localization resources contain Convenience Mode and Filament-Saving Mode. An interactive mapping to the internal enum was not demonstrated. No speculative mode override or savings claim is made. No compatible dedicated support spool was available. Recommendation and availability do not verify assignment. Dual-material assignment, purging and support removal still require a genuine native project and manual Bambu Studio preparation. Permanent beam interlocking needs a declared permanent interface. Removable supports are excluded.

## Spatial verification boundaries

The streaming reader tracks plate, tool, extrusion mode, resets, XY motion and layer transitions. It separates model paths, support, interface, brim, purge, bridge and ironing moves. Adjacent rasters estimate contact, disconnected model islands and exterior edges lacking prior coverage. Strict preparation checks geometry first and rejects significant unresolved issues, support settings or extrusion, inadequate first contact, missing upper layers and blocking accessible warnings. Bridges require geometric anchoring evidence. Automatic policy permits support paths.

This is sampled evidence. Arc chords, nominal bead widths, tag conventions, aggregated exterior areas and finite ray samples limit precision. Small missing details at intermediate heights, all local bridge anchors, thermal behavior and variable-width deposition cannot be certified. CLI warning capture cannot rule out additional GUI findings. Physically validate adhesion, overhangs, bridge sag, tolerances, support scars, cooling and strength before use.


## Artistic benchmark

All inputs were synthetic. The Camaro three-quarter reference came from local FLUX.2 Klein. The dragon reused the existing medieval-dragon reference. Inspection rejected a repeated-front Camaro grid and a duplicate side view. The corrected four-view Camaro uses `front.png`, `left.png`, `back.png` and `right222.png`. The dragon uses `right.png`. The two-view runs use front and left. Deterministic consistency checks passed. Trim, wing and horn variations remain visible. Hidden surfaces, authentic 1967 SS equipment and stock wheelbase were not verified.

One initial four-view Camaro produced a dragon while two jobs shared image names. ComfyUI uploads now use content hashes and disallow overwrite. Both Camaro multiview series were repeated. Initial reports and candidates remain separate and are excluded below.

These are controlled engine runs with seed 1. Balanced and final are backend settings. The ordinary Standard and Exceptional requests are reported separately. Each project under `projects/track6c-{camaro,dragon}` retains `reports/{trellis2,pixal3d,mv2,mv4}-{balanced,final}.json` with candidate ID and checksums. All 16 raw GLBs and manufacturing STLs matched their saved SHA-256 values and each contact sheet was present. The table shows axis-aligned X × Y × Z in mm, server execution time, sampled machine-wide peaks and STL hash prefixes. Queueing, shared GPU memory and ComfyUI node caching affect comparisons.

| Subject | Engine | Quality | Extents | Server s | VRAM MB | RAM GB | Gate | STL |
|---|---|---|---|---:|---:|---:|---|---|
| Camaro | TRELLIS.2 | balanced | 78.79 × 180.00 × 54.21 | 16.8 | 14015 | 19.3 | PASS | 0e96052804 |
| Camaro | TRELLIS.2 | final | 77.84 × 180.00 × 53.47 | 66.2 | 14719 | 31.41 | PASS | 4eeebf6413 |
| Camaro | Pixal3D | balanced | 180.00 × 173.19 × 76.22 | 17.5 | 14773 | 23.71 | FAIL_PROPORTIONAL_DISTORTION | 0becafd966 |
| Camaro | Pixal3D | final | 180.00 × 172.41 × 75.42 | 60.8 | 15275 | 27.71 | FAIL_PROPORTIONAL_DISTORTION | 1f08b2f508 |
| Camaro | Pixal 2 | balanced | 177.25 × 180.00 × 60.72 | 20.6 | 8571 | 31.9 | FAIL_PROPORTIONAL_DISTORTION | 77b76f600e |
| Camaro | Pixal 2 | final | 176.96 × 180.00 × 60.63 | 125.8 | 13836 | 22.96 | FAIL_PROPORTIONAL_DISTORTION | 40be2b617a |
| Camaro | Pixal 4 | balanced | 166.19 × 180.00 × 56.40 | 24.5 | 9377 | 28.97 | FAIL_PROPORTIONAL_DISTORTION | 92d8b36669 |
| Camaro | Pixal 4 | final | 165.90 × 180.59 × 56.70 | 91.3 | 14050 | 26.9 | FAIL_PROPORTIONAL_DISTORTION | d40970db14 |
| Dragon | TRELLIS.2 | balanced | 102.51 × 102.51 × 180.00 | 13.2 | 14236 | 19.84 | GEOMETRY_VALIDATED | 25ab9930da |
| Dragon | TRELLIS.2 | final | 103.23 × 102.85 × 180.00 | 72.9 | 15384 | 31.31 | GEOMETRY_VALIDATED | 9d680770d7 |
| Dragon | Pixal3D | balanced | 112.99 × 165.38 × 180.00 | 14.6 | 10112 | 26.5 | GEOMETRY_VALIDATED | 14b3d0e20d |
| Dragon | Pixal3D | final | 113.15 × 164.53 × 180.00 | 39.9 | 15127 | 19.94 | GEOMETRY_VALIDATED | 708a2e1081 |
| Dragon | Pixal 2 | balanced | 97.27 × 114.72 × 180.00 | 16.3 | 14719 | 31.36 | VALIDATED_WITH_WARNINGS | 4b315aeb60 |
| Dragon | Pixal 2 | final | 98.08 × 114.55 × 180.11 | 57.6 | 15286 | 29.51 | GEOMETRY_VALIDATED | 855be46817 |
| Dragon | Pixal 4 | balanced | 99.59 × 120.03 × 180.00 | 24.7 | 14537 | 31.89 | VALIDATED_WITH_WARNINGS | 82664bdb42 |
| Dragon | Pixal 4 | final | 99.07 × 118.71 × 180.00 | 55.2 | 15198 | 28.93 | VALIDATED_WITH_WARNINGS | fea2f04199 |

The repository's scaled Camaro target is 180 × 70.69 × 50.22 mm with a 15% secondary proportion tolerance and unmeasured 105.41 mm wheelbase. TRELLIS.2 passed that coarse screen at both resolutions. The six Pixal variants failed. The single view is yawed, so the bounding box alone exaggerates width. Even an oriented balanced footprint of about 181 × 85 mm and 76 mm height misses the target. Multiview produced visibly broad, flattened cars. The actual publication gate blocked all six failures, two also ineligible on geometry. No Camaro was published.

Dragon renders show a compact TRELLIS.2 silhouette, a longer tail in the single Pixal view and more compact multiview bases. Height is a scale check. The organic subject has no stock proportion specification. These comparisons do not establish anatomical fidelity or qualify the visual critic.

## Ordinary quality-mode comparison

Both subjects also ran through the design orchestrator with the three-quarter input. These separate runs include competing balanced candidates and a real final-resolution TRELLIS.2 refinement in Exceptional mode. Each Exceptional job ended at manual review. Final geometry was retained without automatic acceptance.

| Subject | Standard | Exceptional |
|---|---|---|
| Camaro | TRELLIS.2 measured 78.78 × 180 × 54.21 mm. Manual review after 41.12 s. | 266.87 s through review. TRELLIS.2 changed from 78.80 × 180 × 54.22 to 78.16 × 180 × 53.51 mm. Pixal3D measured 180 × 172.89 × 76.33 mm and failed proportions. |
| Dragon | The WebViewer generation took 235.27 s including 222.90 s waiting on ComfyUI, with 13.05 s server execution. See the approval and slice evidence above. | 172.54 s through review. TRELLIS.2 changed from 102.51 × 102.49 × 180 to 103.37 × 102.67 × 180 mm. Pixal3D measured 111.53 × 163.75 × 180 mm. |

Wall times include concurrent work. They cannot establish an intrinsic speed ranking. The additional local projects are `track6c-standard-camaro`, `track6c-exceptional-camaro` and `track6c-exceptional-dragon`.

## Regression record

- Two full virtual-environment runs of `python -m pytest -q` passed 188 tests in 221.95 s and 180.30 s. The second had already collected its cases when the final quality-mode regression was added.
- The final `tests/test_track6c.py` run passed 11 tests in 18.40 s, including the added Standard-to-Exceptional refinement check. Manufacturing-only changes retained the same accepted geometry.
- After final viewer changes, `tests/test_track6b_webui.py`, `tests/test_track5_browser.py` and `tests/test_track6c.py` passed all 12 tests in 32.39 s. The manual-approval test passed separately in 5.58 s after isolating its viewer selection file. These are overlapping checks.
- Two visual-only tests explicitly disable slicing. The real browser revision test allows time for Bambu preparation. The policy selector test covers inherited and explicit choices. The new tray regression runs actual CAD, isolated correction, slicing and a policy change when Bambu Studio is installed.
- Python compilation, JavaScript syntax and Git whitespace checks passed. Live slice checks were true for the web dragon, corrected cluster, display base and multipart batch. The intentionally rejected strict sculpture revision invalidated its previous slice.

The demonstrations cover the workflows above. Interactive filament mode mapping, GUI-only warnings, dedicated support assignment and physical testing remain unverified.
