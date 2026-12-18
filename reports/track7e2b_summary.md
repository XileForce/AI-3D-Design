# Track 7E.2B summary

All three preregistered populations finished. A limited run was not used.

| Split | Instances | Synthetic comparisons | Wall time |
|---|---:|---:|---:|
| Development | 3,000 | 1,956,000 | 869 s |
| Validation | 3,000 | 1,956,000 | 1,051 s |
| Final held-out | 6,000 | 3,912,000 | 2,170 s |

Budgets included the original set and the supplemental budgets 2, 4, 6, and 10. Four worker processes were used. Raw shards stayed in `reports/track7e2b_work/` and are not committed.

On the shared candidate domain at 8 evaluations, held-out mean regret was:

| Strategy | Mean regret | Opportunity retention | Incorrect acceptances |
|---|---:|---:|---:|
| Pairwise | 0.044 | 0.766 | 0 |
| Geometry-weighted | 0.051 | 0.723 | 0 |
| Maximin | 0.070 | 0.654 | 0 |
| Hybrid fixed pool | 0.185 | 0.115 | 0 |

Pairwise reduced held-out regret by about 76% relative to the fixed-pool hybrid and was also lower than plain maximin. Eligible selection stayed about 96.7%. These are synthetic objective values, not measured print times and not a production promotion.

Track 6C remains the production default.
