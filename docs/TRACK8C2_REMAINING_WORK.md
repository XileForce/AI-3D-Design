# Track 8C.2 remaining technical work

Track 8C.2 verifies evidence integrity and exposes the gaps in prior acceptance claims. It does not complete the missing physical, manufacturing, or calibrated vision work.

## Evidence unavailable for independent review

1. **Private camera frames and privacy-scoped artifacts.** Sanitized independent reviewers cannot inspect local-private image content. Missing private evidence must remain an explicit limitation or missing-evidence outcome; it cannot become an unqualified pass.
2. **Historical Track 7D.3 population.** 43 outstanding historical jobs remain unexecuted even though the isolated worktree, revision, script hash, and manifest hash were verified.
3. **Real Bambu Studio slicing population.** The historical slicing evidence contains 5 smoke slices over 2 unique STL probes. It is not the full 46-case population; the reconstruction records a 41-case gap, 5 missing estimated print durations, and 5 missing filament measurements.
4. **Labeled physical defect dataset.** There is no committed population of occurrence-aligned physical defect examples with independent labels and calibration sufficient for autonomous rejection.
5. **Real physical print lifecycle.** Gate Z remains `PENDING_REAL_PHYSICAL_PRINT`. No complete physical start-to-terminal lifecycle has been independently verified.
6. **Autonomous calibrated vision.** The committed model timings are real local single-frame inference measurements. They do not establish autonomous observer integration, temporal inspection, or calibrated defect detection.
7. **Contoured-handle alternatives.** Reconstruction shows 0/3 alternatives verified and contradicts treating `NEVER_GENERATED` as successful qualification.
8. **Repository-scale regression completion.** The complete 522-test `tests/` suite did not finish within the documented 1,800-second publication timeout. Captured progress accounted for 432 passes and 2 reproducible failures before termination, and repeated py-spy stacks placed the interruption inside the 222-job Track 7E.1 full-harness interruption test. The two inferred failures were rerun directly and failed again: `test_track5c.py::test_strong_bracket_reinforcement_and_applied_slice` lacks the synthetic `Generic PETG @BBL H2D.json` profile it requests, while `test_track7e1_harness.py::test_preflight_blocks_each_missing_dependency[exe]` returns `WINDOWS_PREFLIGHT_PASSED` instead of `BLOCKED_DEPENDENCY` on this workstation. Publication gate U therefore remains `FAIL`; this is a regression-operability/code-or-test-isolation limitation, not evidence of a hardware-only skip.

## Software trust-boundary limitations

- Schema-v2 receipts and checksums are software instrumentation, not hardware-backed proof of execution.
- A malicious or compromised producer can still fabricate events before they enter instrumentation.
- Artifact checksums prove file content at verification time, not the physical truth of the event represented by the file.
- Self-generated final challenges are internal testing and remain subject to external independent review.
- Git revision and scoped source fingerprints identify software inputs but do not prove machine, operator, slicer, or printer identity.
- Sanitized publication necessarily omits some local-private evidence; absence of that evidence must stay visible.

## Track 8C.3 prerequisites

1. **Complete schema-v2 execution capture.** Re-execute observer, camera, queue, browser, feedback, optimizer, manufacturing, and safety workflows with complete typed observations, artifact references, lineage, protocol identity, and campaign isolation.
2. **Full real slicing qualification.** Execute the complete 46-case real Bambu Studio population with identical case coverage per engine, verified output artifacts, nonzero/valid duration and material measurements, complete logical-job denominators, and explicit separation from smoke tests.
3. **Historical replay completion.** Execute the outstanding 43 Track 7D.3 jobs under the exact qualified policy or preserve them explicitly as incomplete historical evidence.
4. **Physical lifecycle evidence.** Run and independently verify at least one complete physical print lifecycle, including start, telemetry, occurrence-aligned inspection, terminal state, artifact preservation, and operator/physical outcome records.
5. **Labeled vision dataset.** Collect diverse occurrence-aligned physical defect and non-defect frames with independent labels, calibration targets, temporal sequences, and privacy-aware sanitized derivatives.
6. **External review.** Submit the verifier architecture, mutation methodology, final challenge set, and publication artifacts to independent external review.
7. **Stronger attestation.** Where required, add hardware-backed or externally witnessed execution evidence rather than relying only on software-produced receipts.
8. **Regression operation.** Keep the fast evidence suite, deterministic mutations, property tests, verifier source mutation testing, performance benchmark, and publication audit running before any production promotion. Fix the reproducible Track 5C/Track 7E.1 preflight failures and make the 222-job Track 7E.1 full-harness interruption test economically executable before requiring the complete `tests/` suite as a routine release gate.

## Explicit non-goals

Track 8C.3 must not weaken contracts merely to make incomplete evidence pass, must not convert missing numeric measurements into zero, must not count retries as independent jobs, must not promote smoke tests into full qualification, and must not interact with the physical printer solely to satisfy software acceptance reporting.
