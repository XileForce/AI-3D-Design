# Track 7D.3 production assessment

## Decision

**Option C. Production engine is Hybrid without active historical influence.**

Historical influence stays experimental. Track 7D.2 measured about five seconds of aggregate held-out print-time difference after ironing was preserved, and this track did not find an independent reason to turn history on.

Rollback: `--engine track6c` or `AI3D_MANUFACTURING_ENGINE=track6c`.

## Calibration requalification

The prior gate was `UNKNOWN` because 62 PETG observations were compared with `Bambu PETG HF @BBL H2D.json`, which is not installed. The sliced artifacts name `Bambu PETG HF @BBL H2D 0.4 nozzle`, and that preset is installed (`filament_flow_ratio=0.95`).

Reinspection of the 141 published Track 7D.2 artifacts, without rewriting those results:

| Result | Count |
|---|---:|
| Artifacts checked | 141 |
| Unknown comparisons | 0 |
| Unauthorized calibration changes | 0 |
| Unverified profile substitutions | 0 |

## Corrected held-out performance

The 12 verified Track 7D.2 held-out pairs were reused. Thresholds were not changed.

| Gate | Result | Target |
|---|---:|---|
| Median preparation reduction vs APMS Automatic | 29.10% | ≥25% |
| Aggregate preparation reduction vs APMS Standard | 53.05% | ≥50% |
| Opportunity retention by magnitude | 99.87% | ≥95% |
| Opportunity retention by count | 100% | ≥85% |
| Unnecessary-search reduction vs APMS Automatic | 100% | ≥50% |
| Total slicer-launch reduction (not a promotion gate) | 44.12% | reported separately |
| Heavy dragon overhead vs Track 6C | −22.55% | ≤25% |
| Baseline-only overhead | −0.058s | ≤0.5s |
| Net elapsed benefit vs Track 6C | +691.9s | positive |
| Net elapsed benefit vs APMS Automatic | +70.7s | positive |

Unnecessary search counts extra launches that were not justified when the decision was made. APMS Automatic has no such decision and its extra launches count. Hybrid searches that carried a positive expected benefit do not. That is why unnecessary-search reduction is 100% while total launch reduction remains 44.12%.

## Fresh Bambu Studio repairs

Fresh launches in the final checkpoint: **334**. The first session took 805.6s. The brim-compiler rerun of the eight failed cover optimizer arms took 100.7s. The failed first cover attempts are not in the 334.

| Case | Result |
|---|---|
| Precision sliding cover, PLA and PETG, five engines | Verified. Embedded brim is `outer_only`. Hybrid PLA print time 2,883s versus Track 6C 2,991s. |
| Saturn V rocket body, PETG, strict support-free | Track 6C and Hybrid both verified, 7,658s predicted, about 9.3–9.9s preparation. |
| Hinged clip, strict support-free | Rejected before slicing for `horizontal_lip`. |
| Hinged clip, automatic supports | Track 6C and Hybrid verified, 978s. |
| Original F-1 cluster | Rejected for `shallow_overhang` and `unsupported_horizontal`. |
| Corrected F-1 cluster | Both engines verified, 1,010s, strict support-free. |
| Six new release families, PLA and PETG, five engines | Verified. No applied-settings failures. |

Physical print quality, fit, and adhesion are still unmeasured. No print was started.
