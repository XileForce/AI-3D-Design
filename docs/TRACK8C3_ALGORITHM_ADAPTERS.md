# Track 8C.3 Algorithm Adapters & Protected Evaluation

Milestone 8C.3D deliverables: the protected `EvaluationService`, 12 registered
comparison adapters invoking real production callables, verified execution
traces, and adversarial information-isolation verification.

## Protected EvaluationService (`benchmarks/track8c3/evaluation_service.py`)

A single sealed evaluator is the ONLY path by which any algorithm observes
outcomes:

- **Sealed state**: the problem's hidden objective values, realized costs, and
  oracle-optimal candidate live inside a closure/registry keyed by an
  unguessable token. `EvaluationService` uses `__slots__`; `vars()` raises
  `TypeError`; the public attribute surface is exactly the documented API
  (verified in `check_structural_isolation`).
- **Decision-time interface**: `available_candidates()` (sanitized configs, no
  outcomes), `observable_features()`, `predict_cost()` (predicted cost ONLY,
  computed from observable configuration), `evaluate()`,
  `observed_history()`, `remaining_budget()`, `production_quantity()`,
  `can_afford_predicted()`.
- **`can_afford_predicted` never peeks**: affordability is decided purely from
  predicted cost plus the preregistered overrun policy (`first_eval_allowed`
  / `finish_initiated_eval`). Proven by test: mutating hidden realized costs
  by an order of magnitude changes no affordability decision.
- **Chronological frozen ledger**: every evaluation appends a frozen
  `LedgerEntry` (seq, candidate id, predicted vs realized cost, cumulative
  cost, budget before/after, overrun classification). `evaluate()` returns
  only the single evaluated candidate's outcome.
- **Independent summary**: `EvaluationSummary` carries eval count, unique ids,
  realized expense, overruns, ledger, trace events, selected and best-feasible
  candidate ids — the ground truth against which adapter traces are
  cross-checked (`independent_eval_ids`).

## Registered adapters (`benchmarks/track8c3/adapters/`)

12 engines — exact module/callable, SHA-256 source fingerprints, and smoke
results in `reports/track8c3_algorithm_registry.json`:

| Engine | Production callable invoked | Mode |
| --- | --- | --- |
| `TRACK6C_BASELINE` | Track 6C incumbent configuration only | controlled baseline |
| `RANDOM_FEASIBLE` | fixed-seed random feasible stream | controlled baseline |
| `MAXIMIN` | `studio.optimizer.diversity` `MixedDistance` + `Acquisition` | controlled composition |
| `GEOMETRY_WEIGHTED_MAXIMIN` | same, with `relevance()` geometry/brief weights | controlled composition |
| `PAIRWISE` | `studio.optimizer.challengers_8c.select_pairwise` | native callable |
| `HIERARCHICAL_PAIRWISE` | `select_hierarchical_pairwise` | native callable |
| `COST_AWARE_HIERARCHICAL_PAIRWISE` | `select_hierarchical_pairwise` with predicted-cost-only cost fn | native callable + controlled cost policy |
| `SEQUENTIAL_REFINEMENT` | incumbent-centered staged perturbation | controlled composition |
| `EXTRA_TREES_STYLE_SMBO` | `select_extra_trees_smbo` (real surrogate search) | native callable |
| `APMS_AUTOMATIC` | `studio.optimizer.search.run_apms` (automatic mode) | native callable |
| `APMS_STANDARD` | `studio.optimizer.search.run_apms` (standard mode) | native callable |
| `HYBRID_CURRENT` | `studio.optimizer.router.run_adaptive_hybrid` — the production engine | native callable |

Zero shortcuts: `run_apms` and `run_adaptive_hybrid` are invoked with their
evaluator callbacks wired directly to `service.evaluate`. There is no
`min(outcomes[:6])`-style prefix shortcut, no fake boolean, no reimplementation
— the callable identity and source fingerprint are recorded, and escapes from
the immutable candidate universe raise. Duplicate evaluations, if any native
callable performs them, are charged full price by the ledger.

## Execution traces

Every adapter emits the typed lifecycle (`ALGORITHM_STARTED` →
`INPUTS_NORMALIZED` → `POOL_GENERATED` → per-candidate `CANDIDATE_SELECTED` /
`EVALUATION_REQUESTED` / `EVALUATION_COMPLETED` / `INCUMBENT_UPDATED` →
`STOPPING_DECISION` → `FINAL_SELECTION` → `ALGORITHM_COMPLETED`) verified by
`studio.evidence.algorithms.verify_execution_trace` **with the independent
evaluation-id cross-check**: the trace's evaluation sequence must exactly
match the service ledger. Current status: **all 12 adapters pass trace
verification on all smoke problems** (`smoke_all_traces_verified: true`).

Known honest behavior note: `HYBRID_CURRENT` may complete fewer evaluations
than the trial budget because the real router makes its own stopping decisions
(stage gates, deduplicated internal attempts); the budget is an upper bound,
and whatever the router actually does is what the ledger records. This is the
production behavior being measured, not an adapter artifact.

## Information isolation (`benchmarks/track8c3/information_isolation.py`)

`reports/track8c3_information_isolation.json` tests all 7 invariants across
all 12 adapters on 3 deterministic problem families:

1. Hidden future realized costs cannot change decisions before observation.
2. Hidden unevaluated objective values cannot change earlier selections.
3. Metamorphic prefix-equivalence: altered outcomes for unevaluated candidates
   → identical decisions until an altered outcome is actually observed.
4. Candidate generation cannot query hidden outcomes/oracle (structural).
5. No complete outcome-array access (sealed state, `vars()` TypeError,
   sanitized candidate/feature dicts, history covers only evaluated).
6. Confirmation records (a separate pre-evaluated service) cannot influence
   development runs.
7. Post-hoc reconstruction consumes frozen copies and cannot mutate prior
   decisions/ledger.

Latest run: **all 7 invariants pass for all 12 adapters** (see report).

## Reproduce

```powershell
.\.venv\Scripts\python.exe -m benchmarks.track8c3.build_algorithm_registry
.\.venv\Scripts\python.exe -m benchmarks.track8c3.information_isolation
.\.venv\Scripts\python.exe -m pytest tests/evidence/test_track8c3_adapters_isolation.py -q
```
