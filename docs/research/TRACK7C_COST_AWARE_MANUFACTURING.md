# Track 7C Research — Cost-Aware Manufacturing Optimization

**Status:** Research review completed against Track 7B real Bambu Studio `02.09.02.65` findings (`ace6827`).

---

## 1. Decision Context: Unusually Small Real-Slicing Budgets

Unlike hyperparameter optimization benchmarks that run 50–1,000+ evaluations, local Bambu Studio slicing on our Windows H2D workstation has:
- **Small trial budgets:** `quick = 3`, `standard = 8`, `exceptional = 18`, `automatic = dynamic (1..18)`.
- **Highly skewed evaluation costs:** A simple plaque or bracket slices in **~3–7 s**, whereas a complex organic sculpture (`dragon`, ~1.5M+ toolpath segments) takes **~47–53 s per slice** plus **~17–20 s** for toolpath verification.
- **Hard constraints before objectives:** Geometry validity, `strict_support_free` zero-support extrusion, `verify_applied_settings()`, structural wall/shell floors, and loaded-only mass checks are non-negotiable gates.

Because `N` is 1–18, heavy ML surrogates (deep GPs, BoTorch/PyTorch, multi-hundred-sample KDEs) overfit, add dependency weight, and cannot justify their complexity. Instead, we adapt exact, deterministic, low-overhead principles from the literature.

---

## 2. Primary Literature Evaluation

| Research Area | Key References | Core Mechanism | Applicability to 3–18 Slice Budgets | Track 7C Adoption Decision |
|---|---|---|---|---|
| **Cost-aware Bayesian optimization (EI/s)** | Snoek, Larochelle & Adams (2012), *Practical Bayesian Optimization of Machine Learning Algorithms*, NeurIPS | Maximize $\text{EI}(x) / \hat{c}(x)$ where $\hat{c}(x)$ models evaluation duration | Directly addresses the Dragon finding (`+76 s` wall time for `1 s` print gain). Even without a full GP, normalizing expected print-time/material/quality gain by predicted slicer runtime $\hat{c}(x)$ prevents wasting expensive slices on low-yield tweaks. | **Adopted (Lightweight):** Deterministic cost-normalized expected benefit score $\Delta U(x) / \hat{c}(x)$ using baseline-calibrated runtime estimator. |
| **Multi-fidelity & cost scaling** | Klein et al. (2017), *FABOLAS*, AISTATS; Li et al. (2018), *Hyperband*; Falkner, Klein & Hutter (2018), *BOHB*, ICML | Screen candidates on cheap proxies before committing full-cost evaluations | **High value.** Exact Bambu Studio slicing (Level 3) + G-code verification (Level 4) can be preceded by zero-cost Level 0 feasibility, Level 1 geometry proxies (cusp height, shell thickness, exposed top area), and Level 2 analytical/historical estimates. | **Adopted:** 5-level multi-fidelity pipeline (Levels 0–4), never letting Levels 0–2 override Level 4 safety gates. |
| **Knowledge-Gradient (KG)** | Frazier, Powell & Dayanik (2008), *SIAM J. Control Optim.* | One-step Bayes lookahead: value of information of the next measurement relative to stopping now | **High conceptual fit** for stopping decisions: stop when the best remaining candidate's expected improvement over the verified incumbent falls below a cost-adjusted threshold. | **Adopted (Heuristic Stopping):** Cost-aware stopping rules (`BASELINE_SUFFICIENT`, `EXPECTED_BENEFIT_TOO_LOW`, `EVALUATION_COST_TOO_HIGH`, `FRONTIER_STAGNATION`). |
| **SMAC & Racing** | Hutter, Hoos & Leyton-Brown (2011), *SMAC*, LION-5; Bergstra & Bengio (2012), *Random Search* | Categorical + conditional parameter spaces, instance features, early elimination (racing) | Instance features (geometry features + purpose) conditioning parameter relevance aligns directly with FFF. Racing eliminates dominated/infeasible configurations at Level 0–2 before real slicing. | **Adopted:** Geometry-conditioned relevance classification (`REQUIRED`..`INAPPLICABLE`) + Level 0–2 racing elimination. |
| **FFF Anisotropy & Surface Quality** | Published FFF literature (XY vs Z interlayer adhesion, cusp height $h \cos \alpha$) | Interlayer Z tensile strength is ~30–50% lower than XY; staircase cusp error scales as $h \cos(\alpha_{\text{horiz}})$ | Explains why load-aligned XY orientation and wall loops are locked under `strength` while sloped/curved parts benefit from `layer_height_mm` exploration. | **Adopted:** Preserves structural locks; uses $h \cos \alpha$ stair-step proxy and curved/sloped surface ratio to score `layer_height_mm` relevance. |
| **Bambu Studio Capabilities** | Bambu Lab Wiki; `bambulab/BambuStudio` CLI & preset schemas (`02.09.02.65`) | `--load-settings` JSON overrides, `Classic` vs `Arachne`, `Ironing`, `Variable Layer Height` | CLI exposes uniform `layer_height`, `wall_generator`, `ironing_type`, `top_surface_pattern`, `seam_position`, `brim_type`, `sparse_infill_*`, `outer_wall_speed`, etc. **Variable layer height** remains GUI-only (`enable_adaptive_layer_height` has no standalone headless CLI trigger). | **Adopted:** Explicit capability matrix (`SUPPORTED_AND_VERIFIED`, `SUPPORTED_EXPERIMENTAL`, `UNSUPPORTED`, `CALIBRATION_REQUIRED`). |

---

## 3. Limitations, Assumptions & Guardrails

1. **No invented physical claims:** Geometry proxies (`stair_proxy_mm`, `exposed_horizontal_top_area_mm2`) and slicer outputs (`prediction_seconds`, `filament_grams`) are **not** physical strength, surface roughness, or dimensional guarantees (`PHYSICAL_VALIDATION_REQUIRED`).
2. **Calibration isolation:** Nozzle temperature, flow ratio, pressure advance, shrinkage compensation, and max volumetric speed are never searched without explicit validated calibration evidence.
3. **Cold-start conservatism:** When historical slicing data is absent or geometry is unfamiliar, `automatic` effort reserves bounded exploration (at least 1–2 high-relevance checks if baseline evaluation cost is reasonable) so genuine opportunities (like the 4.6–5.3% plaque improvement) are not missed.
4. **No fixture hardcoding:** All relevance, cost, and stopping policies operate strictly on general geometry features, declared brief requirements, and observed slicer runtimes — never fixture names or model paths.
