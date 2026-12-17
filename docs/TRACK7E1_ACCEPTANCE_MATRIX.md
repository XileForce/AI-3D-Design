# Track 7E.1 acceptance matrix

| Gate | Result and evidence |
| --- | --- |
| Default and explicit selection | CLI/API/WebViewer contract tests in `tests/test_track7e1_defaults.py`; no visual inspection. |
| Production Windows path | Entry-point spy and subprocess injection in `tests/test_track7e1_harness.py`; real workstation still blocked. |
| Mock smoke and rejection | Seven independently audited cases, six mock launches. Failed settings, missing/corrupt output, material mismatch, absent ironing, timeout and subprocess failure do not qualify. |
| Mock Full and resume | 222 jobs accounted for, 147 completed; 75 original fixtures/reference jobs unavailable. Two interruptions, artifact repair and stale identity checked; uninterrupted comparison not run. |
| Missing evidence | Typed queue in `reports/track7e1_missing_evaluations.json`; historical build, assignments and artifacts not recovered. End-to-end acquisition not qualified. |
| Production benchmark | Production APMS, Hybrid and Track 6C preparation executed. See synthetic and algorithm comparison reports. |
| Family semantics | Thirty generated labels/behaviors; independent semantic acceptance for every family is incomplete. |
| Ablations | Four paired variants measured; remaining variants not measured. |
| Audit | New harness audit rejects altered raw records and mock provenance in real-only mode. Synthetic aggregate reconciliation is partial; no real production reconciliation. |
| Contoured handle | `INSUFFICIENT_RECORDED_EVIDENCE`; no causal finding or physical quality claim. |
| Regressions | Targeted optimizer tests pass; broader run not green (legacy Windows long paths and positive-control calibration evidence among failures). |
| No print or promotion | Zero physical prints; Track 6C remains default. |
