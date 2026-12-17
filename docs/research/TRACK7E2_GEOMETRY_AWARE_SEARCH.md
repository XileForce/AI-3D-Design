# Geometry-aware manufacturing search — Track 7E.2

This research concerns a small number of expensive manufacturing evaluations in a mixed, discrete, conditional space. Eligibility and the manufacturing quality contract are gates, not terms an acquisition function can trade away. Results from the finite synthetic oracle do not establish toolpath equivalence, fit, finish, or strength.

## Primary references and experimental implications

| Topic | Reference | Implication for this workload |
|---|---|---|
| Random search | [Bergstra and Bengio, 2012](https://www.jmlr.org/papers/v13/bergstra12a.html) | A seeded random order is a necessary control when few dimensions matter. Match the candidate universe and budgets. |
| Mixed-variable dissimilarity | [Gower, 1971](https://doi.org/10.2307/2528823) | Compare nominal mismatch with numerical range normalization; leave nonexistent attributes out rather than imputing manufacturing differences. |
| Conditional variables | [Hutter and Osborne, 2013](https://arxiv.org/abs/1310.5738) | Explicitly separate activation from numerical magnitude. Inactive values should contribute no diversity. |
| Latin hypercube | [McKay, Beckman and Conover, 1979](https://doi.org/10.1080/00401706.1979.10489755) | Stratifies marginals; naïve rounding and repair may collapse distinct samples in a discrete constrained space. |
| Maximin experimental design | [Johnson, Moore and Ylvisaker, 1990](https://doi.org/10.1016/0378-3758(90)90122-B) | Farthest-first scheduling is a sequential heuristic, not proof of an optimal joint design. Store nearest distances instead of a square matrix. |
| Maximum projection | [Joseph, Gul and Ba, 2015](https://doi.org/10.1093/biomet/asv002) | Global separation may hide poor projections. Categorical repeats make an unmodified continuous formula unsuitable; reward previously unseen feasible projected tuples instead. |
| Orthogonal arrays and pair coverage | [Tang, 1993](https://doi.org/10.1080/01621459.1993.10476423); [NIST ACTS](https://csrc.nist.gov/projects/automated-combinatorial-testing-for-software) | Track feasible pairs and selected triples, not just marginal diversity. Pair coverage does not guarantee finding an arbitrary triple. |
| Discrepancy | [Hickernell, 1998](https://doi.org/10.1090/S0025-5718-98-00894-1) | A useful alternative for continuous designs, but the relevant target measure over allowed manufacturing configurations must be specified first. |
| Diversity-aware subsets | [Kulesza and Taskar, 2012](https://doi.org/10.1561/2200000044) | Joint subset diversity is a challenger; it needs a valid similarity model and a low-overhead implementation. |
| Local penalization | [González et al., 2016](https://proceedings.mlr.press/v51/gonzalez16a.html) | Avoid redundant parallel trials; synchronous search already updates its visited set after every result. |
| Neighborhoods and trust regions | [Mladenović and Hansen, 1997](https://doi.org/10.1016/S0305-0548(97)00031-2); [Eriksson et al., 2019](https://arxiv.org/abs/1910.01739) | Refine around verified incumbents, but keep a global exploration channel when a useful pair has individually poor constituents. |
| Bayesian optimization and cost | [Snoek, Larochelle and Adams, 2012](https://arxiv.org/abs/1206.2944) | Predict expense separately from outcome. Savings per preparation second is a heuristic, not a calibrated expected improvement model. |
| Multiple objectives | [Knowles, 2006](https://doi.org/10.1109/TEVC.2005.851274) | Maintain quality eligibility, printing time, and material separately rather than awarding a faster ineligible case. |
| Contextual strategy selection | [Rice, 1976](https://doi.org/10.1016/S0065-2458(08)60520-3) | Compare simple feature-conditioned choices against a single robust strategy before introducing a model. |
| Historical warm starts and negative transfer | [Feurer et al., 2015](https://ojs.aaai.org/index.php/AAAI/article/view/9354); [Pan and Yang, 2010](https://doi.org/10.1109/TKDE.2009.191) | First establish compatibility; then test whether useful guidance survives sparse or misleading evidence. Keep history opt-in. |
| Stopping and multifidelity | [Poiani, Metelli and Restelli, 2022](https://proceedings.mlr.press/v151/poiani22a.html) | Cheap evaluations need error bounds or explicit uncertainty before they can justify ruling out an option. Geometric screening is not a substitute for the slicer. |

## Implemented controls

- The controlled runner separates shared, production-proposal-only and bounded expanded pools, then reports the exact finite reference, best generated, best observed and selected result separately. Native 7E.1 calls are labeled separately.
- Physical-value and rank encodings count range-normalized differences; the plain comparison uses nominal mismatches. A jointly active value mismatch is distinct from an activation mismatch. Jointly inactive or jointly missing fields are omitted; locked and derived fields are excluded. Pair-dependent denominators make this a dissimilarity, not a claimed mathematical metric.
- Geometry weights are explicit heuristic priors from known features (height, curvature, thin features, contact, overhang and supported purpose information). Dimensions retain a positive exploration floor. Missing evidence does not invent feature measurements.
- Ranking updates each candidate's nearest observed distance and optionally adds projected coverage, estimated evaluation expense, or proximity to the observed incumbent. Neither hidden printing objective nor unobserved evaluator cost is supplied to the ranking function.
- The adaptive stopping heuristic compares already observed savings times quantity against preparation spent after stagnation. It is not the proposed conditional expected net benefit and is not calibrated.

The development pilot checks execution and accounting only. Do not use it to select or promote an engine. Full population, independent audit, historical-transfer experiments, and workstation qualification are separate evidence requirements.
