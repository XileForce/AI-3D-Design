# Track 7A optimization research notes

Retrieved 16 December 2026. These notes say what was adopted. They do not claim that a published solver was reimplemented.

## Random search

Bergstra and Bengio, Journal of Machine Learning Research 13:281–305, 2012. [Random Search for Hyper-Parameter Optimization](https://jmlr.org/papers/v13/bergstra12a.html).

The abstract's useful point for this studio is that only a few parameters matter, and which ones matter changes with the problem. A grid that spends trials on unimportant axes is a poor use of a budget of 3, 8, or 18 slices. Random search is the baseline a new method has to beat, not a method to skip.

Adopted use: the benchmark still reports seeded random search from Track 7. Track 7A's own first wave is deterministic maximin sampling over single-parameter changes, which is a space-filling design rather than a random draw. Assumption: the active parameters are the ones the geometry screen left on. Cost: one distance calculation per candidate, negligible next to a slice. Limit: maximin on single-parameter changes does not by itself discover interactions.

## DMulti-MADS and NOMAD

[NOMAD](https://github.com/bbopt/nomad) is a C++ mesh-adaptive direct search solver. DMulti-MADS polls around nondominated points. It was not imported. The neighborhood phase is a project-specific echo of that idea: after a verified frontier point exists, try adjacent layer heights, wall counts, and infill values on that point. It is not mesh-adaptive direct search, and it has no convergence proof.

## ParEGO

Knowles, DOI [10.1109/TEVC.2005.851274](https://doi.org/10.1109/TEVC.2005.851274). ParEGO scalarizes expensive multiobjective problems and fits a surrogate. It was not adopted. A budget of 8 slicer calls is too small to fit a Gaussian process and still leave trials for the slicer. The Track 7 NumPy surrogate remains a benchmark challenger only.

## SMAC

[SMAC3](https://github.com/automl/SMAC3) searches conditional configuration spaces. It was not imported. The conditional part that was adopted is local: a parameter stays out of the pool when the geometry or the support policy makes it inactive, and an inactive setting does not count as a difference between two candidates.

## Latin hypercube, maximin, successive halving

A full Latin hypercube over a mixed conditional space was not built. The diverse phase uses greedy maximin distance on normalized numeric and categorical coordinates. Successive halving was not adopted: a slice is the whole evaluation, and there is no cheap partial fidelity that is safe to promote. Screening constraints before slicing is the only early reject.

## FFF interactions, anisotropy, roughness

Layer height changes shell count, stair-stepping, and time together. Those are dependencies the compiler applies, not free search variables. Pattern and layer height are treated as a real interaction: a pattern that is worse by itself can still be paired with a better layer height. Anisotropy stays a constraint and a note, not a strength prediction. The stair-step value remains a geometric proxy.

## Bambu Studio

[Bambu Studio](https://github.com/bambulab/BambuStudio) and the [Bambu Lab Wiki](https://wiki.bambulab.com/) name settings. They do not prove that Studio 02.09.02.65 stored a value. The optimizer keeps using `verify_applied_settings` on the sliced 3MF. A verified flag without that structure is unknown, not a pass.
