# Track 7C — Production Promotion Assessment

**Current Production Default:** `PRODUCTION_ENGINE = "track6c"` (kept unchanged in Track 7C).  
**Evidence Basis:** `94` real Bambu Studio `02.09.02.65` comparative runs (`307` invocations) in [reports/track7c_results.json](file:///c:/Github/AI-3D-Design/reports/track7c_results.json).

## Strategy Options Evaluated

1. **Option A — Retain Track 6C:** Fast (`1.8–6.2 s` on typical parts, `59.3 s` on `dragon`), zero wasted exploration on `functional_bracket`, `bridge`, `dragon`, `corrected_f1_engine_cluster`, `tall_narrow`, `curved_cosmetic`, `thin_wall_enclosure`. Misses `2.2–6.8%` print-time savings on `flat_plaque`, `multi_part_assembly`, `saturn_v_rocket_body`, and `held_out_flanged_collar`.
2. **Option B — APMS Standard:** Captures all verified savings (`2.1–6.8%`) including `overhang`, but spends `11.8–38.1 s` on simple parts and **`268.04 s`** (`+208.7 s` overhead) on `dragon` for a 1-second difference. Not recommended as default.
3. **Option C — Intelligent Automatic (`7c.apms.1`):** Reduces median optimization overhead by **`57.15%`** vs APMS Standard (`50.55%` on `dragon`) while retaining **100%** of the `2.2–6.8%` gains on `flat_plaque`, `multi_part_assembly`, `saturn_v_rocket_body`, and `held_out_flanged_collar`. Missed `2.1–2.4%` on `overhang` due to early `FRONTIER_STAGNATION`.
4. **Option D — Conditional Hybrid (Recommended Next Candidate):** Use `track6c` immediately when `observed_baseline_s >= 30s` and no finish/support opportunity is flagged (avoiding the `dragon` `73–133 s` overhead completely), and run `7c.apms.1` `automatic` when baseline slicing is fast (`< 15 s`) or high-relevance parameters (`layer_height_mm`, `ironing_type`, `infill_density_pct`) are active.

## Recommendation

Keep `PRODUCTION_ENGINE = "track6c"` as the default in this commit, expose `automatic` as an opt-in in CLI (`--effort automatic --engine apms`) and WebViewer (`#sliceEffort`), and promote **Option D (Conditional Hybrid)** only after user review of this report and initial Track 8 physical print feedback (`PHYSICAL_VALIDATION_REQUIRED`).
