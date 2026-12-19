# Track 8C.3B summary

Production engine remains Track 6C. No production promotion is authorized.

## Confirmation, budget 8, 6,000 enriched instances

| Strategy | Mean regret | P95 regret | Opportunity retention | Evaluations | Expense | Net benefit |
|---|---:|---:|---:|---:|---:|---:|
| Track 6C | 0.9421 | 1.0000 | 0.0579 | 1.00 | 4.89 | 0.00 |
| APMS Automatic | 0.5373 | 1.0000 | 0.4627 | 4.55 | 16.56 | 81.79 |
| APMS Standard | 0.7646 | 1.0000 | 0.2354 | 3.87 | 18.94 | 29.24 |
| Hybrid | 0.8980 | 1.0000 | 0.1020 | 2.57 | 12.51 | 7.43 |
| Random | 0.4127 | 1.0000 | 0.5873 | 8.00 | 37.78 | 112.51 |
| Maximin | 0.3240 | 1.0000 | 0.6760 | 8.00 | 37.74 | 135.81 |
| Geometry Maximin | 0.2964 | 1.0000 | 0.7036 | 8.00 | 37.47 | 143.39 |
| Pairwise | 0.2758 | 1.0000 | 0.7242 | 8.00 | 37.32 | 142.75 |
| Hierarchical Pairwise | 0.2758 | 1.0000 | 0.7242 | 8.00 | 37.32 | 142.75 |
| Cost-aware | 0.3077 | 1.0000 | 0.6923 | 8.00 | 37.97 | 136.34 |
| Sequential refinement | 0.4519 | 1.0000 | 0.5481 | 8.00 | 38.08 | 91.49 |
| Extra Trees SMBO | 0.3241 | 1.0000 | 0.6759 | 8.00 | 37.85 | 132.45 |
| Adaptive strategy | 0.3594 | 1.0000 | 0.6406 | 8.00 | 38.30 | 122.57 |

Expense is simulated evaluation expense in seconds. Overhead is measured algorithm time and is much smaller. These are not physical print times.

## Other measured conditions

Matched to Hybrid's realized evaluation count, AMS had the lowest mean regret (0.6453) among the compared strategies.

At a 30-second expense budget, geometry-weighted Maximin had the lowest mean regret (0.3802).

Invalid feasible selections on confirmation: 0.

## Research conclusion

At eight evaluations, hierarchical pairwise covering was the strongest measured strategy. AMS improved substantially on Hybrid and Track 6C, and it was strongest when challengers were limited to Hybrid's realized evaluation count. AMS did not beat pairwise covering at the primary budget. At budget 32, AMS mean regret was 0.0885 versus 0.1641 for hierarchical pairwise. A simple strategy winning at the primary budget is an acceptable research outcome.

Quantity changed Hybrid's realized evaluation count slightly, from 2.44 at quantity 1 to 2.71 at quantity 100. AMS used the full allotted budget of 8 at every measured quantity, so quantity-sensitive AMS stopping was not demonstrated under the primary full-budget setting.
