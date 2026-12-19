# Track 8C.2 verification summary

This document is generated from `track8c2_acceptance.json`, `track8c2_independent_audit.json`, `track8c2_regression_results.json`, and `track8c2_performance.json`.

## Acceptance result

- Overall status: `FAIL`
- Gates evaluated: `24`
- Status counts: `{"FAIL": 1, "PASS": 23}`

| Gate | Result | Title |
|---|---|---|
| A | `PASS` | Immutable historical registry and baseline provenance |
| B | `PASS` | Original verifier weakness reproduction |
| C | `PASS` | Corrected verifier rejects baseline regressions |
| D | `PASS` | Typed semantic predicate vocabulary |
| E | `PASS` | Complete capability contract registry |
| F | `PASS` | Status and process-exit semantics |
| G | `PASS` | Positive execution controls |
| H | `PASS` | Deterministic negative acceptance breadth |
| I | `PASS` | Property-based invariant campaign |
| J | `PASS` | Verifier source mutation score |
| K | `PASS` | Critical safety source mutations |
| L | `PASS` | Reviewer-regression source mutations |
| M | `PASS` | Independent final adversarial challenge |
| N | `PASS` | Historical Track 8C.1 reaudit correction |
| O | `PASS` | Independent metric reconstruction |
| P | `PASS` | Smoke evidence separated from full qualification |
| Q | `PASS` | Execution-class and physical evidence isolation |
| R | `PASS` | Private local artifact handling |
| S | `PASS` | Verification CLI and deterministic exit semantics |
| T | `PASS` | Streaming scalability and memory behavior |
| U | `FAIL` | Permanent regression protection |
| V | `PASS` | Production safety defaults preserved |
| W | `PASS` | No physical printer interaction or physical overclaim |
| X | `PASS` | Publication artifact reproducibility |

## Regression execution

| Suite | Exit | Outcome | Counts | Runtime |
|---|---:|---|---|---:|
| track8c_applicable_evidence_integration_suite | `0` | `completed` | `{"deselected": 0, "errors": 0, "failed": 0, "passed": 193, "skipped": 0, "xfailed": 0, "xpassed": 0}` | `22.94` s |
| full_tests_directory | `None` | `terminated_after_timeout` | `{"deselected": 0, "errors": 0, "failed": 2, "passed": 432, "skipped": 0, "xfailed": 0, "xpassed": 0}` | `1800.117` s |

When a run is marked `terminated_after_timeout`, counts are partial pytest progress events rather than a final pytest summary and must not be interpreted as a suite pass.

## Streaming scale ceiling

- Receipts: `100000`
- Validation duration: `1.5805019999970682` s
- Peak Python allocation during validation pass: `29.423648834228516` MB
- Throughput: `63271.0366707448` receipts/s

A `PASS` in this summary means the measured artifact satisfies the publication gate; it is not a claim that physical printing, autonomous vision, or full manufacturing qualification has occurred.
