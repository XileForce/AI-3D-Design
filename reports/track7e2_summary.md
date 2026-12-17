# Track 7E.2 — partial cloud evidence

**Production remains Track 6C; history is off by default. No experimental strategy is promoted.** No real slicer or physical validation was performed for 7E.2.

## Frozen replay and controlled development pilot

The starting revision was `172256e2f4b74dfa1c0d152b671d0f94bdabedfd`. Before changing search, the replay reproduced all 288 records across `separable:2000`, `dominated_pair:2001`, `ironing:2002`, and `misleading_history:2099`, excluding only wall-clock timings. The preregistration pins the historical sources; pinning an implementation does not constitute executing it.

The development pilot completed **30 workloads at one development seed**, **9,570 design cells** (including overlapping budgets/native baseline-only runs), in **34.18 seconds**. It recorded no trial or expense cap overruns. It used 30 workload labels, not 30 independently validated behaviors. The table is an exploratory budget-8 pilot, from the second development iteration before the numerical bounds were changed to use the full domain. Regret excludes no-selection cases.

| Candidate universe | Mean candidate count | Random regret | Plain Maximin regret | Mixed-distance regret | Geometry-weighted regret | Adaptive regret | Controlled Hybrid regret |
|---|---:|---:|---:|---:|---:|---:|---:|
| Shared finite domain | 267.00 | 8.48% | 7.95% | 3.41% | 3.27% | 5.08% | 18.46% |
| Production proposals | 5.43 | 13.17% | 13.17% | 13.17% | 13.17% | 13.17% | 17.90% |
| Bounded expansion | 31.00 | 13.10% | 12.52% | 14.11% | 14.11% | 13.25% | 18.18% |

| Universe | Mean generation gap (s) | Maximin scheduling gap (s) | Hybrid scheduling gap (s) | Maximin / Hybrid observed evaluations |
|---|---:|---:|---:|---:|
| Shared | 0.00 | 60.50 | 126.04 | 7.77 / 2.30 |
| Production | 91.99 | 2.78 | 28.87 | 5.23 / 2.30 |
| Expanded | 81.32 | 7.97 | 41.50 | 7.77 / 2.30 |

The mean selection gap was zero in these arms except expanded controlled Hybrid (0.61 s). The production-only pool limits reachable savings; the shared pool removes that gap but does not equate realized evaluations. Hybrid retained its native screening and stopping logic in the controlled arm; this pilot does not isolate ordering from realized trial count. No strategy or prior is selected from this pilot. One seed cannot support seed-block inference.

## Reproduction

```powershell
./.venv/Scripts/python.exe -m benchmarks.track7e2.experiment C:/track7e2-development --split development --workers 6
./.venv/Scripts/python.exe -m benchmarks.track7e2.summarize C:/track7e2-development reports/track7e2_algorithm_comparison.json
```

Use a fresh checkpoint directory after changing experiment sources. A development checkpoint may be summarized with `--allow-incomplete`, which records the missing population and must not be presented as a completed run.

## Not yet demonstrated

- Completed development, validation, or final held-out populations; one million meaningful executions; paired held-out conclusions; exhaustive interaction, quantity, stopping, and historical transfer comparisons.
- Independently validated repairs to `quality_floor` and `cache_incompatible`; an independent 7E.2 trace/qualification audit with all corruption controls.
- New frozen-reference execution, typed acquisition closure, or uninterrupted/resumed complete simulated Full. The earlier synthetic 7D.3 execution and partial harness are Track 7E.1 evidence only.
- Production integration of a new engine, real Bambu Studio results, physical finish/fit/strength, or permission to change the production default.
