# Track 8C.3B — Optimizer correctness, adaptive search, and experimental qualification

Track 8C.3B continues the incomplete Track 8C.3 research. Verification repairs from 8C.3A–C are reused. This track answers which manufacturing search combination produces the best feasible configurations under realistic evaluation budgets.

Production defaults are unchanged:

- Production manufacturing engine: Track 6C
- Adaptive optimization: experimental
- Historical recommendation influence: disabled
- Printer interaction: read-only
- No production strategy promotion

## Correctness

The evaluation-service memory leak, infeasible selection, and silent adapter fallback were reproduced on `e79835a` and repaired. Confirmation recorded zero invalid feasible selections.

## Experimental result

On the frozen 6,000-instance confirmation population at budget 8:

| Strategy | Mean regret | Opportunity retention | Evaluations |
|---|---:|---:|---:|
| Hierarchical pairwise | 0.2758 | 0.7242 | 8.00 |
| Pairwise | 0.2758 | 0.7242 | 8.00 |
| Geometry-weighted Maximin | 0.2964 | 0.7036 | 8.00 |
| Maximin | 0.3240 | 0.6760 | 8.00 |
| AMS experimental | 0.3594 | 0.6406 | 8.00 |
| Hybrid | 0.8980 | 0.1020 | 2.57 |
| Track 6C | 0.9421 | 0.0579 | 1.00 |

A simple covering strategy outperformed the new adaptive challenger at the primary budget. AMS still reduced normalized regret versus Hybrid by about 60% and increased opportunity retention by about 54 percentage points. Those Hybrid comparisons are not matched-evaluation comparisons: Hybrid stopped after about 2.6 evaluations.

The hierarchical generator reduced mean generation regret versus frozen production generation on the development generator sample. Real slicing remains Track 8C.4 work.

See `reports/track8c3b_summary.md` for the measured tables and remaining incomplete requirements.
