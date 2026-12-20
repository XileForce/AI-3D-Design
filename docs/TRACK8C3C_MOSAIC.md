# MOSAIC experimental portfolio

Identifier: `MOSAIC_EXPERIMENTAL`

Experts share one candidate pool, one observation history, and one evaluation budget. Each step collects expert rankings, aggregates them by weighted Borda count, evaluates one candidate, and updates expert weights from the observed improvement.

Comparators implemented:

- strongest fixed strategy from validation: Pairwise
- plain Pairwise
- geometry-weighted Maximin
- cost-aware hierarchical Pairwise
- AMS fixed and adaptive
- deterministic expert cycling
- random expert selection

The retrospective best-expert oracle was not used as an operational policy.

Confirmation at budget 8 did not show MOSAIC beating Pairwise. MOSAIC remains experimental. Production stays Track 6C.
