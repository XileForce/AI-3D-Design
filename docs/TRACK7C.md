# Track 7C — Intelligent Cost-Aware Adaptive Manufacturing

**Starting Commit:** `ace682706d53289949511771dae4f30ed9d437ad` (Track 7B)  
**Workstation:** Windows 11, Bambu Studio `02.09.02.65`, Bambu Lab H2D (`0.4 mm` nozzle)  
**Algorithm:** `7c.apms.1` (`PRODUCTION_ENGINE = "track6c"` retained pending user promotion decision)

---

## 1. Confirmed Track 7B Defects & Corrections Implemented

1. **True End-to-End `prepare_project()` Production Benchmarking (`studio/workstation.py`):**
   - `pipeline="production"` now executes the complete `studio.manufacturing.prepare_project()` workflow inside isolated per-arm temporary projects (intent resolution, `assess()`, orientation/support/layout selection, alternative evaluation, verification, and publication), separated from `pipeline="isolated"`.
2. **Fair Cold-Cache Isolation (`studio/workstation.py`):**
   - Under `cache_mode="cold"`, each arm (`track6c`, `apms_automatic`, `apms_standard`, `apms_exceptional`) runs in an isolated `.cache` directory (`project_dir / arm`), and Track 6C's cold timing excludes separate warm-cache checks.
3. **Full Checkpoint Integrity (`studio/workstation.py`):**
   - `_external_profile_digest()` hashes resolved `resolve_h2d_profiles()` (`machine`, `process`, `filament`), `assessment.VERSION`, `APMS_VERSION`, `slicer_version`, `pipeline`, `cache_mode`, and `materials`. Changed external profiles or mock checkpoints are invalidated on `--resume`.
4. **Measurement Integrity (`studio/workstation.py`):**
   - Records `planning_s`, `cold_wall_clock_s`, `actual_slicer_launches`, `cache_hits`, `stopping_reason`, `rejection_code`, and `optimization_summary` per run.

---

## 2. Architecture Summary

- **Research ([docs/research/TRACK7C_COST_AWARE_MANUFACTURING.md](file:///c:/Github/AI-3D-Design/docs/research/TRACK7C_COST_AWARE_MANUFACTURING.md)):** Adapted Snoek et al. (2012) EI/s, multi-fidelity screening (FABOLAS/BOHB), SMAC instance-feature conditioning, and FFF anisotropy/cusp physics to 1–18 trial slicing budgets.
- **Geometry Features & Relevance ([studio/optimizer/geometry.py](file:///c:/Github/AI-3D-Design/studio/optimizer/geometry.py)):** Added `largest_contiguous_top_area_mm2`, `inclination_distribution`, `curved_surface_pct`, `overhang_severity_ratio`, `classify_manufacturing_behavior()`, and `classify_parameter_relevance()` (`REQUIRED` .. `INAPPLICABLE` / `LOCKED`).
- **Cost Model, Multi-Fidelity & Automatic Effort ([studio/optimizer/cost_model.py](file:///c:/Github/AI-3D-Design/studio/optimizer/cost_model.py)):** Added `estimate_evaluation_cost_s()` (calibrated from observed baseline runtime), `screen_candidate_multifidelity()` (Levels 0–2), and `recommend_automatic_effort()` (dynamic cap `1..18`).
- **Upgraded Search `7c.apms.1` ([studio/optimizer/search.py](file:///c:/Github/AI-3D-Design/studio/optimizer/search.py)):** Frozen `7a.apms.1` in `apms_track7a.py`. Added `automatic` effort (`studio/optimizer/contract.py`, `studio/intent.py`, `studio/cli.py`, `studio/static/index.html`, `studio/static/viewer.js`), cost-normalized `benefit_per_second` ranking, and canonical stopping reasons (`BASELINE_SUFFICIENT`, `EVALUATION_COST_TOO_HIGH`, `FRONTIER_STAGNATION`, `SEARCH_SPACE_EXHAUSTED`, `TRIAL_BUDGET_EXHAUSTED`, `TIME_BUDGET_EXHAUSTED`, `VERIFICATION_BLOCKED`, `cancelled`).
- **Capabilities & History ([studio/optimizer/capabilities.py](file:///c:/Github/AI-3D-Design/studio/optimizer/capabilities.py), [studio/optimizer/history.py](file:///c:/Github/AI-3D-Design/studio/optimizer/history.py)):** Explicit Bambu Studio `02.09.02.65` capability matrix (confirming `variable_layer_height` remains GUI-only `UNSUPPORTED` headlessly) and sanitized `optimization_history.jsonl` with held-out leakage exclusion.

---

## 3. Real Windows Comparative Qualification Results (`reports/track7c_results.json`)

- **Total runs:** `94` (`pipeline="production"` cold-cache `prepare_project()` + `isolated` & `apms_exceptional` checks)
- **Total real Bambu Studio `02.09.02.65` invocations:** `307`
- **Median `apms_automatic` overhead reduction vs `apms_standard`:** **`57.15%`** (mean **`52.34%`**, target `>= 40%`)
- **Heavy-mesh (`dragon`) overhead reduction:** **`50.55%`** (`132.54 s` vs `268.04 s`, target `>= 50%`)
- **Warm-cache check (`flat_plaque`, `apms_automatic`):** `0.1266 s` (`3` cache hits, `0` slicer launches)

### Highlighted Real-Slicer Comparisons (`production`, Cold-Cache Isolated)

| Geometry | Mat | `track6c` Time / Wall | `apms_automatic` Time / Wall | `apms_standard` Time / Wall | Outcome / Notes |
|---|---|---:|---:|---:|---|
| `flat_plaque` | `pla` | 1456s / 1.87s | **1379s (-5.3%)** / 5.05s | 1379s / 11.85s | **100%** gain retained, **-57.4%** wall vs std |
| `flat_plaque` | `petg` | 1463s / 1.79s | **1395s (-4.6%)** / 5.04s | 1395s / 11.77s | **100%** gain retained, **-57.2%** wall vs std |
| `multi_part_assembly` | `pla` | 1310s / 1.86s | **1221s (-6.8%)** / 5.21s | 1221s / 12.08s | **100%** gain retained, **-56.9%** wall vs std |
| `multi_part_assembly` | `petg` | 1331s / 1.82s | **1241s (-6.8%)** / 5.18s | 1241s / 12.20s | **100%** gain retained, **-57.5%** wall vs std |
| `saturn_v_rocket_body` | `petg` | 7367s / 6.23s | **7205s (-2.2%)** / 26.86s | 7205s / 38.09s | **100%** gain retained (`11.40g` vs `11.66g`) |
| `held_out_flanged_collar` | `pla` | 1426s / 3.01s | **1347s (-5.5%)** / 7.81s | 1347s / 18.65s | **100%** gain retained on unseen geometry |
| `overhang` | `pla` | 1492s / 2.21s | 1492s / 9.59s (`FRONTIER_STAGNATION`) | **1457s (-2.3%)** / 13.35s | **Missed opportunity:** early stagnation stopped before `4.61g` / `1457s` |
| `corrected_f1_engine_cluster` | `petg` | 713s / 4.64s | 713s / 11.60s | 713s / 14.33s | Zero support segs (`strict_support_free`) |
| `original_f1_engine_cluster` | `petg` | Rejected (`0` launches) | Rejected (`0` launches) | Rejected (`0` launches) | `strict_support_free_geometry_blocker` |
| `unsupported_island` | `pla`/`petg` | Rejected (`0` launches) | Rejected (`0` launches) | Rejected (`0` launches) | `floating_region` |
| `dragon` | `pla` | 33871s / 59.29s | 33868s / 132.54s | 33870s / 268.04s | **-50.6%** overhead vs std (`track6c` still 2.2x faster) |

---

## 4. Phase 9 Ablation Results (`benchmarks/track7c/run_track7c_bench.py`)

| Variant | Held-out Mean Regret (s) | Mean Slicer Trials | Finding |
|---|---:|---:|---|
| `full_7c_automatic` | `6.053` | `6.2` | Balanced speed/quality baseline |
| `no_cost_ranking` | `20.235` | `6.8` | Removing `benefit_per_second` ranking degrades regret **3.3x** |
| `no_neighborhood` | `40.125` | `6.5` | Disabling coordinate neighborhoods degrades regret **6.6x** |
| `no_interaction` | `22.435` | `7.1` | Disabling paired interactions degrades regret **3.7x** |
| `no_adaptive_stopping` | `4.035` | `11.4` | Saves `2.0 s` synthetic regret at **+84%** more evaluations |

---

## 5. Engineering Acceptance Targets Check

| Target | Measured Result | Status |
|---|---|---|
| Blocking manufacturing violations accepted | `0` | Pass |
| Unverified configurations published | `0` | Pass |
| Unauthorized calibration changes | `0` | Pass |
| Mock evidence contaminating real results | `0` | Pass |
| Incorrect `strict_support_free` acceptance | `0` | Pass |
| `automatic` median overhead reduction vs `apms_standard` | **`57.15%`** (target `>= 40%`) | Pass |
| Heavy-mesh (`dragon`) overhead reduction | **`50.55%`** (target `>= 50%`) | Pass |
| Retained meaningful verified time savings | 7/9 pairs **100%** retained; 2 `overhang` pairs missed (`2.05–2.35%`) | Honest partial (78%) |
