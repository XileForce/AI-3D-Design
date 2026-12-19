# Track 8C.2 Root-Cause Analysis: Independent Evidence Verification Failures

## Scope and baseline

Track 8C.2A reproduced the historical acceptance-integrity failures at revision
`545f14bd84a37aaf25c55530c50e3b49db8dd0da`. The reproduction artifact is
`reports/track8c2_baseline_reproduction.json`: all six targeted semantic falsehoods were still accepted
by the Track 8C.1 verifier (`all_six_reproduced: true`). Those mutations were not hypothetical; they changed
material facts such as whether the observer ran, whether Hybrid executed, whether the 6,000-instance population
existed, whether production safety constraints held, whether slicing ran, and whether negative tests detected
anything. The old evaluator still returned `PASS` or `PASS_WITH_LIMITATIONS`.

This document explains why. The common root cause is not one missing boolean check. The acceptance architecture
treated receipts as self-certifying claims, used presence as a proxy for truth, and did not independently enforce
semantic type, population, protocol, provenance, execution-lineage, artifact, or statistical invariants.

Severity scale: **CRITICAL** means false acceptance or false confidence in a safety/qualification claim;
**HIGH** means evidence cannot support the claimed strength or population; **MEDIUM** means auditability and
reproducibility are materially weakened.

## RC-01 — Presence-only observation validation accepts semantic falsehoods

- **Severity:** CRITICAL
- **Affected gates:** A–Y; especially C, D, L, P, R, Y as reproduced in 8C.2A
- **Evidence:** `studio/evidence/validation.py:63-70`, specifically line 67:
  `missing_obs = [k for k in spec.required_observations if obs.get(k) in (None, "")]`.
- **Defect:** A key is accepted merely because its value is neither `None` nor an empty string. Consequently
  `False`, `0`, `[]`, `{}`, `NaN`, infinity, wrong enums, negative population sizes, impossible ratios, and
  type-confused values such as `1` for boolean all count as present. The 8C.2A mutations demonstrate this:
  `hybrid_actual_invoked: false`, zero populations, empty engine lists, and false safety booleans still passed.
- **Historical line-reference note:** the audit brief cited `validation.py:590`; the actual baseline file is only
  108 lines and the defective expression is at current line 67. The substance is the same presence-only check.
- **Correction:** replace stringly required-observation checks with `FieldRule` + typed `Predicate` evaluation.
  Presence must mean key existence, not truthiness; semantic validity must be a separate predicate. Strict type
  guards must reject Python's `bool`-as-`int` subclassing, non-finite numbers, bytes-as-strings, invalid enums,
  negative populations, and impossible ratios.

## RC-02 — Gate L accepted a self-reported Hybrid invocation claim

- **Severity:** CRITICAL
- **Affected gate:** L
- **Evidence:** `benchmarks/track8c1/run_optimizer_benchmark.py:234-236` computes
  `hyb_best` directly from a prefix of the legacy objective vector (`y_leg[:min(budget, len(y_leg))].min()`),
  while `benchmarks/track8c1/run_optimizer_benchmark.py:408-409` emits
  `observations={"hybrid_actual_invoked": True}`.
- **Defect:** The receipt is a producer assertion rather than independently reconstructed evidence that the actual
  Hybrid algorithm was invoked. Worse, the implementation is only a legacy-pool prefix reference, not necessarily
  the production hybrid execution path. The verifier had no invocation trace, call graph evidence, input/output
  linkage, or metric reconstruction requirement.
- **Correction:** require exact execution-kind evidence plus machine-checkable invocation observations: entrypoint,
  configuration fingerprint, input fingerprint, candidate population fingerprint, invocation count, and an
  independently reconstructed result metric. Add a strict boolean predicate and a reconstruction predicate rather
  than trusting `hybrid_actual_invoked`.

## RC-03 — Gate P confirmation diversity collapsed and protocol freeze was post hoc

- **Severity:** CRITICAL
- **Affected gates:** P; statistical interpretation of K–O as downstream context
- **Evidence:**
  - `benchmarks/track8c1/run_optimizer_benchmark.py:211-219` pre-caches only 30 representative pools.
  - `benchmarks/track8c1/run_optimizer_benchmark.py:222-230` reuses each pool for repeated confirmation trials while
    varying only seven objective weights (`rng.normal(..., size=7)`).
  - `benchmarks/track8c1/run_optimizer_benchmark.py:399-405` writes
    `reports/track8c1_optimizer_protocol.json` after execution, with `"frozen": true` asserted at line 403.
- **Defect:** Six thousand outcome vectors are not 6,000 independent diverse problem instances when generated from
  only 30 cached pools and weight perturbations. The denominator is inflated and diversity collapses. The protocol
  is also frozen after results exist, so the freeze cannot prevent post-selection or tuning.
- **Correction:** freeze a versioned protocol before execution, bind its fingerprint into every receipt, include
  family/pool/instance fingerprints, require exact/minimum population and uniqueness predicates, test diversity
  independently, and reconstruct counts from raw indexed trial records rather than trusting summary claims.

## RC-04 — Gate N expense accounting leaks future cost information

- **Severity:** CRITICAL
- **Affected gate:** N; any cost-aware optimization conclusion depending on it
- **Evidence:** `benchmarks/track8c1/run_optimizer_benchmark.py:336-342` and `347-353`; in particular
  lines 338-340 and 349-351 test `spent + real_c[idx_p] > eb` before evaluating the candidate.
- **Defect:** The stopping rule uses the future realized cost of a candidate before that candidate is selected or
  evaluated. Realized cost is supposed to be paid in the ledger after selection. This look-ahead can improve
  stopping behavior and invalidate claims that only observable predicted cost was used for decisions.
- **Correction:** separate decision-time observables from realization-time ledger events. The evaluator must enforce
  timestamp/event ordering and cross-field invariants: decision records may contain predicted cost only; realized
  cost may appear only after the corresponding evaluation event. A metamorphic replay should detect any future-data
  dependence.

## RC-05 — Real slicing evidence was a narrow smoke suite promoted into broad qualifications

- **Severity:** CRITICAL
- **Affected gates:** Q, R, S, V, W
- **Evidence:**
  - `benchmarks/track8c1/run_real_slicing.py:112-135` uses two STL probes and five manual smoke slices.
  - Line 135 labels a manually parameterised slice as `brim_pairwise` (`wall_loops=3`) rather than proving that the
    production Pairwise engine emitted those settings.
  - `benchmarks/track8c1/run_real_slicing.py:137-140` reports `estimated_time_s` values, but these are not extracted
    as independently verified slicer outputs; the audit found no extracted `estimated_time_s`/`filament_g` evidence
    sufficient to support production qualification.
  - `benchmarks/track8c1/run_real_slicing.py:165-167` writes a historical qualification report with hardcoded
    `jobs_accounted: 222` after only checking revision/manifest/script hashes in a git worktree.
  - `benchmarks/track8c1/run_real_slicing.py:183-189` emits `real_slicing_pairwise` as `REAL_SLICER`/`SUCCEEDED`
    for the smoke subset while the limitations say the full 41-case population is pending.
  - `benchmarks/track8c1/run_real_slicing.py:197-202` emits `historical_7d3_qualification` as `REAL_SLICER` with
    hardcoded `jobs_accounted: 222`, despite the limitation at line 202 that 43 historical slices are still pending.
  - `benchmarks/track8c1/run_real_slicing.py:191-195` supports Gate S with only `artifacts_verified`, not complete
    applied-settings verification.
  - `benchmarks/track8c1/run_real_slicing.py:209-214` emits `advanced_settings` with `features_audited` set to
    `len(CAPABILITY_REGISTRY)` even though execution success depends only on one dynamic-ironing smoke result at
    line 211.
  - `benchmarks/track8c1/run_real_slicing.py:215-220` emits `bed_arrangement` as successful when
    `verified_count >= 2`, and hardcodes `cases_compared: 2`.
- **Defect:** Narrow smoke evidence was broadened into population-level qualifications. Self-labeled engine names,
  manually supplied parameters, incomplete extracted outputs, hardcoded denominators, and registry-size counting all
  created false confidence. `PASS_WITH_LIMITATIONS` was especially dangerous because the limitation indicated that
  the mandatory population itself was incomplete.
- **Correction:** contracts must require exact populations, per-case artifact checksums, extracted slicer metrics,
  source/config fingerprints, engine invocation lineage, and complete denominators. A limitation cannot be accepted
  when it means a mandatory requirement was not evaluated. Incomplete populations must be `PARTIAL`, not
  `PASS_WITH_LIMITATIONS`.

## RC-06 — Gate T root-cause classification ignored failed controlled slices

- **Severity:** HIGH
- **Affected gate:** T
- **Evidence:** `benchmarks/track8c1/run_handle_regression.py:107-120` computes `root_cause` from membership of
  layer heights in the legacy proposal list (`0.24 not in leg_lhs and 0.28 not in leg_lhs`) before/independently of
  whether controlled slicing succeeded. Lines 121-143 show the raw baseline/alternative slice results are stored but
  do not gate the classification; lines 134-149 reduce success to whether any baseline material verified.
- **Defect:** `NEVER_GENERATED` can be reported even when all alternative slices failed or the PETG HF baseline
  failed. That makes the classification logically unsupported: failure to realize alternatives is not evidence they
  were never generated, and baseline failure confounds the comparison.
- **Correction:** root-cause classes must be mutually exclusive decision rules over complete controlled evidence.
  Failed or missing baseline/alternative slices must yield `INSUFFICIENT_EVIDENCE`, `BLOCKED_DEPENDENCY`, or `FAIL`,
  never a causal classification. Cross-field predicates must bind proposal existence, selection trace, slicer status,
  artifact checksums, and material-specific baselines.

## RC-07 — HTTP and browser gates bypassed production server/workflow paths

- **Severity:** HIGH
- **Affected gates:** I, J
- **Evidence:**
  - `benchmarks/track8c1/run_http_integration.py:13` imports `BaseHTTPRequestHandler`; line 26 subclasses it;
    lines 38 and 63 implement custom `do_POST`/`do_GET`; line 86 starts `ThreadingHTTPServer` around this fixture.
  - `benchmarks/track8c1/run_browser_workflow.py:17` imports `SimpleHTTPRequestHandler`; line 32 subclasses it;
    line 90 starts the custom server; line 110 navigates to a static `index.html`; lines 115-148 use raw
    `page.evaluate`/`fetch(...)` calls for health, feedback, and history.
- **Defect:** These tests prove that a custom fixture can satisfy selected endpoint shapes, not that the production
  server, routing, static assets, or real browser/JS workflow operate correctly. Direct `fetch` in page JavaScript
  bypasses user-interface event paths and client-side workflow logic.
- **Correction:** execute the production server entrypoint and production UI bundle/page. Browser evidence must use
  user-visible actions (navigation, click, form input) or explicitly justified instrumented hooks. Contracts should
  fingerprint the production server source, route table, page URL, DOM action sequence, and responses.

## RC-08 — Gate Z special case bypassed independent inspection

- **Severity:** HIGH
- **Affected gate:** Z
- **Evidence:** `benchmarks/track8c1/independent_audit.py:38-52`; specifically lines 47-50 iterate receipts and set
  `gate_z["status"] = "PASS"` when execution status is `SUCCEEDED`.
- **Defect:** Gate Z does not pass through `evaluate_gate` or any schema/semantic/artifact validation. A bare
  self-reported physical-manufacturing success can become a pass without checking required observations, artifacts,
  lineage, timestamps, duplicates, or protocol compatibility.
- **Correction:** remove special-case acceptance. Gate Z should be a normal `CapabilityContract` whose missing state
  is `PENDING_REAL_PHYSICAL_PRINT` and whose present evidence is fully inspected with physical-manufacturing
  requirements. No execution-status string alone may produce `PASS`.

## RC-09 — The old evaluator lacked structural and cross-field integrity invariants

- **Severity:** CRITICAL
- **Affected gates:** A–Z
- **Evidence:** `studio/evidence/validation.py:45-104` is the complete old evaluator. It performs schema dispatch,
  kind/status/source checks, presence-only observation checks, optional artifact checks, and simple minimum counting.
  It contains no duplicate `execution_id` logic, campaign isolation, protocol compatibility, timestamp ordering,
  cross-field invariants, strict typed semantic predicates, population uniqueness, metric reconstruction, or
  execution/trial deduplication.
- **Defect:** Receipts can be copied to inflate denominators, different campaigns can be mixed, evidence from another
  source revision can satisfy current gates, malformed event ordering can pass, contradictory counts can pass, and
  summary metrics can be fabricated independently of raw observations.
- **Correction:** implement the Track 8C.2 contract evaluator: canonical duplicate detection, campaign/source/protocol
  binding, timestamp order validation, typed semantic field rules, cross-field rules, exact/minimum population rules,
  independent metric reconstruction, and artifact checksum verification. Unexpected verifier exceptions must become
  explicit `INTERNAL_ERROR` findings.

## RC-10 — Schema v1 did not encode producer identity, lineage, or strict validation semantics

- **Severity:** HIGH
- **Affected gates:** A–Z
- **Evidence:** baseline `studio/evidence/schema.py` required only a flat list of fields. It lacked producer identity,
  parent execution lineage, artifact references as first-class lineage, strict timestamp ordering, strict list element
  types, strict schema integer validation, and a versioned compatibility policy. Baseline validation also only tested
  that artifact `sha256` was truthy rather than a valid digest shape.
- **Defect:** Even a perfectly honest validator could not determine who produced evidence, what execution it derived
  from, whether timestamps were coherent, or whether a receipt belonged to a compatible provenance chain. Historical
  v1 evidence also cannot be retroactively enriched without fabrication.
- **Correction:** add schema v2 with producer, parent execution IDs, artifact references, strict timestamps, strict
  collection types, and explicit v1/v2 compatibility. Validate v1 strictly as v1 without inventing missing metadata.

## RC-11 — Negative acceptance tested syntactic corruption but not semantic falsehood

- **Severity:** CRITICAL
- **Affected gates:** C and every gate relying on negative acceptance as a control
- **Evidence:** `benchmarks/track8c1/negative_acceptance.py:145-239` mutates presence, empty strings, wrong execution
  kinds, missing artifacts, altered checksums, and execution status. It does not mutate a passing boolean to `False`,
  populations to zero while retaining keys, contradictory numerator/denominator relationships, post-hoc protocols,
  future-cost leakage, duplicate trials, or stale campaign/source lineage.
- **Defect:** The control experiment measured the evaluator's ability to detect malformed evidence, not its ability to
  detect well-formed lies. Track 8C.2A proved this gap by using exactly such semantic falsehoods.
- **Correction:** expand mutation testing to semantic mutations for every predicate family: false booleans, zero/empty
  populations, duplicate executions, conflicting duplicates, impossible ratios, wrong enums, NaN/Inf, bytes/type
  confusion, timestamp inversion, protocol/campaign/source mismatch, future-data leakage, and reconstructed-metric
  divergence. Every mutation must produce a non-passing status for the intended reason, not merely any non-pass.

## RC-12 — `PASS_WITH_LIMITATIONS` was used even when limitations invalidated mandatory scope

- **Severity:** CRITICAL
- **Affected gates:** Q, R, V, W and any future contract allowing limitations
- **Evidence:** `benchmarks/track8c1/run_real_slicing.py:188` states the two-STL smoke subset leaves the full 41-case
  population pending; line 202 states 43 historical slices are still pending; line 220 states the bed arrangement is
  not the full irregular nesting suite. The old evaluator in `studio/evidence/validation.py:94-106` returns
  `PASS_WITH_LIMITATIONS` whenever any limitation strings exist after minimum receipt count is met.
- **Defect:** A limitation was treated as a qualitative footnote even when it meant that mandatory population coverage
  or required evidence was absent. This collapses the distinction between an accepted residual restriction and an
  incomplete denominator.
- **Correction:** define strict semantics: `PASS_WITH_LIMITATIONS` only when every mandatory requirement for the
  evaluated capability is met, the contract explicitly allows limitations, and each limitation is allowlisted.
  Incomplete mandatory populations must be `PARTIAL`; absent/invalid evidence must be evidence statuses, not passes.

## Architectural root cause

The system lacked a boundary between **execution production** and **acceptance verification**. Producers wrote both
the measurements and the interpretive claims; consumers checked only shallow shape. There was no machine-enforced
contract specifying exactly what evidence would be sufficient before execution. The correction is therefore not to
patch individual booleans one at a time. It is to establish a trust architecture with:

1. pre-registered capability contracts and protocol fingerprints;
2. typed receipt schemas with explicit producer and lineage metadata;
3. strict semantic predicates and cross-field invariants;
4. independent artifact and metric reconstruction;
5. complete-denominator and uniqueness rules;
6. execution-class separation with no weaker-kind promotion;
7. precise statuses and deterministic exit codes; and
8. adversarial negative acceptance aimed at semantic falsehoods, not just malformed JSON.

The implementation artifacts introduced for 8C.2B are `studio/evidence/findings.py`, `predicates.py`,
`contracts.py`, `validators.py`, schema-v2 support in `schema.py`, and `make_receipt_v2` in `receipts.py`.
