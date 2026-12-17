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

## Completed legacy development sweep

The original development run completed all 3,000 instances (30 families × 100 seeds), 957,000 design cells, in 1,904.67 seconds. Aggregation accounted for all 319 comparison groups. Checkpoint identity: `583b09f18b21b4fa52960d7d5a5aead4598c93ecb5d092b29491e79109f40d6b`. This predates the repaired families and the matched-trial, quantity, and history suites; it is not interchangeable with a current-protocol checkpoint.

Budget-8 conditional mean normalized regret by candidate pool:

| Universe | Random | Maximin | Mixed | Geometry-weighted | Adaptive | Controlled Hybrid |
|---|---:|---:|---:|---:|---:|---:|
| Shared | 10.37% | 6.94% | 6.49% | 4.63% | 8.19% | 19.13% |
| Production | 15.68% | 15.64% | 15.64% | 15.64% | 15.64% | 18.83% |
| Expanded | 15.42% | 14.43% | 16.15% | 16.18% | 15.77% | 19.37% |

The production pool left a mean generation gap of 97.16 seconds, versus 81.43 in the expanded pool. Shared-pool Maximin and Hybrid still used different mean realized trial counts (7.77 vs. 2.30), so this sweep does not isolate ordering from budget. Geometry weighting helped in the shared pool but not in the expanded pool. These are development observations, not strategy-selection results.

## Qualification progress and outstanding gates

- The newer validation protocol and the final held-out population have not been observed complete. The current protocol does not yet cover every required frozen arm, supplemental budget, or ablation. The 30-instance updated development pilot is not a full current-protocol development sweep.
- Compiler/quality-floor and cache-invalidation witnesses pass targeted tests, but no complete current-protocol independent family acceptance has been reported. The independent trace audit reconstructs controlled outcomes and checks order on deterministic replay samples; native rows are not fully audited, and the historical-snapshot corruption control remains missing.
- Uninterrupted simulated Full and resume after jobs 4, 9, and 15 matched outcomes and 541 mock launches, but both were `MOCK_INCOMPLETE`: 147 of 222 jobs passed, with 75 unavailable. Original fixtures, frozen workstation execution, and typed acquisition closure remain outstanding.
- Production integration of a new engine, real Bambu Studio results, physical finish/fit/strength, or permission to change the production default.
