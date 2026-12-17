# Track 7D — Production Promotion Assessment

**Current Production Default:** `PRODUCTION_ENGINE = "track6c"` (retained).  
**Evidence Basis:** `525` real Bambu Studio `02.09.02.65` invocations in [reports/track7d_results.json](file:///c:/Github/AI-3D-Design/reports/track7d_results.json) and [reports/track7d_promotion_decision.json](file:///c:/Github/AI-3D-Design/reports/track7d_promotion_decision.json).

## Gate Evaluation

1. **Mandatory Correctness Gates:** **10 / 10 PASS** (`0` blocking violations, `0` unverified publications, `0` strict support-free violations, `0` cache/mock contaminations, `0` unaccounted slicer launches, `0` physical prints initiated).
2. **Held-Out Independent Geometries (8 families):** **PASS** (`100%` magnitude retention, `+151.32s` net benefit vs Track 6C).
3. **Development Performance Gates (Partial):**
   - Net elapsed-time benefit vs Track 6C: **`+268.38s`** (Pass)
   - Net elapsed-time benefit vs APMS Automatic: **`+4.85s`** (Pass)
   - Preparation reduction vs APMS Standard: **`51.3%`** (`358.85s` vs `736.67s`, Pass `>= 50%`)
   - Opportunity retention: **`87.41%`** magnitude (target `>= 95%`), **`71.43%`** count (target `>= 85%`) — missed `overhang` PLA/PETG due to 4-trial budget cap.
   - Heavy low-opportunity mesh (`dragon`) overhead vs Track 6C: **`+108.79%`** (`150.71s` vs `72.18s`, target `<= 25%`) — `dragon` routed to `TARGETED_SEARCH` (3 launches) instead of `BASELINE_ONLY` because `balanced` print-time savings estimate scaled linearly with 9h print duration.

## Promotion Decision

Per Phase 13.1, gates are not weakened after observing results. **Retain `PRODUCTION_ENGINE = "track6c"`** as the safe default, while exposing `hybrid` (`7d.ahm.1`) via `--engine hybrid`, `AI3D_MANUFACTURING_ENGINE=hybrid`, and the WebViewer advanced engine selector. Full promotion of `hybrid` requires calibrating organic-mesh `BASELINE_ONLY` thresholds and increasing `overhang` targeted budget so `dragon` overhead `<= 25%` and retention `>= 95% / 85%` pass on fresh real-slicer runs.

## Rollback

```powershell
$env:AI3D_MANUFACTURING_ENGINE = "track6c"
.\.venv\Scripts\python.exe -m studio.cli slice <project> --engine track6c
```
