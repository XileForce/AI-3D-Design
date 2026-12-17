# Track 7D.3 — Final Manufacturing Qualification and Production Release

Track 7D.3 repairs the remaining Track 7D.2 release blockers and promotes Hybrid without historical influence.

## Repairs

- **Calibration.** Generic PETG and Bambu PETG HF stay distinct. A bare `petg` request resolves the installed nozzle preset `Bambu PETG HF @BBL H2D 0.4 nozzle.json`. An explicit missing variant is not replaced. Reinspection uses the filament preset embedded in the published 3MF.
- **Brim.** Planner name `outer_brim` compiles to the Bambu Studio value `outer_only` in both the planner and the optimizer compiler. An unsupported brim name is not treated as applied. Real slices of the precision sliding cover embed `brim_type=outer_only`.
- **Saturn V.** A tall part with a real footprint is an adhesion caution, not a support requirement. Warn-level `bed_contact_stability` no longer blocks `strict_support_free`. The original rocket body slices again.
- **Hinged clip.** Overlapping shells that touch a bed-supported body are not floating regions. The clip's inward nub is a real horizontal lip, so strict support-free rejection stays, and automatic preparation slices with supports.
- **Metrics.** Total slicer-launch reduction and unnecessary-search reduction are separate. A reference improvement that removes ironing is not an opportunity the new engine must capture.

## Production default

`PRODUCTION_ENGINE = "hybrid"`. Historical influence is off unless a caller sets `enable_history=True`. Rollback does not regenerate geometry:

```text
--engine track6c
AI3D_MANUFACTURING_ENGINE=track6c
```

An empty engine on a new brief uses the production default. A stored `track6c` choice stays on Track 6C.

## Evidence

See `docs/TRACK7D3_PRODUCTION_ASSESSMENT.md` and `reports/track7d3_*`.
