# Track 8C.3B statistical analysis

Primary confirmation comparison: AMS experimental versus Hybrid at budget 8, paired by instance.

- Paired instances with defined regret: 5,800
- Mean regret difference (AMS − Hybrid): −0.5385
- 95% bootstrap interval: [−0.5489, −0.5278]
- Bootstrap draws: 2,000
- Effect size: −1.34

The interval excludes zero. This supports a lower AMS regret than Hybrid on the unmatched budget-8 comparison. Hybrid used about 2.6 evaluations on average, so this is not a matched-evaluation claim.

Hierarchical pairwise remained the strongest fixed strategy on validation and confirmation. AMS did not beat that fixed comparator. Relative regret overhead versus Maximin on confirmation was about 11%, above the provisional 5% target.

Family-level heterogeneity and worst families are recorded in `reports/track8c3b_statistical_analysis.json`.
