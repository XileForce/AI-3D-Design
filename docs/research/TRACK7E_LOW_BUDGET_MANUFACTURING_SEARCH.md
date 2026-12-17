# Low-budget manufacturing search

The evaluation budget on this printer is a handful of real slices. A model that needs dozens of observations before its acquisition function is meaningful is a poor fit for that budget.

## What the literature is for

Rice's algorithm-selection problem is the reason Track 6C, APMS, and Hybrid stay separate policies instead of one blended score. Bergstra and Bengio showed that random search is a serious baseline when only a few trials are affordable. Snoek, Larochelle, and Adams, and the SMAC line from Hutter, Hoos, and Leyton-Brown, are the right framing for conditional categorical settings such as infill pattern and support. Feurer's meta-learning initialization and Klein's multi-fidelity work explain why a warm start is attractive and also why a warm start from the wrong material or nozzle is not evidence. BoTorch and NOMAD are capable libraries for those ideas. They were not added. The failure on the contoured handle was a missing candidate in a six-evaluation queue, which a Gaussian process cannot repair if the candidate is never proposed.

## What was adopted

- A reserved interaction trial for a layer-height and infill-pattern pair that is not the best single-parameter change. This is a tiny pairwise probe, not a covering array of the full conditional space.
- A curved-surface prior so a long, inexpensive functional part is not treated as if it had nothing to gain. The prior is a heuristic. It is not a calibrated probability.
- Engine-neutral retrospective value, separate from whether the router wrote a strategy name.

## What was rejected for this track

- Installing SMAC3 or BoTorch. The existing NumPy challenger already covers the synthetic comparison, and a new dependency would not reconstruct the missing handle settings.
- Treating a negative expected value as a reason to spend the reserve anyway. The reserve is only emitted when the interaction budget has room and both parameters exist.
- Using winner-only historical rows as an unbiased replay of a new policy. Those rows were chosen by the policy that created them.

## Evidence limit

The synthetic suite checks exact regret on a 12-point grid for 30 families and 4 seeds at budgets 3 and 8. It does not establish a better physical print. One hundred instances per family were not run.
