# Track 8C.2 mutation and adversarial testing

Track 8C.2 treats negative acceptance as a first-class verification requirement. A verifier crash is never counted as detection; every mutation must first preserve a passing positive control and produce a verified semantic change before rejection is measured.

## Positive controls

`benchmarks/track8c2/positive_controls.py` constructs 44 execution-backed controls and evaluates them through the real contract evaluator.

Measured result in `reports/track8c2_positive_controls.json`:

- controls: 44
- passed controls: 44
- unexpected exceptions: none reported by the control schema

The controls include valid A-Z evidence, subgates E1-E5 and H1-H7, the separate `real_slicing_smoke` contract, allowlisted private-frame and single-frame limitations, a pending physical-print lifecycle, a realistic execution failure, and compatible schema-v1 provenance.

## Deterministic evidence mutations

`benchmarks/track8c2/deterministic_mutations.py` executes 170 deterministic cases. For each case it constructs the positive control, verifies the unmutated control, applies the mutation, verifies that a semantic change occurred, runs the real verifier or reconstruction implementation, and records findings separately from crashes.

Measured result in `reports/track8c2_deterministic_mutations.json`:

- total cases: 170
- detected cases: 170
- detection rate: 1.0
- unexpected exceptions: 0

Category results:

| Category | Detected |
|---|---:|
| contradictory observations | 16/16 |
| duplicate and population | 19/19 |
| manufacturing and slicing | 17/17 |
| missing or incompatible evidence | 16/16 |
| observer and queue | 17/17 |
| optimizer execution | 17/17 |
| provenance and campaign | 17/17 |
| reporting and aggregation | 5/5 |
| safety and routing | 11/11 |
| type, range, and semantic mutations | 22/22 |
| vision and physical evidence | 13/13 |

The cases cover false booleans, zero counts, int/bool confusion, bytes-as-string, NaN/Inf, negative durations, removed algorithms, altered post-execution configurations, unevaluated selections, altered summary means, removed families, duplicated trials, swapped fingerprints, unrelated images, wrong occurrences, confirmation reuse, pre-freeze confirmation, synthetic-for-live substitution, baseline-for-pairwise substitution, mocked slicers, wrong engines, missing physical failures, and contradictory terminal states.

## Property-based invariants

`benchmarks/track8c2/property_tests.py` uses Hypothesis over ten invariants:

1. evidence weakening
2. contradiction detection
3. duplicate invariance
4. ordering invariance
5. campaign isolation
6. identity preservation
7. metric consistency
8. physical-evidence isolation
9. safety monotonicity
10. missing-data behavior

Measured benchmark result in `reports/track8c2_property_tests.json`:

- properties: 10
- examples per property in benchmark mode: 550
- total examples: 5,500
- violations: 0

The permanent pytest suite uses a smaller fast-mode example count while retaining the same invariants.

## Verifier source mutation testing

`benchmarks/track8c2/verifier_mutation_testing.py` copies `studio/` into isolated temporary overlays, verifies that every exact mutation target occurs exactly once, applies one source mutation, and executes a targeted subprocess driver with a bounded timeout. The real working tree is never mutated.

Measured result in `reports/track8c2_verifier_mutation_score.json`:

- total mutants: 54
- executed mutants: 54
- killed mutants: 52
- surviving mutants: 0
- equivalent mutants: 2
- invalid mutants: 0
- timeouts: 0
- non-equivalent mutation score: 52/52 = 1.0
- critical safety mutants: 10/10 killed
- original reviewer-regression mutants: 6/6 killed

The two equivalent mutants are documented defensive redundancies: a duplicate NaN/Inf equality guard and a receipt chronology branch already unreachable after strict schema validation. They were executed, not merely excluded by inspection.

## Final cross-field challenge

`benchmarks/track8c2/final_challenge.py` freezes the SHA-256 fingerprint of `studio/evidence/` and executes 34 fresh cross-field and multi-receipt combination attacks. These include the ten mandatory combinations covering wrong artifact/input association, occurrence mismatch, cross-campaign engine reuse, incompatible protocols, retry-inflated populations, collapsed populations, pre-freeze confirmation, incompatible runtime configuration, smoke mislabeled as qualification, and incomplete receipts combined into a false complete execution.

Measured result in `reports/track8c2_final_challenge.json`:

- total cases: 34
- detected cases: 34
- mandatory cases: 10/10 detected
- unexpected exceptions: 0
- current verifier fingerprint recorded in the report

These challenges are self-generated internal adversarial tests. They are strong regression evidence, but they are not independent external review and remain subject to subsequent external independent review.
