# Track 8C.4C — Verify 8C.4B and test a three-candidate infill comparison

Production remains Track 6C. Historical influence stays off. Printer access stays read-only. No print is started.

## Decision under test

Is there useful additional benefit from eight trials over a simpler three-candidate infill policy after enforcing the manufacturing brief and charging fair preparation costs?

The existing 43 cases are discovery data. They are not a fresh confirmation population.

## Reconstruction

```powershell
.\.venv\Scripts\python.exe -m benchmarks.track8c4c
```

The reconstruction is derived from raw per-case records in `reports/track8c4b_comparison.json`. Review numbers live in tests, not in the reconstruction implementation.

## Three-candidate replay

Within each Hierarchical Pairwise @8 trace, indices 0, 3 and 10 correspond here to Gyroid, Cubic and Grid at 0.20 mm, three walls and 15% infill. This is a retrospective subset, not a timed three-trial execution and not evidence of identical strength.

## Windows follow-up

Audit existing local artifacts before any re-slicing. Re-slice only missing or incompatible evidence and a fresh holdout. See `docs/TRACK8C4C_WINDOWS_DRY_PLAN.md`.
