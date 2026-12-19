# Track 8C.3 evidence-verification hardening

Track 8C.3 is the corrective follow-on to Track 8C.2. Track 8C.2 built a typed evidence verifier and exposed severe historical acceptance weaknesses. Track 8C.3 begins from an external reviewer mutation set demonstrating that important cross-field semantic inconsistencies can still pass the corrected verifier. The objective is not to make artifacts look successful; it is to make invalid, incomplete, or capability-failing evidence impossible to confuse with valid independent qualification evidence.

## Starting baseline

- Repository: `C:\Github\AI-3D-Design`
- Branch context: `main`
- Pinned starting revision: `3d99c197aeca1eeeffca7101e4ff4964bfbe4d85`
- Campaign ID: `track8c3`
- Production engine baseline: `track6c`
- Historical influence default: disabled
- Physical printer interaction: not part of this software verification milestone

The machine/environment inventory, dependency versions, algorithm identities, candidate-generator identities, source fingerprints, incomplete qualification work, and known regression failures are recorded in:

- `reports/track8c3_baseline_audit.json`
- `reports/track8c3_execution_manifest.json`
- `reports/track8c3_requirement_matrix.json`

## Milestone 8C.3A rule

`studio/evidence/` is frozen during 8C.3A. The six external reviewer mutations must first be reproduced against the unmodified verifier. Only after that baseline is committed may verifier repairs begin. This preserves a clean before/after experiment and avoids retrofitting the reproduction to modified code.

## External reviewer mutation reproduction

`benchmarks/track8c3/reproduce_external_mutations.py` constructs a complete 39-contract positive-control registry using the Track 8C.2 positive-control builders and invokes the real production CLI pathway:

```powershell
.\.venv\Scripts\python.exe -m studio.cli verify all --registry <registry> --strict --audit-only --json --local-artifacts
```

Target `all` is required because `verify acceptance` covers the 26 A-Z gates only, while this reproduction must cover all 39 contracts including E1-E5, H1-H7, and `R_SMOKE`.

The reproduction writes `reports/track8c3_external_mutation_reproduction.json`. A reproduction is counted only when the strict unmodified verifier still returns exit code 0, reports 39/39 `PASS`, and leaves the mutated target gate `PASS` even though the corrected semantic expectation is `INVALID_EVIDENCE` or `FAIL`.

## Milestone 8C.3B repair evidence

`benchmarks/track8c3/verify_external_repairs.py` reruns the original external mutation population through the repaired production strict CLI and writes `reports/track8c3_external_mutation_repair.json`. `benchmarks/track8c3/cross_field_mutations.py` writes `reports/track8c3_cross_field_mutations.json` for a 52-case campaign spanning all ten reusable invariant categories. Engineering details and positive-fixture migration notes are documented in `docs/TRACK8C3_VERIFICATION_REPAIRS.md`.

## Milestone 8C.3C platform compatibility and regression repair evidence

Phase D (Linux/Windows compatibility) is documented in `docs/TRACK8C3_PLATFORM_COMPATIBILITY.md` with machine-checked evidence in `reports/track8c3_platform_compatibility.json`: lazy `winreg` import in `studio/bambu.py`, portable `sys.executable` subprocess execution, and an ubuntu/windows CI matrix (hosted execution NOT performed locally).

Phase E (regression repair) evidence is in `reports/track8c3_regression_results.json` and `reports/track8c3_regression_performance.json`:

- E1 root cause: bare `petg` correctly resolves to the Generic PETG family default (never silently substituted with Bambu PETG HF); the Track 5C fixture only installed the Bambu PETG HF preset. Fixed by adding the distinct `Generic PETG @BBL H2D.json` fixture. Both material identities remain strictly separate.
- E2 root cause: an explicitly configured-but-missing Bambu Studio executable silently fell back to the real workstation installation, corrupting executable identity evidence. `discover_studio` now treats explicit configuration as authoritative, preserves fallback only when nothing is configured, and provides `BAMBU_STUDIO_DISABLE_FALLBACK` / `allow_fallback=False` as the explicit isolation policy. 8 discovery isolation tests in `tests/test_bambu_discovery.py`.
- E3 root cause: the 222-job qualification campaign recomputed deterministic geometry printability analysis once per project directory per engine arm. `studio/assessment.py` already had a content-addressed cache keyed by geometry sha + full configuration; it is now shareable across projects via `STUDIO_SHARED_ASSESSMENT_CACHE`, and the harness uses a per-campaign shared cache. A fast representative smoke-mode interruption-recovery test (7 jobs, <30s) runs in the ordinary suite; the complete 222-job checkpoint-recovery tests carry `@pytest.mark.extended` (registered in `pytest.ini`) and both pass (352.03s and 622.73s measured).
- Test isolation repair: `test_bambu_discovery.py` initially wrote to the real workstation `printer/local.json` because `printer_dir()` is repo-rooted and unaffected by APPDATA redirection. The pollution was removed (the file never existed before this session; creation timestamp evidence), and the test now redirects `printer_dir` into tmp storage.

## Scope

Track 8C.3 covers:

1. Cross-field semantic consistency that cannot be represented by independent per-field predicates alone.
2. Registered algorithm identity and independently verifiable execution traces.
3. Candidate generation, eligibility, evaluation order, selection, budget, and expense evidence.
4. Honest confirmation populations, diversity, protocol freeze, and statistical reconstruction.
5. Completion or explicit non-completion of historical slicing, optimizer, regression, vision, and physical-print evidence.
6. Regression operability, including the reproducible Track 5C/Track 7E.1 failures and the Track 7E.1 full-harness scalability bottleneck.
7. Fresh adversarial review after the verifier is repaired.

Track 8C.3 must not weaken contracts merely to make incomplete evidence pass, must not treat smoke tests as full qualification, must not convert missing measurements into zero, must not count retries as independent jobs, and must not interact with the physical printer merely to satisfy software reporting.

## Milestone roadmap

| Milestone | Objective | Initial status |
|---|---|---|
| 8C.3A | Capture baseline and reproduce all six external reviewer acceptance failures against the frozen verifier. | Implemented in this milestone |
| 8C.3B | Repair cross-field semantic validation without weakening positive controls or hardcoding mutation IDs. | Implemented in this milestone |
| 8C.3C | Harden registered algorithm identity, source fingerprinting, and independently verifiable execution traces. | Planned |
| 8C.3D | Instrument candidate generation, eligibility, evaluation ordering, and final-selection evidence. | Planned |
| 8C.3E | Close controlled optimizer trial-budget and expense-budget evidence gaps. | Planned |
| 8C.3F | Complete confirmation populations with honest diversity and statistical reconstruction. | Planned |
| 8C.3G | Resolve regression operability, reproducible test failures, and harness scalability. | Planned |
| 8C.3H | Execute deterministic, property-based, source-mutation, and fresh adversarial regression campaigns. | Planned |
| 8C.3I | Collect missing live/local manufacturing evidence within explicit trust boundaries. | Planned |
| 8C.3J | Obtain independent review and replay the external mutation set. | Planned |
| 8C.3K | Publish final evidence-derived acceptance and remaining-work reports. | Planned |

## Trust boundary

The Track 8C.3 baseline is software-instrumented evidence. It establishes what the verifier accepts and what the optimizer source claims to be; it does not prove physical manufacturing quality, hardware-backed execution, calibrated defect detection, or a completed physical print lifecycle.
