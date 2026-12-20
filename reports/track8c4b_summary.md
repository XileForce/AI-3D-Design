# Track 8C.4B workstation summary

Production remains Track 6C. Historical influence remains off. No print was started.

## Preflight and smoke

- Bambu Studio `02.09.02.65`
- Exact H2D profiles present, including Generic PETG and Bambu PETG HF 0.4 nozzle
- 24/24 geometry hashes matched
- Historical revision `7f92134` present
- Seven smoke entries passed, including Generic PETG identity and missing-variant rejection
- Independent smoke audit passed

## Process repair

Installed Studio ships `0.24mm Standard @BBL H2D.json`, not `0.24mm Draft @BBL H2D.json`. The 0.4 mm map now uses the installed preset. A missing mapped process fails closed.

## Historical, handle, F-1

- Historical jobs accounted: 43/43
- Succeeded: 41
- Rejected: 2 (`original_f1_engine_cluster` PLA and PETG)
- Failed: 0
- Original F-1: 10/10 rejected
- Corrected F-1: 10/10 succeeded
- Handle diagnosis recorded generation, compilation, slice, verification, and selection for 25 cases

## Frozen comparison, quantity 1

Protocol SHA-256: `6b1e63f3388d37f16b586f6e7ba7f18dee6650ce54142e681cc552df5a05f92f`

Quality-equivalent rows keep the same supports, layer height, and wall loops. Layer-height or wall-loop changes are reported separately.

Slicer-predicted duration is not a measured print time. No physical strength, fit, surface, or completion claim is made.
