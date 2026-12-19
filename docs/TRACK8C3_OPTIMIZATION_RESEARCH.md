# Track 8C.3 Phase F — Optimization Methodology Research

Analysis of candidate methodologies for expensive, constrained, mixed-variable
manufacturing optimization at small evaluation budgets (1–8 evaluations, up to
32). The setting: each evaluation is a real slicer run costing seconds of wall
time; the search space mixes continuous, discrete ordered, and categorical
variables with **conditional structure** (ironing parameters only exist when
ironing is enabled; support parameters only exist when supports are enabled);
hard constraints exist (verified feasibility, plate fit) that are only
observable *after* paying evaluation cost.

Environment constraint: `numpy`/`scipy` are installed; **no scikit-learn, no
botorch, no torch-based Bayesian optimization**. Dependency burden matters —
any method requiring a heavy new dependency must clear a high value bar.

## 1. Mixed-variable & conditional optimization

### Random-Forest / Extra-Trees surrogate optimization (SMAC-style)

SMAC (Sequential Model-based Algorithm Configuration) uses a random forest
surrogate rather than a Gaussian process because forests handle categorical
and conditional variables natively and scale to high dimension without kernel
design. The production implementation in this repository is
`studio.optimizer.challengers_8c.select_extra_trees_smbo` (pure numpy/scipy,
no sklearn): extremely randomized trees fit on observed (config, objective)
pairs, candidate scoring by mean prediction with an exploration bonus from
tree variance, cold start of maximin-spaced points.

- **Applicability at 1–8 evals**: weak for the first 2–3 evaluations (no
  surrogate signal yet), real value from ~4 evaluations onward when the cold
  start completes and the first model fits. At budget 1 the method degenerates
  to its initial design — which is correct behavior.
- **Conditional variables**: handled by feature-vector encoding with
  indicator/masked dimensions; trees split only on realized dimensions.
- **Overhead**: milliseconds per fit at this scale. Negligible vs slicer cost.
- **Verdict**: INCLUDE (registered as `EXTRA_TREES_STYLE_SMBO`). The honest
  small-budget limitation (surrogate useless before ~4 observations) is a
  property of the problem, not the implementation.

### TPE (Tree-structured Parzen Estimator)

Models p(x|y good) vs p(x|y bad) with kernel densities, naturally handles
conditional trees. Not implemented here: scipy-only implementation is possible
but the per-dimension independent-density assumption interacts poorly with the
tight coupling of slicing parameters (layer height × wall count × speed).
Deferred — would be a valid future challenger.

### Gaussian-process EI (botorch-style)

Standard BO with GP surrogates is the default answer for expensive continuous
optimization, but: (a) botorch/pytorch are not installed and are heavy
dependencies; (b) GPs need custom kernels for mixed/conditional spaces
(Hutter-style arcane kernel hacks), undermining the main attraction;
(c) at 1–8 evaluations with a mostly-discrete space, GP marginal advantage
over forest surrogates is small in the published literature. EXCLUDE for now
on dependency burden + conditional-space mismatch.

## 2. Sample-efficient experimental design

### Maximin distance designs

Space-filling initial designs maximize the minimum pairwise distance between
evaluated points so the initial budget covers the space rather than
clustering. Production implementation: `studio.optimizer.diversity` —
`MixedDistance` with Gower-style per-variable scaling (numeric normalized,
categorical 0/1, conditional variables contributing only when active in both)
plus `Acquisition.choose` greedy maximin selection. Registered as `MAXIMIN`.
This is the correct initial design for ANY surrogate method at tiny budgets
and is cheap (O(pool × budget) distance computations).

### Geometry-weighted maximin (`GEOMETRY_WEIGHTED_MAXIMIN`)

Track 7E.2 finding: slicing outcomes are mediated by geometry; weighting the
distance metric by geometry-relevant parameter projections (the `relevance()`
weights from `studio.optimizer.diversity`, informed by brief/features)
concentrates initial coverage on dimensions that actually move outcomes for
the part at hand. INCLUDE — costs nothing extra, uses the same production
diversity machinery.

### LHS / Sobol sequences

Good default initial designs for continuous spaces, but offer nothing over
maximin for small mostly-discrete pools with a fixed candidate universe, and
cannot respect conditional structure or per-problem relevance weights.
EXCLUDE as redundant given maximin is already in the registry. (Random
feasible — `RANDOM_FEASIBLE` — is retained as the degenerate baseline control
that any design method must beat.)

### Constrained pairwise covering arrays (PAIRWISE / HIERARCHICAL_PAIRWISE)

Covering arrays guarantee every pair of factor levels is exercised at budget
t, giving unbiased main-effect information impossible to get from surrogate
methods at these budgets. Production implementations:
`studio.optimizer.challengers_8c.select_pairwise` and
`select_hierarchical_pairwise` (hierarchical: resolve high-impact structural
choices first — supports, orientation — before fine parameters).
`COST_AWARE_HIERARCHICAL_PAIRWISE` adds cost sensitivity using ONLY
`service.predict_cost`/`can_afford_predicted` and the chronological ledger.
INCLUDE all three: they are the strongest published answer for budget 4–8 in
mixed discrete spaces and the pairwise coverage guarantee is auditable.

## 3. Sequential decision-making

### Acquisition functions: EI / PI / EI-per-unit-cost

Expected improvement and probability of improvement are the standard
acquisition rules; at 1–8 evaluations their behavior is dominated by the
exploration bonus rather than the mean model, which is correct. **EI per unit
cost** matters here specifically because evaluation cost varies ~5× across
candidates (bigger parts slice slower): spending the whole budget on one
expensive candidate when three cheap ones carry similar expected value is
wasteful. The cost-aware hierarchical adapter operationalizes this at the
policy level; an explicit EI/cost acquisition is future work contingent on a
surrogate good enough to make the numerator meaningful.

### Trust-region local refinement (`SEQUENTIAL_REFINEMENT`)

Start from the production incumbent (Track 6C baseline configuration),
evaluate small perturbations of the most impactful single parameters, keep a
move only when verified improvement is observed. Not global optimization, but
at budget 1–3 it is the only methodology with a plausible positive expectation
in a coupled discrete space, because it exploits the strong prior that the
production baseline is already reasonable. INCLUDE — matches how the hybrid
production router actually behaves and represents the conservative industrial
strategy any global method must beat at tiny budgets.

### Value of information / uncertainty-aware stopping

The production router (`run_adaptive_hybrid`) already implements staged
stopping decisions (quality gates, diminishing returns, budget exhaustion).
Formal VOI stopping — continue only while expected information value exceeds
evaluation cost — is the correct generalization but requires calibrated
surrogate uncertainty, which is unavailable at 1–3 observations. Partially
realized today through the trace-recorded `STOPPING_DECISION` events; full
VOI is future work.

## 4. Multi-objective optimization

The real objective is constrained scalarization: minimize time subject to
verified feasibility (hard), with grams/cost as secondary preferences, all
under a production quantity multiplier. Pareto-dominance bookkeeping and
hypervolume indicators are the right tools IF the campaign is reframed as
multi-objective; at 1–8 evaluations hypervolume estimation noise dwarfs signal
per the literature. Decision: keep the constrained scalar objective as the
preregistered primary endpoint for paired comparisons, record all outcome
dimensions in the ledger so preference-conditioned alternatives can be
reconstructed post hoc (invariant 7 — reconstruction must never mutate prior
decisions). No multi-objective adapter at this milestone.

## 5. Algorithm evaluation methodology

This milestone's core methodology commitments, all enforced by infrastructure:

1. **Paired same-instance comparisons**: every adapter runs on identical
   deterministic `track7e2` problems (family, seed) — never across-instance
   noise averaged away.
2. **Information isolation**: the 7 adversarial invariants of
   `benchmarks/track8c3/information_isolation.py` — hidden future costs,
   hidden objectives, metamorphic prefix-equivalence, generation isolation,
   outcome-array privacy, confirmation isolation, reconstruction immutability.
   Any adapter that peeks fails deterministically.
3. **Independent ledger**: the EvaluationService is the sole evaluator;
   algorithms cannot fabricate, repeat-free, or discount evaluations.
   Duplicate evaluations cost full price — a deliberate conservative choice.
4. **Execution traces**: every adapter emits the typed event sequence verified
   by `studio.evidence.algorithms.verify_execution_trace`, including the
   independent evaluation-id cross-check that ties algorithm-reported
   evaluations to the service ledger.
5. **Multiplicity**: 12+ engines × multiple budgets invite cherry-picking.
   Holm adjustment is required when pairwise winner claims are made at the
   campaign-analysis stage (Track 8C.4 scope); the registry preregisters all
   engines NOW so later additions are visible as additions.
6. **Performance/data profiles**: raw per-problem ledgers are retained so
   Dolan–Moré-style profiles can be constructed without re-running.

## Dependency & reproducibility notes

- numpy/scipy only. No sklearn/botorch acquisition. Extra-trees SMBO is the
  production in-repo implementation in `challengers_8c`, not a re-implementation.
- All adapters deterministic: fixed seeds, no wall-clock branching; random
  feasible uses a fixed stream.
- Computational overhead of every non-baseline adapter is < 100 ms per
  decision at these pool sizes — irrelevant against slicer-second costs.
- Inclusion summary: 12 engines registered (see
  `reports/track8c3_algorithm_registry.json`), each invoking real production
  callables where they exist and clearly-labeled controlled-mode compositions
  of production primitives (`diversity`, `challengers_8c`) where the strategy
  is a benchmark construction rather than a shipped engine.
