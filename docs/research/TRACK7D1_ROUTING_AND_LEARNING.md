# Track 7D.1 research: routing, learning, and evaluation integrity

This note records the methods adopted for the Track 7D.1 correction. It prefers small-sample, inspectable rules over a new optimizer. Citations below were checked against the published papers and project pages. Where a claim is only a design choice of this repository, it is labeled as an implementation decision.

## Algorithm selection

Rice, *The Algorithm Selection Problem* (Advances in Computers, 1976), frames the task as mapping problem features to the algorithm that performs best on that problem. Bischl et al., *ASlib: A Benchmark Library for Algorithm Selection* (Artificial Intelligence, 2016; https://github.com/coseal/aslib_data), show that the useful unit is a portfolio of existing solvers, scored on the same instances, not a new solver for every feature.

**Adopted.** Adaptive Hybrid Manufacturing keeps Track 6C, APMS, and the hybrid router as a portfolio. The router selects among `BASELINE_ONLY`, `HISTORICAL_WARM_START`, `TARGETED_SEARCH`, `ADAPTIVE_SEARCH`, and `EXTENDED_SEARCH`. It does not implement a third slicer or a third verifier.

**Rejected.** Training a learned selector on the current few dozen geometries. ASlib-scale portfolios have far more instances than this workstation sample. A selector fit to these fixtures would memorize them.

## Cost of being wrong

The two routing errors are not equal. An unnecessary search spends preparation time and still returns the baseline. A missed search leaves printing time on the table for every future copy. The decision implemented in `studio/optimizer/value.py` is:

```text
expected savings = P(improvement) × E(seconds saved | improvement) × repetitions
net benefit      = expected savings − (slice cost × extra evaluations)
```

This is the same cost-sensitive comparison used by expected improvement per second (Snoek, Larochelle, and Adams, *Practical Bayesian Optimization of Machine Learning Algorithms*, NeurIPS 2012) and by value-of-information stopping, without a Gaussian process. Bergstra and Bengio (*Random Search for Hyper-Parameter Optimization*, JMLR 2012) are the reason the search stays a short discrete list: most of the gain, when it exists, is in a few layer, infill, and interaction settings.

**Assumption.** Slice time observed on the baseline is a usable estimate of the next slice of the same mesh. That assumption failed when Track 7D multiplied a long print duration by a fixed percentage and treated the product as available savings. The correction uses the observed slice cost and a capped, geometry-dependent conditional savings. A long print no longer creates a large opportunity by itself.

**Failure mode.** The prior can still under-call a real interaction. Cheap meshes therefore finish the existing short candidate list instead of stopping after three non-improving trials. Expensive meshes do not.

## Learning from previous slices

Feurer, Springenberg, and Hutter, *Initializing Bayesian Hyperparameter Optimization via Meta-Learning* (AAAI 2015), warm-start a search from configurations that worked on similar past tasks. The similarity here is an interpretable geometry and purpose vector already implemented in `studio/optimizer/similarity.py`, not a latent embedding.

**Adopted, with a provenance bugfix.** Track 7D wrote benchmark records as `development_experiment` and then queried with the default allow-list `user_production`, so every history-enabled run saw zero records. Retrieval now uses the provenance of the history stream being read. Material, nozzle, and support-policy mismatches still reject a record. Printer names that both refer to the H2D are compatible. A different objective is informational: it can inform a runtime estimate, and it does not create a warm start.

**Not adopted.** BoTorch and SMAC3. Both are credible optimizers (https://github.com/pytorch/botorch, https://github.com/automl/SMAC3). They add a heavy runtime and, on a few dozen dependent geometry pairs, would not be identifiable. Hutter, Hoos, and Leyton-Brown's sequential model-based configuration is the conceptual parent of the existing APMS search and stays available through `--engine apms`.

**Small-sample limits.** Many trials on one object are one geometry, not many geometries. Confidence still requires independent geometries and agreement of the observed effect. Historical similarity never marks a configuration verified. Physical outcomes stay in `studio/physical_outcomes.py` and are not calibration updates.

## Evaluation integrity

Grouped comparison treats a geometry family as the sampling unit. PLA and PETG of the same mesh are paired observations, not two independent products. The Track 7D promotion report initialized eight correctness counts to zero. That is not a measurement. Gates in `studio/optimizer/qualification.py` return `PASS`, `FAIL`, `UNKNOWN`, or `NOT_APPLICABLE` only after reading evidence. An empty mandatory population is `UNKNOWN`.

**Implementation decision.** Production promotion remains Track 6C when any mandatory gate is not `PASS` or when the fresh performance comparison against APMS Automatic was not executed. Frozen Track 7D numbers are used only to correct the historical Standard-preparation arithmetic. They are not a new held-out test.

## Bambu Studio

Headless settings behavior remains as verified for Track 7D against Bambu Studio `PrintConfig`: adaptive layer height is not a headless switch, and `ironing_type` accepts `no ironing`, `top`, `topmost`, and `solid`. This track does not add settings.
