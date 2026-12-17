# Track 7E — Cloud release audit and search correction

Starting commit: `7f9213402ca1c98dddb3d78a9ceb285eb34ec211`.

Production engine is Track 6C. Promotion status is `PENDING_TRACK7E1_WORKSTATION_REQUALIFICATION`. Hybrid remains selectable. Historical influence stays off unless a caller enables it. This track did not start a print and did not promote an engine from cloud evidence.

## What was wrong with the Track 7D.3 promotion

The published decision reused the Track 7D.2 held-out rows. The fresh six-family release population, which is in `reports/track7d3_results.json`, tells a different story. An auditor that does not import `studio.optimizer.metrics` reconstructs:

| Engine | Preparation | Predicted printing | Filament | Launches |
|---|---:|---:|---:|---:|
| Track 6C | 41.2102s | 25,265s | 131.41g | 14 |
| APMS Automatic | 189.5235s | 25,113s | 131.28g | 76 |
| APMS Standard | 234.6895s | 24,793s | 130.66g | 90 |
| Hybrid, no history | 132.1513s | 25,113s | 131.28g | 52 |
| Hybrid, with history | 131.6649s | 25,113s | 131.28g | 52 |

| Metric | Published held-out figure | Fresh population |
|---|---:|---:|
| Median preparation reduction vs Automatic | 29.10% | 37.29% |
| Aggregate preparation reduction vs Standard | 53.05% | 43.69% |
| Opportunity retention by magnitude | 99.87% | 32.35% |
| Opportunity retention by count | 100% | 50% |
| Launch reduction vs Automatic | 44.12% | 31.58% |
| Net benefit vs Track 6C | 691.9s | 61.1s |

The 43.69% preparation reduction misses the 50% gate. The 32.35% magnitude retention misses the 95% gate. The promotion also copied `heavy_overhead_vs_track6c = -0.2255` instead of measuring it on the release population. `session_elapsed_s` on that report is 100.694s, which is the last process wall clock, not the accumulated slicer time.

## Contoured handle

| Material | Track 6C | APMS Standard | Hybrid |
|---|---:|---:|---:|
| PLA | 1,858s | 1,662s | 1,858s |
| PETG | 1,927s | 1,803s | 1,927s |

Hybrid selected `ADAPTIVE_SEARCH`, expected about 13s of benefit, and stopped with `SEARCH_SPACE_EXHAUSTED` on a different configuration fingerprint from Standard. The committed row does not store the Standard process settings. Attribution is `MISSED_PARAMETER_INTERACTION`, confidence medium. The search now keeps one interaction slot for a layer-height and infill-pattern pair that is not the best single on both axes, and the cost prior treats a curved part with a few hundred to a few thousand predicted seconds as worth a bounded search. That is not a claim that the handle winner has been recovered.

## Other corrections

- Bare `petg` resolves to Generic PETG when that profile is present. It does not become Bambu PETG HF. An explicit PETG HF request still selects the HF profile.
- A sliced 3MF is chosen by publication path or checksum. More than one artifact without an identity is `UNKNOWN`.
- A missing applicable calibration value is `UNKNOWN`, not a match.
- Engines without routing metadata are `UNKNOWN` justification, not automatically unnecessary work. Retrospective value uses the print-time outcome and ignores the routing label.
- Promotion requires the qualification gates, an agreeing independent audit, `derived_from_records`, and population class `FRESH_RELEASE` or `INDEPENDENT_FINAL_QUALIFICATION`.

## Cloud limits

`rtree` cannot load `spatialindex_c-64.dll` here, so printability tests that ray-cast fail. Bambu Studio is not installed. Replay of the fresh release is winner-only. Synthetic regret was checked on 30 families and 4 seeds, not 100 instances per family.

Windows qualification:

```powershell
.\scripts\Validate-Track7E.ps1 -Mode Preflight
.\scripts\Validate-Track7E.ps1 -Mode Smoke
.\scripts\Validate-Track7E.ps1 -Mode AcquireMissingEvidence
.\scripts\Validate-Track7E.ps1 -Mode Full
.\scripts\Validate-Track7E.ps1 -Mode Audit
```

See `docs/TRACK7E1_WINDOWS_RUNBOOK.md`.
