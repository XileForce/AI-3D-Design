# Track 7E.1 cloud summary

Track 6C is the production default; historical influence remains off by default. Mock Smoke independently verified all seven cases. The follow-up fault tests reproduced unexpected support extrusion after the mock slicer launch and unexpected floating geometry before launch. Neither qualified. Full mock execution exercised checkpoint recovery but was incomplete because original fixture artifacts and a frozen real-slicer Hybrid pathway were unavailable. Real preflight reported blocked dependencies; no actual slice or print was run.

The held-out run evaluated **3,000 instances**, **216,000 budgeted runs**, and **nine ablations** in **305.06 seconds**. The independent trace auditor found zero errors. Of 30 workload labels, **28** passed distinct-behavior witnesses on all 100 held-out seeds. The compiler prevented the intended thin-shell failure in `quality_floor`; `cache_incompatible` did not exercise incompatible cache reuse. Both were excluded from the verified-distinct cohort.

Frozen 7D.3 ran **21,000** synthetic comparisons in a clean historical checkout. It exceeded the requested cap in **2,924** runs; its native-policy results are not a fixed-budget ranking. Among matched-cap arms, maximin tied with eight-arm mean leaders at budget 1 and had the lowest observed mean normalized regret at budgets 3, 5, 8, 12, 18 and 32. It is not a promotion candidate on this evidence alone.

The history arm changes search in both transfer families. At budget 8, disabling history raised mean regret from 3.46% to 25.10% in `warm_start` but lowered it from 25.02% to 19.13% in `misleading_history`. History remains disabled by default. Disabling the interaction reserve changed 109 traces but did not change regret.

At budget 8, the number of selected configurations matching the interaction target (out of 100 per family) was:

| Arm | Weak pair | Strong pair | Dominated pair | Three-way |
| --- | ---: | ---: | ---: | ---: |
| APMS Automatic | 0 | 0 | 0 | 0 |
| APMS Standard | 22 | 22 | 22 | 0 |
| Hybrid | 0 | 0 | 0 | 0 |
| Hybrid without interaction reserve | 0 | 0 | 0 | 0 |
| Maximin | 58 | 62 | 69 | 26 |

These are selection counts, not counts of every interaction candidate generated.

The measured [algorithm comparison](track7e1_algorithm_comparison.json), [ablations](track7e1_ablation.json), [semantic acceptance](track7e1_semantic_acceptance.json), and [audit reconciliation](track7e1_audit_reconciliation.json) are not workstation performance evidence. The contoured-handle attribution remains `INSUFFICIENT_RECORDED_EVIDENCE`. See the [acceptance matrix](../docs/TRACK7E1_ACCEPTANCE_MATRIX.md) for outstanding gates.
