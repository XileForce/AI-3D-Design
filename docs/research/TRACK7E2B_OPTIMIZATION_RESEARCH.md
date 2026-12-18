# Track 7E.2B optimization notes

The useful operating range is fewer than 20 expensive slicer evaluations. A large Bayesian optimizer is not justified until a cheap candidate generator shows lower generation regret on the frozen synthetic protocol.

This session adds explicit population accounting and a bounded proposal generator. It does not adopt SMAC, a tree-structured Parzen estimator, or a new production engine. Track 6C remains the default. The development regret figures from the earlier sweep stay development evidence until the corrected full matrix is run.
