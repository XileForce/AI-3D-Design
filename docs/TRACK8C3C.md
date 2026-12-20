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

## Safety

- Production engine: Track 6C
- Historical influence: disabled
- Adaptive strategies: experimental
- Printer observation: read-only
- Automatic printer intervention: disabled
- Physical manufacturing: not executed
