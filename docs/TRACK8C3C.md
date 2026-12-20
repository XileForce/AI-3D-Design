# Track 8C.3C — Adaptive Portfolio Search, Manufacturing Economics and Evidence Reconciliation

Track 8C.3C continues from the reviewed Track 8C.3B pull request. `main` remained at `e79835a` and PR #1 remained open at the start of this work. Development therefore continued from `f49efb590bc26383ce4447608d3b9d29499ddbc5` on `cursor/track-8c3c-portfolio-search-8c73`.

Production remains Track 6C. Historical influence stays disabled. MOSAIC, AMS, and other adaptive strategies remain experimental. No print is started.

## What this track repairs

- Independent benchmark auditing no longer contains hardcoded mutation successes.
- Pairwise and hierarchical pairwise now see genuine interaction-order provenance.
- Sequential refinement expands from observed incumbents.
- Gross manufacturing savings and net elapsed benefit are reported separately.
- AMS adaptive mode can stop early; quantity changes value-of-information decisions.
- Campaign outputs are isolated by campaign identity.
- Track 8C.4 has a real harness with explicit `SIMULATED` and `REAL_BAMBU_STUDIO` backends.

## Confirmation at eight evaluations

Fresh interaction confirmation: 6,000 instances, 0 invalid feasible selections.

| Strategy | Mean regret | Gross savings | Net savings | Evaluations |
|---|---:|---:|---:|---:|
| Pairwise | 0.3382 | 68.20 | 42.51 | 8.00 |
| Cost-aware hierarchical Pairwise | 0.3574 | 65.75 | 39.74 | 8.00 |
| MOSAIC | 0.3791 | 59.65 | 33.86 | 8.00 |
| Hierarchical Pairwise | 0.3828 | 61.32 | 35.40 | 8.00 |
| Geometry-weighted Maximin | 0.3836 | 65.20 | 39.49 | 8.00 |
| Hybrid | 0.9646 | 3.79 | -4.01 | 1.10 |

MOSAIC did not beat Pairwise. These are synthetic simulation results.

## Safety

- Production engine: Track 6C
- Historical influence: disabled
- Adaptive strategies: experimental
- Printer observation: read-only
- Automatic printer intervention: disabled
- Physical manufacturing: not executed
