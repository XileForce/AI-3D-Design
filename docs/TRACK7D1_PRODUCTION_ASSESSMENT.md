# Track 7D.1 production assessment

Decision: **retain Track 6C**.

This is an evidence outcome, not a fallback chosen in advance. Hybrid remains available with `--engine hybrid` and `AI3D_MANUFACTURING_ENGINE=hybrid`.

## Mandatory gates

`reports/track7d1_gate_evidence.json` records 13 gates. After the slice reports were read back, every gate was `PASS`:

- Blocking constraint violations, unverified publication, and dropped user requirements: 60 selected configurations, 0 violations.
- Strict support-free: the unsupported-island fixture was rejected and not published. 0 acceptances.
- Calibration: slice reports contained no calibration override.
- Artifact, provenance, cache, launch reconciliation, historical eligibility, dispatch probe, replay, and publication rollback: passed on the records listed in the gate file.

Fault injection for the same gates is in `tests/test_track7d1.py`. A missing evidence bundle is `UNKNOWN` and cannot promote Hybrid.

## Performance gates

| Gate | Fresh result | Target | Status |
|---|---:|---:|---|
| Heavy low-opportunity overhead vs Track 6C | 2.6% | ≤ 25% | Met on the organic sphere |
| Net elapsed benefit vs Track 6C on the new held-out set | +1,820.7 s | Positive | Met |
| Held-out constraint violations | 0 | 0 | Met |
| Aggregate preparation reduction vs Track 7D APMS Standard | 51.29% on the frozen 25-pair file | ≥ 50% | Met for that historical file only |
| Median preparation reduction vs APMS Automatic | not remeasured | ≥ 25% | Incomplete |
| Unnecessary-search reduction vs APMS Automatic | not remeasured | ≥ 50% | Incomplete |
| Opportunity retention vs a fresh Standard arm | not remeasured | ≥ 95% / ≥ 85% | Incomplete |
| Overhang recovery | not recovered (1,492 s vs Standard's 1,457 s) | preserve the saving | Not met |

Incomplete gates block promotion. The thresholds were not changed after the run.

## What the fresh slices do show

- Flat plaque, PLA: 1,456 s to 1,379 s, three real launches.
- Decorative relief panel: history changed the verified result from 2,566 s to 1,597 s.
- Functional bracket: three launches and no predicted print-time change. That search was not worth its preparation.
- Heavy organic mesh: one launch, same predicted print as Track 6C, 2.6% preparation overhead.

## Rollback

Set `AI3D_MANUFACTURING_ENGINE=track6c` or pass `--engine track6c`. Existing projects keep their stored manufacturing configuration. This does not start a print.

Physical strength, fit, and surface quality remain unmeasured.
