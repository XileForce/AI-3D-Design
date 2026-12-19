# Track 8C.2 remaining work

Generated from the measured publication audit and metric-reconstruction artifacts.

## Evidence still unavailable or incomplete

- Real physical print lifecycle evidence remains pending; no complete print start-to-terminal lifecycle is independently verified.
- The historical real-slicing population contains `5` smoke slices over `2` unique STL probes, with `5` missing duration measurements, `5` missing material measurements, and an expected-case gap of `41` cases.
- Track 7D.3 qualification still has `43` outstanding historical jobs unexecuted.
- Contoured-handle alternatives verified: `0/3`; the historical `NEVER_GENERATED` classification is contradicted by reconstructed evidence.
- Private/local camera frames and other privacy-scoped artifacts are not publishable inputs to sanitized independent review; their absence must remain a limitation rather than being silently treated as a pass.
- No labeled physical defect dataset sufficient for calibrated autonomous defect rejection is committed.
- Vision artifacts preserve only single-frame inference measurements for `3` local models; they do not establish autonomous observer inspection or calibrated defect detection.

## Full repository test-suite caveats

- Full-suite exit code: `None`; outcome: `terminated_after_timeout`; timed out: `True`; counts: `{"deselected": 0, "errors": 0, "failed": 2, "passed": 432, "skipped": 0, "xfailed": 0, "xpassed": 0}`; wall-clock duration: `1800.117` s; recorded summary: ``.
- Because the full suite was terminated at the documented timeout, these counts are partial progress events, not a final pytest summary; tests after the interruption point never executed.
- Pytest did not print failing node IDs before termination.
- Node IDs inferred from the two `F` progress positions and the deterministic collected ordering (not printed by pytest before termination):
  - `tests/test_track5c.py::test_strong_bracket_reinforcement_and_applied_slice`
  - `tests/test_track7e1_harness.py::test_preflight_blocks_each_missing_dependency[exe]`
- Interrupted long-running node ID identified by repeated py-spy stacks and collection ordering: `tests/test_track7e1_harness.py::test_full_three_interruptions_match_uninterrupted`.
- Isolated rerun of the two inferred failures: exit `1`, counts `{"errors": 0, "failed": 2, "passed": 0, "skipped": 0}`, runtime `11.55` s.
  - test_track5c.py::test_strong_bracket_reinforcement_and_applied_slice raised FileNotFoundError for missing synthetic profile Generic PETG @BBL H2D.json
  - test_track7e1_harness.py::test_preflight_blocks_each_missing_dependency[exe] returned WINDOWS_PREFLIGHT_PASSED instead of BLOCKED_DEPENDENCY

## Publication gates requiring attention

- `U` is `FAIL`: full_suite_passed_or_environmentally_limited

## Track 8C.3 engineering prerequisites

1. Capture complete schema-v2 receipts for every required live camera, observer, queue, browser, feedback, optimizer, manufacturing, and physical-print capability.
2. Execute the full 46-case real Bambu Studio slicing population with complete duration, material, artifact, engine, and logical-job denominators.
3. Replay or otherwise execute the outstanding 43 historical Track 7D.3 jobs under the exact qualified policy and preserve immutable receipts.
4. Collect a labeled physical-print defect dataset with occurrence-aligned camera frames, independent labels, calibration data, and privacy-aware publication boundaries.
5. Execute and independently verify at least one complete physical print lifecycle before any Gate Z promotion.
6. Obtain external independent review of the self-generated final challenges and publication methodology.
7. Treat software instrumentation as evidence provenance, not hardware-backed proof of execution; stronger execution attestation remains future work.
8. Bound repository-scale regression runtime, fix the reproducible Track 5C/Track 7E.1 preflight failures, and make the 222-job Track 7E.1 full-harness interruption test economically executable before requiring the complete `tests/` suite as a routine release gate.
