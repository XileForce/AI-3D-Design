# Track 7E.1 acceptance matrix

| Gate | Result and evidence |
| --- | --- |
| Default and explicit selection | CLI/API/WebViewer contract tests in `tests/test_track7e1_defaults.py`; no visual inspection. |
| Production Windows path | Entry-point spy and subprocess injection in `tests/test_track7e1_harness.py`; real workstation still blocked. |
| Mock smoke and rejection | Seven independently audited cases, six mock launches. Failed settings, missing/corrupt output, material mismatch, absent ironing, timeout and subprocess failure do not qualify. Unexpected support extrusion is rejected after an injected subprocess launch; unexpected floating geometry is rejected before launch, and neither is credited as an expected rejection. |
| Mock Full and resume | 222 jobs accounted for, 147 completed; 75 original fixtures/reference jobs unavailable. Two interruptions, artifact repair and stale identity checked; uninterrupted comparison not run. |
| Missing evidence | Typed queue in `reports/track7e1_missing_evaluations.json`; historical build, assignments and artifacts not recovered. End-to-end acquisition not qualified. |
| Production benchmark | 3,000 held-out instances; atomic per-instance shards. Production APMS, Hybrid and Track 6C preparation executed. Frozen 7D.3 measured separately with its native budget policy. |
| Family semantics | 28/30 verified as distinct: `reports/track7e1_semantic_acceptance.json`. `quality_floor` and `cache_incompatible` are excluded from the 2,800-instance verified-distinct cohort, not erased from the full population. |
| Ablations | Nine paired variants measured with seed-block intervals. No change under a suppression is not proof that the feature has no impact elsewhere. |
| Audit | Arbitrary-path synthetic auditing plus separate same-population reconciliation against recorded 7D.3 production metrics. Not new real slicer qualification. |
| Contoured handle | `INSUFFICIENT_RECORDED_EVIDENCE`; no causal finding or physical quality claim. |
| Regressions | All seven prior failures now pass in targeted Windows reruns: the six legacy path cases use short pytest work-directory names; the Track 7D.2 positive control uses an isolated on-disk PLA preset and checks all current mandatory gate IDs. No exclusions were added. |
| No print or promotion | Zero physical prints; Track 6C remains default. |
