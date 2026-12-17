# Track 7D.1 qualification summary

Fresh Bambu Studio runs on this workstation. Frozen Track 7D numbers are cited only for the historical preparation-time correction. No print was sent to the printer.

- Algorithm: `7d1.ahm.1`
- Slicer: Bambu Studio, recorded in `reports/track7d1_results.json`
- Real slicer launches in the fresh matrix: **125**
- Fresh qualification wall clock: **495.12 s**, plus a **71.5 s** overhang reslice
- Production decision: **`track6c`**

## Corrected Track 7D preparation comparison

The Track 7D promotion math compared Hybrid preparation with Track 6C preparation and labeled the ratio as a reduction versus APMS Standard. Recomputed from `reports/track7d_results.json` on the 25 development pairs:

| Population | Preparation |
|---|---:|
| APMS Standard | 736.672 s |
| Hybrid with history | 358.851 s |
| Aggregate reduction | 51.29% |

## Fresh held-out matrix

Twelve new geometry families, PLA, plus four of those families in PETG. Hybrid with history versus Track 6C on the comparable verified pairs:

- Track 6C preparation / predicted print: **65.429 s / 35,689 s**
- Hybrid preparation / predicted print: **144.744 s / 33,789 s**
- Predicted print-time reduction: **1,900 s**
- Net elapsed-time benefit: **+1,820.686 s** (still **+854.254 s** after removing the largest single benefit)

## Routing

History-enabled runs: targeted search 12, adaptive search 3, baseline only 5. Baseline-only is now a real outcome. It was not selected at all in the Track 7D history-enabled matrix.

## Cases

| Case | Track 6C print | Hybrid print | Hybrid launches | Route |
|---|---:|---:|---:|---|
| Flat plaque, PLA | 1,456 s | 1,379 s | 3 | Targeted search |
| Functional bracket, PLA | 1,900 s | 1,900 s | 3 | Targeted search |
| Overhang, PLA | 1,492 s | 1,492 s | 5 | Adaptive search |
| Heavy organic sphere | 11,015 s | 11,015 s | 1 | Baseline only |

Heavy-organic preparation overhead versus Track 6C was **2.6%**. The overhang case still did not reach the 1,457 s result recorded for APMS Standard in Track 7D. Five fresh slices exhausted the generated candidate list without that configuration.

## History

15 of 21 history-enabled runs retrieved compatible records from the development-training snapshot and proposed warm starts. On the held-out decorative relief panel, history-off stayed at 2,566 s (4 launches) and history-on selected 1,597 s (3 launches). That difference is a real slice result, not a confidence claim. Historical confidence on that case was 0.241, so the router did not treat the prior as strong; the warm-started configuration was still sliced and verified on this mesh.

## Promotion

All 13 mandatory evidence gates passed on the fresh records (`reports/track7d1_gate_evidence.json`). Hybrid is not the production default. The fresh matrix did not include a new APMS Automatic or APMS Standard arm, so the median-preparation and unnecessary-search gates against those engines are incomplete. Incomplete performance evidence keeps `PRODUCTION_ENGINE` at `track6c`.

Rollback: `AI3D_MANUFACTURING_ENGINE=track6c` or `--engine track6c`.
