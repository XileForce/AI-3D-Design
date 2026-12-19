# Track 8C.3 verification repairs

Milestone 8C.3B repairs the cross-field acceptance failures reproduced in milestone 8C.3A. The repair is generalized evidence-model hardening, not a set of mutation-ID special cases. No physical printer interaction occurred and no historical Track 8C.1 evidence was modified.

## Result summary

Measured after repair:

- Positive-control production CLI registry: **39/39 PASS**, process exit **0**, payload exit **0**.
- External mutations B1-B6: **6/6 semantically rejected**, strict CLI process exit **3** for each mutation, no verifier crashes.
- Cross-field mutation campaign: **52/52 detected**, **52/52 crash-free**, detection rate **1.0**, spanning all ten invariant categories.
- Track 8C.2 deterministic negative campaign: **170/170 detected**.
- Track 8C.2 final challenge: **34/34 detected**.
- Track 8C.2 property campaign: **5,500 examples**, **0 violations**.
- Track 8C.2 verifier source-mutation campaign: **54 executed**, **52 killed**, **2 documented equivalent**, **0 surviving**, non-equivalent score **1.0**.

Machine-readable evidence:

- `reports/track8c3_external_mutation_repair.json`
- `reports/track8c3_cross_field_mutations.json`
- `reports/track8c2_positive_controls.json`
- `reports/track8c2_deterministic_mutations.json`
- `reports/track8c2_final_challenge.json`
- `reports/track8c2_property_tests.json`

## Generalized invariant layer

`studio/evidence/invariants.py` provides reusable cross-field checks and exports `INVARIANT_CATEGORIES`:

| Category | Meaning |
|---|---|
| `CARDINALITY_BOUND` | A subset or distinct population cannot exceed the population from which it is drawn. |
| `SUBSET_RELATION` | Claimed members must belong to the independently declared domain, without duplicate identities. |
| `CHRONOLOGICAL_ORDER` | Timestamped events and ledger rows must preserve causal order. |
| `STATE_MACHINE_VALIDITY` | Physical lifecycle events must form one coherent initiation -> active manufacturing -> terminal sequence. |
| `MANDATORY_EVENT_SEQUENCE` | Required workflow events must all occur in canonical order. |
| `DECLARED_ACTUAL_EQUALITY` | Declared artifact bytes and image dimensions must match independently inspected disk content. |
| `PARENT_CHILD_IDENTITY` | Parent and child identities must be non-empty, distinct, and consistently attributed. |
| `BUDGET_LEDGER_RECONCILIATION` | Chronological ledger rows must reconstruct spend and obey the applicable declared budget and overrun policy. |
| `CAMPAIGN_POPULATION_CONSISTENCY` | Campaign denominators, status counts, observed rows, and unaccounted work must reconcile exactly. |
| `AGGREGATE_RECONSTRUCTION` | Declared aggregate values must recompute from retained raw measurements. |

The helpers return `(passed, message)` and never raise for ordinary invalid evidence. Contract integration code therefore remains deterministic and auditable.

## Production contract repairs

### B1 — Gate Z physical lifecycle state machine

`studio/evidence/capabilities/manufacturing.py` now uses `check_physical_lifecycle_state_machine` for `real_physical_print_lifecycle`.

The repaired contract requires exactly one initiation event, at least one active manufacturing state, and exactly one terminal state in causal order. It rejects terminal-before-start, activity after termination, multiple terminal states, missing active manufacturing evidence, unknown states, and `observation_session_class == "mid_print"` for full lifecycle acceptance. Timestamped transition dictionaries must be chronological, and transition occurrence IDs must be consistent with each other and with the receipt occurrence.

The external mutation `["completed", "started"]` is now rejected as `INVALID_EVIDENCE` by `CROSS_FIELD_RULE_FAILED:physical_lifecycle_terminal`.

### B2 — Gate P confirmation cardinality

`studio/evidence/capabilities/optimizer.py` now applies `CARDINALITY_BOUND` to confirmation evidence:

- `unique_manufacturing_inputs <= instances`
- `unique_geometry_feature_sets <= instances` when present
- `unique_problem_fingerprints <= instances` when present
- `len(per_instance_records) <= instances` when raw rows are present

When `per_instance_records` is present, each row must carry a manufacturing-input identity and the distinct reconstructed identities must equal `unique_manufacturing_inputs`.

The external mutation `instances=6000` with `unique_manufacturing_inputs=12000` is now rejected by `CROSS_FIELD_RULE_FAILED:confirmation_cardinality_integrity`.

### B3 — Gate H6 temporal-frame cardinality and identity

`studio/evidence/capabilities/vision.py` now enforces `2 <= distinct_frame_count <= frames_evaluated`. When optional temporal instrumentation is present, the contract also validates:

- chronological `frame_timestamps_utc` matching the evaluated population;
- distinct `frame_ids` reconstructing `distinct_frame_count`;
- `frame_occurrence_ids` matching the population and consistently attributing every frame to one capture occurrence.

The external mutation `frames_evaluated=2` with `distinct_frame_count=200` is now rejected by `CROSS_FIELD_RULE_FAILED:temporal_cross_field_integrity`.

### B4 — Gate J mandatory browser workflow sequence

`studio/evidence/capabilities/browser.py` defines the canonical ordered production workflow:

```text
open -> ui_interact -> submit -> endpoint_executed -> persisted
-> retry_verified -> history_retrieved -> observer_controls_verified
```

The contract now rejects incomplete sequences, missing mandatory steps, out-of-order steps, and repeated mandatory steps. Additional instrumentation events may be present, but they cannot substitute for any canonical step. The external mutation `steps_completed=["open"]` is now rejected by `CROSS_FIELD_RULE_FAILED:mandatory_browser_event_sequence`.

### B5 — Gates E/E4 declared-vs-actual artifact equality

`studio/evidence/validators.py` now includes `verification_level` in the context passed to cross-field rules; `base_dir` was already present and remains available.

Gate E (`live_camera`) now uses `check_artifact_declared_actual_equality` under the production artifact-verification path. When the referenced artifact is available, the verifier compares declared `size_bytes` with actual disk size. For `.jpg`, `.jpeg`, and `.png` artifacts it independently decodes the image with PIL and compares declared width and height with decoded dimensions. Missing or corrupt files remain subject to the mandatory artifact checksum verifier; the equality rule does not replace checksum validation.

Gate E4 (`persistent_camera_storage`) similarly reconciles declared `byte_size` against the artifact selected by `persisted_path`.

The external mutation `size_bytes=9999999` is now rejected by `CROSS_FIELD_RULE_FAILED:frame_declared_actual_equality` because the actual positive-control JPEG is 677 bytes in the generated fixture (the exact compressed length is measured at runtime rather than hardcoded into acceptance logic).

### B6 — Gate N budget/ledger reconciliation

Gate N now reconstructs the chronological `cost_ledger` and determines the applicable budget from `max_budget_s` when present, otherwise `min(expense_budgets_s)`.

The invariant rejects:

- invalid or negative cost rows;
- non-chronological timestamped rows;
- cumulative-spend values that do not reconstruct from row costs;
- unclassified overruns;
- overruns without an explicit policy;
- an `overrun_s` value that does not equal measured total spend minus applicable budget;
- any new evaluation started after cumulative spend already exceeded the budget, even if the overrun is otherwise classified.

For the external B6 population (`budget=1.0`, evaluations costing `2.0` then `3.0` seconds), the second evaluation starts after spend is already `2.0 > 1.0`, and no overrun is classified. The mutation is therefore rejected by `CROSS_FIELD_RULE_FAILED:budget_ledger_reconciliation`.

One fixture-migration detail is explicitly recorded in `reports/track8c3_external_mutation_repair.json`: the strengthened Gate N positive fixture now includes the required redundant `max_budget_s` field, which did not exist in the original external B6 fixture. To preserve the original semantic attack rather than accidentally erase it, the repair harness synchronizes `max_budget_s` to `1.0` when applying the original `expense_budgets_s=[1.0]` mutation. This is fixture migration metadata, not an additional semantic acceptance bypass.

## Updated positive-control fixtures

`benchmarks/track8c2/positive_controls.py` was strengthened without weakening negative controls:

- Gate E `frame.jpg` is now a real PIL-generated 64x48 RGB JPEG. `width`, `height`, and `size_bytes` are measured from that artifact rather than inconsistent example constants.
- Gate J now contains the complete eight-step canonical browser workflow.
- Gate Z now contains `["started", "printing", "completed"]` rather than jumping directly from start to completion.
- Gate N now declares `budget_id`, `max_budget_s`, `overrun_policy`, and `overrun_classified` explicitly while remaining within budget.

All 44 Track 8C.2 positive controls still pass. The deterministic mutation, property-test, and final-challenge campaigns still detect every case.

## Status semantics

In the production verifier, semantic contract contradictions are evidence-integrity failures and therefore produce `INVALID_EVIDENCE` with exit code 3. This is deliberate Track 8C.2 evaluator behavior: invalid evidence dominates even when other receipts pass. Thus B4 and B6 are also reported as `INVALID_EVIDENCE` rather than a capability `FAIL`; the important repaired behavior is that the intended workflow/budget inconsistency is semantically rejected with an actionable cross-field finding instead of passing. No verifier crash is counted as detection.

## Verifier mutation-driver refinement

The repaired verifier adds defense-in-depth that can mask two older source-mutant drivers: declared/actual equality can reject a corrupted camera artifact even if checksum verification is artificially bypassed, and confirmation cardinality/diversity checks can reject a low-population row even if the 6000-instance minimum is artificially lowered. The mutation driver was therefore refined—not weakened—to isolate the intended mutant behavior: the artifact critical mutant corrupts same-length `frame.raw` bytes through Gate E4 so only checksum verification can catch it, and the Gate P reviewer mutant uses internally consistent disclosed non-independent diversity so only the population minimum can catch it. The obsolete physical-lifecycle mutant target was updated to the new generalized invariant integration point. After this refinement, all 10/10 critical safety and 6/6 reviewer-regression mutants are killed.

## Regression coverage

Permanent tests live in `tests/evidence/test_cross_field_invariants.py`. They cover all six external mutations, all ten invariant categories, the physical state machine, browser sequence, declared/actual artifact equality, budget overrun acceptance/rejection boundaries, campaign population reconciliation, and aggregate reconstruction.

The broader mutation campaign in `benchmarks/track8c3/cross_field_mutations.py` contains 52 distinct cases:

- 5 `CARDINALITY_BOUND`
- 5 `SUBSET_RELATION`
- 5 `CHRONOLOGICAL_ORDER`
- 6 `STATE_MACHINE_VALIDITY`
- 5 `MANDATORY_EVENT_SEQUENCE`
- 5 `DECLARED_ACTUAL_EQUALITY`
- 5 `PARENT_CHILD_IDENTITY`
- 6 `BUDGET_LEDGER_RECONCILIATION`
- 5 `CAMPAIGN_POPULATION_CONSISTENCY`
- 5 `AGGREGATE_RECONSTRUCTION`

Some cases exercise production contracts end-to-end; categories that are general-purpose but not yet attached to a specific production gate are exercised directly against the reusable invariant functions. The report labels each case as `production_contract` or `direct_invariant` so this distinction remains explicit.
