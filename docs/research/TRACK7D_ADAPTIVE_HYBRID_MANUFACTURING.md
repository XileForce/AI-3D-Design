# Track 7D Research — Adaptive Hybrid Manufacturing, Experience-Based Optimization, and Production Readiness

**Date:** 2026-12-16  
**Scope:** Research synthesis for Adaptive Hybrid Manufacturing (AHM) on Windows Bambu Studio `02.09.02.65` + Bambu Lab H2D (`0.4 mm` nozzle) under small slicing budgets (`1–18` evaluations).

---

## 1. Executive Summary & Constraints

Track 7C demonstrated that `apms_automatic` (`7c.apms.1`) retained `~89%` of `apms_standard` estimated printing-time savings across 27 comparable production cases while reducing total preparation time from `679.85 s` to `335.23 s`. However, Track 7C also revealed:
1. **Unnecessary search overhead:** 20 of 27 comparable cases produced identical estimated printing times to Track 6C (`125.79 s` total baseline preparation vs `335.23 s` Automatic), and only 6 cases saved enough predicted print time to outweigh preparation overhead for a single print (`quantity = 1`).
2. **Heavy-mesh penalty:** `dragon` spent `132.54 s` (`+73.25 s` over Track 6C's `59.29 s`) to save `3 s` of predicted print time.
3. **Premature overhang stopping:** Both `overhang` (PLA/PETG) cases stopped at `FRONTIER_STAGNATION` after 4 launches, missing `35 s` of verified savings (`~4.6%` mass / `2.1–2.4%` time) discovered by Standard.
4. **Disconnected history:** `studio/optimizer/history.py` existed but was never wired into `engine.py` or `manufacturing.py`.

To solve these without overfitting, heavy ML dependencies, or speculative physical claims, Track 7D adopts transparent, low-overhead algorithms grounded in primary literature.

---

## 2. Small-Dataset, Selection-Bias, and Sim-to-Real Guardrails

1. **Small-N Regime (`N = 1..18` per part, tens of distinct geometries):** Heavy parametric surrogates (deep neural nets, multi-output GPs via BoTorch) have too many degrees of freedom and add GPU/PyTorch overhead. We prefer **instance-conditioned decision rules, k-NN similarity over normalized geometric features, and cost-normalized analytical screening**.
2. **Selection Bias in Historical Records:** Optimization history only contains configurations that were *proposed and sliced* (often near previous winners). Naive averaging over historical records overestimates expected gains and underestimates failure rates. Track 7D therefore:
   - Preserves failed/rejected configurations in history (`verified=False`, `rejection_reason`).
   - Weights confidence by **independent geometry count** (not raw trial count from one object).
   - Never uses historical similarity to bypass Level 4 Bambu Studio verification.
3. **Estimated vs. Physical Performance:** Bambu Studio `prediction_seconds`, `filament_grams`, and G-code toolpaths are **slicer estimates**, not physical print duration, dimensional accuracy, interlayer strength, or surface quality. Track 7D keeps `optimization_history` strictly separate from Track 8 `physical_outcomes`.

---

## 3. Research Evaluation by Domain

### 3.1 Algorithm Selection & Portfolios (Rice 1976; Bischl et al. 2016 *ASlib*)
- **Source:** Rice, J. R. (1976), *The Algorithm Selection Problem*, Advances in Computers 15; Bischl, B. et al. (2016), *ASlib: A Benchmark Library for Algorithm Selection*, Artificial Intelligence 237 (arXiv:1506.02465, verified).
- **Intended benefit:** Per-instance routing between `BASELINE_ONLY`, `HISTORICAL_WARM_START`, `TARGETED_SEARCH`, `ADAPTIVE_SEARCH`, `EXTENDED_SEARCH`, and `MANUFACTURING_REVIEW` using cheap Stage-1 geometry features before committing expensive Stage-3 slicing.
- **Assumptions:** Stage-1 feature extraction (`analyze_mesh` + `assess`) is fast (`< 0.5 s` for typical CAD, `< 3 s` for heavy meshes) and correlates with which optimization portfolio is worthwhile.
- **Implementation:** `studio/optimizer/router.py` (`AdaptiveHybridRouter`) computes geometry features, opportunity classifications, and expected evaluation cost, then selects the portfolio strategy with lowest expected regret + computation cost.
- **Computational cost:** `< 5 ms` after `analyze_mesh`.
- **Data requirements:** Works cold-start (zero history) via geometric priors; improves as history accumulates.
- **Failure modes:** Misclassifying a high-opportunity part as `BASELINE_ONLY` (false negative) or routing a flat/inflexible part to `ADAPTIVE_SEARCH` (false positive). Mitigated by sensitivity analysis and bounded `TARGETED_SEARCH` fallback when uncertainty is high.
- **Validation methodology:** Counterfactual routing regret analysis on 27+ development cases and 8+ independent held-out geometry families.
- **Decision:** **Adopted.** Core foundation of AHM.

### 3.2 Cost-Sensitive Classification & Value of Information (Snoek et al. 2012; Frazier et al. 2008)
- **Source:** Snoek, J., Larochelle, H., & Adams, R. P. (2012), *Practical Bayesian Optimization of Machine Learning Algorithms*, NeurIPS (EI/s); Frazier, P. I., Powell, W. B., & Dayanik, S. (2008), *A Knowledge-Gradient Policy for Sequential Information Collection*, SIAM J. Control Optim.
- **Intended benefit:** Avoid spending `73+ s` of slicing time to gain `3 s` of predicted print time when `quantity = 1`, while still exploring when `expected_benefit * print_quantity > evaluation_cost`.
- **Assumptions:** Predicted evaluation duration `c_hat(x)` is monotonically related to mesh complexity, layer count, and baseline observed slice time.
- **Implementation:** `studio/optimizer/cost_model.py` (`estimate_evaluation_cost_s`, `screen_candidate_multifidelity`) and `studio/optimizer/opportunity.py` compute Value of Information (VoI) = `expected_savings_s * effective_quantity - incremental_eval_cost_s`.
- **Computational cost:** `O(K)` arithmetic over `K <= 30` candidate configs (`< 1 ms`).
- **Data requirements:** Baseline observed slice time (from incumbent) + geometry features; optionally refined by historical runtime records.
- **Failure modes:** Underestimating savings on unexpected parameter interactions (e.g. `overhang` `layer_height_mm` + `infill_density_pct`). Mitigated by keeping a small interaction reserve when high-leverage parameters remain untested.
- **Validation methodology:** Ablation disabling cost prediction and VoI stopping; real-slicer net elapsed-time comparison vs Track 6C and Track 7C Automatic.
- **Decision:** **Adopted.**

### 3.3 Expected Improvement per Unit Cost & Multi-Fidelity Screening (SMAC / Hyperband / Random Search)
- **Source:** Hutter, F., Hoos, H. H., & Leyton-Brown, K. (2011), *Sequential Model-Based Optimization for General Algorithm Configuration (SMAC)*, LION-5; Bergstra, J., & Bengio, Y. (2012), *Random Search for Hyper-Parameter Optimization*, JMLR; [SMAC3](https://github.com/automl/SMAC3).
- **Intended benefit:** Prioritize candidates with highest expected improvement per second of Bambu Studio execution, while preserving deterministic diversity across parameter families.
- **Assumptions:** Discrete/categorical manufacturing spaces (`layer_height_mm`, `infill_pattern`, `wall_generator`, `ironing_type`) are small enough that structured single-factor + interaction screening outperforms unguided random search.
- **Implementation:** Retained and refined in `studio/optimizer/search.py` (`7d.ahm.1` / `7c.apms.1` upgrade): single-factor coverage first (preventing early stagnation before key families like `layer_height_mm` or `infill_density_pct` are tested), followed by cost-normalized ranking and targeted pair interactions.
- **Computational cost:** `< 2 ms` per search step.
- **Data requirements:** None required; enhanced by historical priors.
- **Failure modes:** Single-factor greedy ordering missing non-separable pairs. Mitigated by `_interactions()` and preserving interaction budget.
- **Validation methodology:** `overhang` PLA/PETG regression tests + synthetic & real-slicer ablations.
- **Decision:** **Adopted.**

### 3.4 Meta-Learning Warm Starts & Nearest-Neighbor Retrieval (Feurer et al. 2015)
- **Source:** Feurer, M., Springenberg, J. T., & Hutter, F. (2015), *Initializing Bayesian Hyperparameter Optimization via Meta-Learning (MI-SMBO)*, AAAI (verified via AAAI / ml.informatik.uni-freiburg.de).
- **Intended benefit:** Transfer winning configurations from previously sliced, compatible geometries to warm-start new objects, reducing slicer launches needed to reach near-optimal configurations.
- **Assumptions:** Geometries with similar normalized shape/purpose/overhang/top-area features under the same material, nozzle, and objective respond similarly to manufacturing parameter changes.
- **Implementation:** `studio/optimizer/similarity.py` computes an interpretable weighted distance over normalized dimension ratios, absolute scale, surface-to-volume ratio, curvature %, overhang ratio, top-surface coverage, thin-feature flags, component count, and manufacturing purpose (preventing organic sculptures from matching mechanical enclosures). `studio/optimizer/history.py` retrieves compatible verified winners and compiles them for the current object's constraints.
- **Computational cost:** `O(H)` over `H` historical records (`< 5 ms` for `H < 5000`).
- **Data requirements:** At least 1–2 independent compatible geometries before warm-start confidence rises above threshold; falls back to `BASELINE_ONLY` / `TARGETED_SEARCH` when insufficient.
- **Failure modes:** Negative transfer from misleading or incompatible history. Mitigated by strict hardware/material/slicer/constraint compatibility filtering, confidence gating by independent geometry count, and always evaluating/preserving the purpose-driven baseline incumbent.
- **Validation methodology:** End-to-end learning acceptance tests (empty history, genuine learning vs no-history control, misleading history, incompatible history).
- **Decision:** **Adopted.**

### 3.5 Uncertainty Estimation & BoTorch Comparison
- **Source:** [BoTorch](https://github.com/pytorch/botorch) (Balandat et al., 2020, NeurIPS); k-NN distance & sample-count variance heuristics.
- **Intended benefit:** Recognize unfamiliar geometries (high feature distance to history or sparse compatible neighbors) without triggering blind maximum-budget searches.
- **Assumptions:** Distance in normalized geometry+purpose space + variance across neighbor outcomes bounds epistemic uncertainty.
- **Implementation:** Lightweight explicit uncertainty score `u in [0, 1]` from neighbor count, max similarity, and effect consistency. **BoTorch** is **rejected** for production runtime because it requires PyTorch/GPyTorch (`> 1 GB` dependency) and offers no advantage over exact k-NN + analytical screening at `N <= 18`.
- **Computational cost:** `< 1 ms`.
- **Data requirements:** Works with `0` history (`u = 1.0` -> bounded `TARGETED_SEARCH` when cheap, `BASELINE_ONLY` when expensive).
- **Failure modes:** Overconfident extrapolation if all historical records come from a single geometry. Mitigated by grouping by `geometry_sha256` / `fixture_id` when counting independent demonstrations.
- **Validation methodology:** Held-out geometry uncertainty & cold-start tests.
- **Decision:** **Adopted (lightweight k-NN uncertainty); BoTorch rejected for production.**

### 3.6 Multiobjective Decision-Making
- **Source:** Lexicographic constraint satisfaction + scalarized objective (`balanced`, `fastest`, `minimum_material`, `visual_quality`, `strength`, `precision`).
- **Intended benefit:** Balance print time, filament mass, and surface/structural requirements without sacrificing hard constraints.
- **Implementation:** `studio/optimizer/objectives.py` + `studio/optimizer/constraints.py`. Hard feasibility gates run first; Pareto-non-dominated verified alternatives are presented alongside the selected winner.
- **Decision:** **Adopted (already in place, preserved).**

### 3.7 FFF Process Optimization & Production Batch Economics
- **Source:** Standard FFF cusp-height physics ($h \cos \alpha$), interlayer Z-anisotropy, and batch amortization ($\text{Net} = Q \cdot \Delta t_{\text{print}} - \Delta t_{\text{prep}}$).
- **Intended benefit:** Amortize optimization overhead over `print_quantity` (`requested_part_count`, `expected_production_quantity`, `expected_repeat_jobs`) and compute break-even quantities and optional material cost savings (`filament_cost_per_kg`).
- **Assumptions:** Repeated identical prints scale print-time savings linearly with repeat count; multi-object single-plate batches use actual plate-level slicer/layout estimates rather than naive `N * single_time`.
- **Implementation:** `studio/optimizer/economics.py` + `DesignBrief` quantity/urgency/cost fields.
- **Failure modes:** Assuming multi-object plate time equals `N * single_time`. Mitigated by requiring plate-level estimates for multi-object plates and clearly labeling extrapolated repeat estimates.
- **Decision:** **Adopted.**

### 3.8 Bambu Studio Source & Verification (`02.09.02.65`)
- **Source:** [bambulab/BambuStudio](https://github.com/bambulab/BambuStudio) (`src/libslic3r/PrintConfig.cpp`, `PrintConfig.hpp`, issue `#1963`), [Bambu Lab Wiki](https://wiki.bambulab.com/), and local `bambu-studio.exe --debug 2` verification.
- **Verified findings:**
  - `--load-settings` requires fully resolved JSONs (no `inherits` resolution in CLI — already handled by `studio/slicer.py::resolve_h2d_profiles`).
  - `ironing_type` supports `no ironing`, `top`, `topmost`, `solid`; produces `; FEATURE: Ironing` in G-code.
  - `adaptive_layer_height` is commented out in `PrintConfig.cpp` / `PrintConfig.hpp` and remains GUI-only (`UNSUPPORTED` in headless CLI).
  - `wall_generator` (`classic`, `arachne`), `sparse_infill_density`, `sparse_infill_pattern`, `layer_height`, `wall_loops`, `brim_type`, `enable_support`, `support_type`, `print_sequence` are all `PRODUCTION_VERIFIED` / `REAL_SLICER_VERIFIED` via `verify_applied_settings()` and `inspect_gcode_toolpaths()`.
- **Decision:** **Adopted** into updated `studio/optimizer/capabilities.py` matrix.
