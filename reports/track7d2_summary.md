# Track 7D.2 Real Bambu Studio Qualification Summary

- **Git commit:** `3a2bb47f3567a8b398f41cbbefa5feaa497c519f`
- **Bambu Studio:** `02.09.02.65`
- **Total real Bambu Studio launches:** `632`
- **Total elapsed:** `231.35s`
- **Mandatory gates passed:** `False` (blocking: `['unauthorized_calibration_changes']`)
- **Promotion decision:** Option `A` -> `track6c` (Retain Track 6C as production default (Option A). Mandatory gates passed=False (blocking=['unauthorized_calibration_changes']), performance targets passed=False.)

## Held-Out 8-Family (16 PLA/PETG) Engine Comparison

| Engine | Count | Median Prep (s) | Total Prep (s) | Total Print (s) | Filament (g) | Launches |
|---|---:|---:|---:|---:|---:|---:|
| `track6c` | 12 | 4.558 | 52.069 | 36469.0 | 226.21 | 16 |
| `apms_automatic` | 12 | 16.197 | 182.862 | 35717.0 | 225.19 | 68 |
| `apms_standard` | 12 | 19.4 | 234.629 | 35718.0 | 225.19 | 84 |
| `hybrid_7d1_ref` | 12 | 10.794 | 110.06 | 33805.0 | 225.31 | 38 |
| `hybrid_no_history` | 12 | 10.886 | 110.17 | 35719.0 | 225.19 | 38 |
| `hybrid_with_history` | 12 | 10.429 | 109.69 | 35714.0 | 225.18 | 38 |
