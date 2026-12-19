# Track 8C.2 independent evidence verification

Track 8C.2 replaces presence-only, producer-reported acceptance with independently evaluated, typed, replayable evidence contracts. Its central result is not a claim that the printer, vision system, or manufacturing optimizer is production-qualified. It is a verified evidence system that can distinguish valid evidence, invalid evidence, missing evidence, incompatible evidence, incomplete populations, capability failure, and a still-pending real physical print.

## Milestones

| Milestone | Commit subject | Result |
|---|---|---|
| 8C.2A | Reproduce historical acceptance integrity failures | Reproduced all 6 original false-pass acceptance failures against the immutable Track 8C.1 registry. |
| 8C.2B | Introduce typed semantic evidence contracts | Added schema v2, strict validation, 22 typed predicates, 10 explicit statuses, deterministic exit codes, contracts, validators, and artifact verification. |
| 8C.2C | Implement capability-specific verification | Added contract evaluation across observer, camera, vision, feedback, browser, optimizer, manufacturing, and safety capabilities. |
| 8C.2D | Add provenance and independent metric reconstruction | Added lineage, campaign compatibility, duplicate handling, source fingerprinting, population reconciliation, optimizer budget reconstruction, slicer aggregation, regret decomposition, and statistics reconstruction. |
| 8C.2E | Implement deterministic and property-based adversarial tests | Added 44 positive controls, 170 deterministic evidence mutations, and 10 Hypothesis invariants with 5,500 benchmark examples. |
| 8C.2F | Execute verifier mutation testing and final challenge | Executed 54 verifier source mutants and 34 cross-field final challenges; hardened Gate H occurrence alignment. |
| 8C.2G | Reaudit historical Track 8C.1 evidence | Re-evaluated the immutable historical registry without modifying it; 25 of 26 A-Z verdicts changed, and Gate Z remains pending physical evidence. |
| 8C.2H | Integrate permanent verification CLI and regression protection | Added the reusable `studio.cli verify` interface, streaming validation, performance benchmarks, CI workflow, CLI regression tests, and permanent `AGENTS.md` rules. |
| 8C.2I | Publish independently reproducible verification results | Publishes the contract registry, execution manifest, regression results, independent A-X audit, acceptance verdict, summary, and remaining-work reports. |

## Key measured results

The current measured values are published in machine-readable form under `reports/`:

- baseline reproduction: `reports/track8c2_baseline_reproduction.json`
- positive controls: `reports/track8c2_positive_controls.json`
- deterministic mutations: `reports/track8c2_deterministic_mutations.json`
- property tests: `reports/track8c2_property_tests.json`
- verifier source mutation score: `reports/track8c2_verifier_mutation_score.json`
- final challenge: `reports/track8c2_final_challenge.json`
- Track 8C.1 reaudit: `reports/track8c2_track8c1_reaudit.json`
- metric reconstruction: `reports/track8c2_metric_reconstruction.json`
- streaming performance: `reports/track8c2_performance.json`
- final independent audit and acceptance: `reports/track8c2_independent_audit.json`, `reports/track8c2_acceptance.json`

At the time of publication the committed benchmark artifacts record 44/44 positive controls, 170/170 deterministic evidence mutations detected, 5,500 property examples with 0 violations, 52/52 non-equivalent verifier source mutants killed, 10/10 critical safety mutants killed, 6/6 reviewer-regression mutants killed, and 34/34 final challenges detected. These are internal verification results and remain subject to external independent review.

## Publication outcome

The published A-X audit in `reports/track8c2_independent_audit.json` records 23 `PASS` gates and 1 `FAIL` gate, so `reports/track8c2_acceptance.json` derives overall status `FAIL`. The failing gate is U, permanent regression protection: the targeted 193-test applicable suite passed, but the complete 522-test `tests/` run did not finish within the documented 1,800-second timeout. Captured progress accounted for 432 passes and 2 failures before termination; repeated py-spy stacks showed the interrupted test inside `tests/test_track7e1_harness.py::test_full_three_interruptions_match_uninterrupted`, whose checkpoint manifest contains 222 jobs. This is recorded openly rather than hidden or converted into a pass.

## Reproduction commands

From the repository root on Windows:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/evidence/ tests/test_track8c1_evidence.py tests/test_track8c1_queue.py -q
.\.venv\Scripts\python.exe -m studio.cli verify mutations --json
.\.venv\Scripts\python.exe -m studio.cli verify acceptance --campaign track8c1 --strict --audit-only --json
.\.venv\Scripts\python.exe benchmarks/track8c2/performance_benchmark.py
.\.venv\Scripts\python.exe benchmarks/track8c2/publish_results.py
```

The historical evidence registry `reports/track8c1_evidence_registry.jsonl` is an immutable input. Do not regenerate or edit it as part of reproduction.

## Trust boundary

Track 8C.2 provides strong software-instrumented evidence validation: typed receipts, source fingerprints, disk checksums, lineage, campaign isolation, reconstruction, adversarial testing, and deterministic acceptance semantics. It does **not** provide hardware-backed proof of execution. A compromised producer, modified runtime, or fabricated artifact path outside the verified trust boundary can still require external attestation, physical observation, or independent reproduction.
