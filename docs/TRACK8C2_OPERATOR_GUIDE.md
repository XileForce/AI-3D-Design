# Track 8C.2 operator guide

This guide covers routine independent verification. It does not print, control the printer, or modify the immutable Track 8C.1 registry.

## Fast core regression

Windows PowerShell:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/evidence/ tests/test_track8c1_evidence.py tests/test_track8c1_queue.py -q
```

Linux/macOS shell:

```bash
python -m pytest tests/evidence/ tests/test_track8c1_evidence.py tests/test_track8c1_queue.py -q
```

The measured core evidence suite completes in well under 60 seconds on the reference workstation. Larger repository-wide tests may exercise optional workstation integrations and are recorded separately in `reports/track8c2_regression_results.json`.

The extended applicable integration command used for publication is:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/evidence/ tests/test_track8c1_evidence.py tests/test_track8c1_queue.py tests/test_track8c.py tests/test_track8b_core.py tests/test_track8a.py tests/test_track7e1_defaults.py tests/test_track7e_acceptance.py -q
```

Its published measured result is 193 passed, 0 failed, exit 0. The complete `pytest tests/ -q` run is separately recorded as a 1,800-second timeout, not as a pass.

## CLI targets

```powershell
.\.venv\Scripts\python.exe -m studio.cli verify acceptance --json
.\.venv\Scripts\python.exe -m studio.cli verify all --json
.\.venv\Scripts\python.exe -m studio.cli verify schema --registry reports/track8c1_evidence_registry.jsonl --json
.\.venv\Scripts\python.exe -m studio.cli verify observer --registry <receipts.jsonl> --json
.\.venv\Scripts\python.exe -m studio.cli verify vision --registry <receipts.jsonl> --json
.\.venv\Scripts\python.exe -m studio.cli verify optimizer --registry <receipts.jsonl> --json
.\.venv\Scripts\python.exe -m studio.cli verify manufacturing --registry <receipts.jsonl> --json
.\.venv\Scripts\python.exe -m studio.cli verify safety --registry <receipts.jsonl> --explain
```

Available targets are `evidence`, `schema`, `integrity`, `observer`, `camera`, `vision`, `feedback`, `browser`, `optimizer`, `manufacturing`, `safety`, `acceptance`, `mutations`, and `all`.

## Important flags

- `--campaign ID`: require campaign compatibility with `ID`.
- `--registry PATH`: read a JSONL/JSON receipt registry instead of the default historical registry.
- `--protocol PATH`: supply an expected protocol/campaign JSON document.
- `--strict`: use deterministic evidence semantics in audit mode and reject unallowlisted limitation promotion.
- `--audit-only`: read-only reporting mode. Without `--strict`, a cleanly completed audit exits 0 even when historical evidence is invalid; the underlying evidence exit code remains in the JSON payload. With `--strict`, evidence semantics determine the exit code.
- `--json`: emit machine-readable output.
- `--output PATH`: also write the JSON report to a file.
- `--local-artifacts`: require full local artifact verification.
- `--sanitized`: evaluate as sanitized independent review, where private local artifacts may be explicit limitations.
- `--explain`: print per-gate `Verdict`, `Verified`, `Missing`, `Conflicting`, and `Next required action` sections.
- `--negative`: backwards-compatible alias for the deterministic mutation suite.

## Exit codes

| Exit | Meaning | Operator action |
|---:|---|---|
| 0 | Applicable mandatory requirements passed. | Preserve the evidence; no corrective action. |
| 1 | Validation failed. | Inspect valid evidence that supports a capability failure. |
| 2 | Dependency unavailable. | Restore the dependency; do not infer success or failure. |
| 3 | Evidence missing, invalid, or incompatible. | Re-execute with complete typed compatible evidence. |
| 4 | Population incomplete. | Complete the logical-job denominator. |
| 5 | Internal verifier error. | Treat as a verifier defect; do not count as evidence. |

## Mandatory negative acceptance

```powershell
.\.venv\Scripts\python.exe -m studio.cli verify mutations --json
```

Expected committed behavior is 170/170 deterministic mutations detected with zero unexpected exceptions. A nonzero exit, lower count, or verifier exception is a regression.

## Historical Track 8C.1 audit

```powershell
.\.venv\Scripts\python.exe -m studio.cli verify acceptance --campaign track8c1 --strict --audit-only --json
```

The immutable historical registry is intentionally incompatible with the corrected v2 contracts. The measured strict audit exits 3 with 24 `INVALID_EVIDENCE`, 1 `INCOMPATIBLE_EVIDENCE`, and 1 `PENDING_REAL_PHYSICAL_PRINT` gate outcomes. This is an evidence correction, not proof that every historical capability physically failed.

## Performance benchmark

```powershell
.\.venv\Scripts\python.exe benchmarks/track8c2/performance_benchmark.py
```

The benchmark uses synthetic receipts in temporary files only. It never touches production registries, physical-experience storage, printer state, or remote services.

## Full publication

```powershell
.\.venv\Scripts\python.exe benchmarks/track8c2/publish_results.py
```

By default the publisher executes the declared regression suites, exports the contract registry, records environment and artifact checksums, evaluates publication gates A-X from measured artifacts, derives acceptance, and writes the summary and remaining-work reports. The full `tests/` command is bounded at 1,800 seconds; on the reference publication run it did not complete within that bound, so publication gate U remains `FAIL`. When regression output has just been captured by an operator-run suite, `--use-existing-regression` reuses that exact artifact and records `tests_executed_by_publisher=false` rather than silently rerunning or hiding the provenance.

## Full verification campaign

For a complete local reproduction, run in order:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/evidence/ tests/test_track8c1_evidence.py tests/test_track8c1_queue.py -q
.\.venv\Scripts\python.exe benchmarks/track8c2/positive_controls.py
.\.venv\Scripts\python.exe benchmarks/track8c2/deterministic_mutations.py
.\.venv\Scripts\python.exe benchmarks/track8c2/property_tests.py
.\.venv\Scripts\python.exe benchmarks/track8c2/verifier_mutation_testing.py
.\.venv\Scripts\python.exe benchmarks/track8c2/final_challenge.py
.\.venv\Scripts\python.exe benchmarks/track8c2/reaudit_track8c1.py
.\.venv\Scripts\python.exe benchmarks/track8c2/performance_benchmark.py
.\.venv\Scripts\python.exe benchmarks/track8c2/publish_results.py
```

Do not edit `reports/track8c1_evidence_registry.jsonl` or the original `reports/track8c1_*.json` files while reproducing results.
