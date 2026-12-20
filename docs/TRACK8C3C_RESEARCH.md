# Track 8C.3C research notes

## Portfolio search under tiny budgets

An eight-evaluation manufacturing search is too short for a conventional multi-armed bandit to learn expert quality from scratch. MOSAIC therefore combines:

- observable cold-start weights from domain size, geometry availability, budget, and quantity
- complementary experts: pairwise coverage, hierarchical interaction, cost-aware exploration, geometry-weighted maximin, incumbent refinement, and Extra-Trees acquisition
- one shared evaluation per step
- conservative within-problem credit only for the expert whose top proposal was actually evaluated

This follows Brochu, Hoffman and de Freitas, *Portfolio Allocation for Bayesian Optimization* (GP-Hedge), adaptive operator selection that credits only observed operator outcomes, and fixed-budget algorithm-portfolio work by Yoshikawa and Tanabe. Sequential portfolios can help even without parallel evaluation (Dinu, Vermetten, Doerr).

MOSAIC does not hardcode the Track 8C.3B budget winners into a routing table. Validation selected plain Pairwise as the strongest fixed strategy. Confirmation then tested whether MOSAIC beat that comparator.

## Result

On the fresh interaction confirmation at eight evaluations, Pairwise remained the strongest fixed strategy. MOSAIC improved on Hybrid and AMS, but it did not beat Pairwise. At larger budgets on the fixed-budget subset, MOSAIC led at 12 evaluations and geometry-weighted Maximin led at 32. Those subset results are exploratory relative to the preregistered budget-8 primary comparison.
