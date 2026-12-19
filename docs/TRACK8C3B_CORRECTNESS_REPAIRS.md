# Track 8C.3B correctness repairs

These repairs were reproduced on revision `e79835a60842f4d822355e3b65ecd187f3689b99` before the source was changed.

## Memory lifecycle

The evaluation service previously stored hidden state in a process-global `_SEALED` registry keyed by a UUID. Dropping the Python object did not remove the registry entry. After 250 constructed services, 250 registrations remained and traced memory grew by about 190 MB.

The repaired service owns its hidden state, supports `close()` and context-manager exit, and uses weak-reference finalization as defense in depth. Immutable sealed problem tables may be reused; each service still copies outcomes and keeps an isolated ledger.

Measured after repair:

- 100 / 1,000 / 5,000 successful create-evaluate-close cycles leave live service count at 0.
- Resident memory after 5,000 cycles is within a few megabytes of the warmed baseline.
- Exception, cancellation, nested, and concurrent paths also return live count to 0.

Evidence: `reports/track8c3b_memory_before_after.json`.

## Infeasible selection

On `Problem("none_feasible", 0)` the domain has 135 configurations and zero feasible verified outcomes. Before repair, Track 6C, pairwise, hierarchical pairwise, cost-aware hierarchical pairwise, and Extra-Trees SMBO selected infeasible candidates with successful trace verification. Other strategies returned no candidate but failed verification because a final candidate identity was required.

The repaired harness records explicit selection statuses, including `NO_FEASIBLE_CONFIGURATION_OBSERVED` and `NO_FEASIBLE_CONFIGURATION`. A null selection with an unsuccessful status is a valid trace. An infeasible manufacturing selection is rejected.

Evidence: `reports/track8c3b_feasibility_validation.json`.

## Adapter fallback

A stubbed Hybrid callable that evaluated one candidate and returned no winner previously received selected candidate `c0000` and `trace_verified: True` because the adapter substituted the best observed feasible candidate.

The repaired harness records native selection, best observed candidate, fallback fields, and selection source separately. It never credits a fallback candidate to an algorithm that did not select it. The stub now yields `selected_candidate_id = null`, `fallback_used = false`, and `selection_status = ALGORITHM_FAILURE`, while `best_observed_candidate_id` remains available for regret decomposition.

Evidence: `reports/track8c3b_selection_integrity.json`.
