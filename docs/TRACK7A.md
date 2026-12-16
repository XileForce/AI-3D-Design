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

## Track 7B

```powershell
.\scripts\Validate-Track7.ps1 -Mode Preflight
.\scripts\Validate-Track7.ps1 -Mode Smoke
.\scripts\Validate-Track7.ps1 -Mode Full
.\scripts\Validate-Track7.ps1 -Mode Full -Resume
```

See `docs/TRACK7B_WORKSTATION_RUNBOOK.md`.
