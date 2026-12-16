# Track 7A — Optimizer hardening

Starting commit: `2752363e06ca4a6721b2a10a207092b0f25d08aa`. Production engine remains Track 6C. Adaptive search is `7a.apms.1` and is still not promoted.

## Defects that were reproduced

| Defect | Root cause |
| --- | --- |
| Dynamic winner could not be published | `prepare` looked the fingerprint up only in the original proposal list. Interaction configs were created later and were absent. |
| Merges skipped shell and process updates | `_merge_configs` copied fields and hashed them without `compile_configuration`. |
| A verified flag stood in for applied settings | The planner and the prepare path set `settings_checked` from `verified`, and missing toolpaths were replaced with zero support segments. |
| A bridge cleared a different overhang | `blockers()` dropped every `unsupported_horizontal` finding if any `printable_bridge` finding existed. |
| Strict geometry waited on Bambu Studio | `slice_artifact` looked up the executable before it measured a floating part. |
| One miss retired a family | The Track 7 scheduler stopped exploring a family after its first non-improving member. |

No suspected defect in that list failed to reproduce.

## What changed

- A fingerprint registry stores every baseline, proposal, neighbor, and interaction before it is evaluated. The winner is resolved from that registry.
- Every generated candidate goes through `compile_configuration`. Five top layers at 0.20 mm stay at least 1.0 mm thick at 0.12 mm, which is 9 top layers, and the process rows match.
- `verify_applied_settings` is the only pass for applied settings. Missing toolpath counts stay unknown. Unknown blocking evidence cannot be published.
- Slice identity omits effort and objective. Policy identity includes them. A material or slicer change changes the slice identity.
- The diverse phase covers one change per active parameter, then fills by maximin distance. Neighborhoods are adjacent values on a verified incumbent. A family is deprioritized only after two misses, and only for further neighborhood steps.
- Interaction trials pair layer height with infill pattern even when one of those singles was worse. The standard budget is still 1 baseline, 3 diverse, 2 neighborhood, and 2 interaction trials.
- Preparation passes the mesh and the geometry features into APMS. An explicit ironing request cannot be replaced by a faster unironed candidate.
- Cancellation returns without publishing over the existing files.
- The Track 7 scheduler is frozen in `studio/optimizer/apms_track7.py` for comparison. Its evidence dict now forwards `applied_settings` so the comparison uses the same verification rule.

## Benchmark

Command:

```powershell
.\.venv\Scripts\python.exe -c "from studio.optimizer.track7a_bench import run_track7a_suite; import json; print(json.dumps(run_track7a_suite(seeds=(0,1,2), held_out=(100,101,102)), indent=2))"
```

Held-out seeds 100–102, standard budget, cloud VM, 16 December 2026. Wall clock 0.768 s. Tracemalloc peak about 294 KB. This is not a slicer benchmark.

| Scenario | Track 7A mean regret (s) | Track 7 mean regret (s) |
| --- | ---: | ---: |
| Dominated pair | 0.0 | 83.0 |
| Interaction | 0.0 | 8.0 |
| Separable and most other scored scenarios | -3.0 | 30.3 |
| Near tie and baseline already optimal | 0.0 | 0.0 |
| Narrow feasible, unknown evidence, no feasible candidate | no verified selection | no verified selection |

Negative regret means Track 7A found a combination outside the reference set. The reference is the best single-parameter proposal plus the 0.24 mm cubic pair. It is not an exhaustive optimum of the whole conditional space. Do not read -3 s as a proof of beating a known optimum.

Ablation on the dominated-pair case, seed 100: full search regret 0 after the neighbor ordering fix in the later run; disabling diverse search left regret at 113 s. Diverse coverage is the part that matters. Interaction pairing is what makes the dominated combination legal to try. Disabling it on an earlier build left the search at 66 s, short of the pair.

`tests/test_track7.py` and `tests/test_track7a.py` passed together with the strict floating-island gate (34 tests in that run).

## What is still not claimed

- No Bambu slice was run in the cloud. Smoke and full harness modes exit 2 when Studio is absent, with `BLOCKED_DEPENDENCY`.
- `rtree` in this VM could not load `spatialindex_c-64.dll`. The floating-island gate uses face connectivity and does not depend on that index. The full printability ray screen still needs it.
- VTK preview tests still crash in this VM.
- Production promotion stays pending Track 7B.

## Track 7A.1 Corrective Hardening

Track 7A.1 resolved the five remaining pre-workstation gaps:

1. **Real workstation slicing & resume (`studio/workstation.py`)**: `smoke` and `full` modes now execute actual comparative slicing (`track6c` vs `apms_quick` / `apms_standard` / `apms_exceptional`) via `slice_artifact`, record cold/warm cache timings, config fingerprints, geometry checksums, `applied_settings`, and toolpath support counts, write JSON + Markdown reports, persist per-step checkpoints for `--resume`, and strictly separate `MOCK_VERIFIED` (injected mock) from `REAL_SLICER_VERIFIED` / `REAL_SLICER_FAILED` (real Bambu Studio) and `BLOCKED_DEPENDENCY` (exit 2 when absent).
2. **Genuine procedural fixtures (`studio/qualification/fixtures.py`)**: Replaced placeholder boxes with watertight `trimesh` + `manifold3d` procedural geometry for `functional_bracket` (L-bracket with gusset + 3 holes), `thin_wall_enclosure` (1.8 mm hollow shell), `bridge` (2-pillar 26 mm clear span), `overhang` (inverted frustum with downward-facing sloped faces), `support_required` vs `support_free_corrected`, `multi_part_assembly` (2-part base + cap STLs), and `mixed_plate`.
3. **Benchmark methodology (`studio/optimizer/track7a_bench.py`)**: Computed `_optimum()` over the exact 432-configuration Cartesian product so regret is strictly `>= 0.0`, varied landscape weights and optimal parameter targets per seed (`_seed_landscape`), and compared `track6c_first_feasible`, `track7_apms`, `track7a_apms`, `seeded_random`, `coordinate`, `maximin`, `nsga2_challenger`, and `mixed_variable_bo` across all 20 scenarios and budgets `(3, 8, 18)`.
4. **No unbudgeted post-search evaluation (`studio/optimizer/engine.py`)**: Removed the post-search `evaluate(config_row)` fallback in `_apms_prepare` and persisted slice reports in `.cache/optimizer/reports/<fp>.json` so winning reports are never re-sliced outside `max_trials`.
5. **Exact interrupt/resume (`studio/optimizer/search.py`, `studio/optimizer/journal.py`)**: Persisted full `registry` configs, typed `pending` queue (`phase` + `fingerprint`), `rows_state`, `phase_counts`, `family_misses`, `made_neighborhood`, `made_interaction`, and `new_trials`, and moved cancellation/budget checks before `queue.pop(0)`.

`tests/test_track7.py`, `tests/test_track7a.py`, and `tests/test_track7a_1_acceptance.py` (39 tests) pass in the cloud VM.

## Track 7B

```powershell
.\scripts\Validate-Track7.ps1 -Mode Preflight
.\scripts\Validate-Track7.ps1 -Mode Smoke
.\scripts\Validate-Track7.ps1 -Mode Full
.\scripts\Validate-Track7.ps1 -Mode Full -Resume
```

See `docs/TRACK7B_WORKSTATION_RUNBOOK.md`.
