# Track 8C.3B strategy design

This note records the experimental Adaptive Manufacturing Search (AMS) design. AMS is not a production engine. Track 6C remains the production default. Historical influence stays disabled.

## Operating constraint

Manufacturing evaluations are expensive. The primary comparison budget is eight evaluations. Methods that need dozens of observations before becoming informative are isolated as later-budget comparators, not as the small-budget default.

## AMS_EXPERIMENTAL

Internal identifier: `AMS_EXPERIMENTAL`.

The strategy uses only:

- observable candidate configurations
- observed evaluation outcomes
- predicted evaluation cost from observable features
- geometry features and the manufacturing brief
- production quantity
- remaining trial and expense budgets

It does not read hidden family labels, oracle optima, or future realized costs.

### Characterization

Search complexity is estimated from active parameter count, pool size, constraint density, geometry uncertainty, height, mesh-complexity proxy, and quantity. These features are observable before any hidden outcome is revealed.

### Baseline establishment

The Track 6C baseline candidate is evaluated first. If it is infeasible, AMS spends subsequent evaluations looking for any feasible configuration. Constraint relaxation is not permitted.

### Exploration

Before four observations, AMS uses hierarchical pairwise coverage and geometry-weighted maximin diversity. Predicted cost enters only as an observable ranking term.

### Surrogate

After at least four observations, a lightweight Extra-Trees-style model ranks remaining candidates by conservative improvement divided by predicted cost. Tree dispersion is treated as an uncalibrated exploration bonus, not as confidence.

### Stopping

AMS may stop after the baseline on an uncomplicated, low-quantity problem when a short confirmation probe finds no improvement. On more complex or higher-quantity problems it continues toward the allotted budget. Stopping never exceeds the declared trial budget.

### What AMS is not

AMS is not the Bambu Automatic Material System. It is not promoted to production by this track.

## Comparators

The registered comparison set is Track 6C, APMS Automatic, APMS Standard, current Hybrid, random feasible, Maximin, geometry-weighted Maximin, pairwise, hierarchical pairwise, cost-aware hierarchical pairwise, sequential refinement, Extra-Trees SMBO, and AMS.

Hybrid and APMS controlled runs use `ablate={"fixed_candidate_universe": True}`. That is controlled fixed-pool execution, not native end-to-end manufacturing behavior.
