# Track 7D Real Workstation Qualification Summary

- **Algorithm:** `7d.ahm.1` (Bambu Studio `02.09.02.65`)
- **Total Real Bambu Studio Invocations:** `525`
- **Benchmark Wall Clock:** `2233.45 s`
- **Recommended Engine:** `track6c` (Option D — Limited Hybrid Promotion)

## Development Comparative Summary (vs Track 6C / APMS Automatic / APMS Standard)

- **Comparable pairs:** `25` (excluded `3`)
- **Track 6C Prep / Print:** `139.231s` / `91224.0s`
- **APMS Automatic Prep / Print:** `364.697s` / `90735.0s`
- **APMS Standard Prep / Print:** `736.672s` / `90666.0s`
- **AHM (with history) Prep / Print:** `358.851s` / `90736.0s`
- **Net Elapsed-Time Benefit vs Track 6C:** `268.38s` (95% bootstrap CI: `[-137.68, 808.48]`)
- **Opportunity Retention (Count / Magnitude):** `0.714286` / `0.874101`

## Held-Out Independent Geometries (8 Families)

- **Comparable pairs:** `8`
- **Net Elapsed-Time Benefit vs Track 6C:** `151.319s`
- **Opportunity Retention (Magnitude):** `1.0`

## Per-Run Results

| Split | Fixture | Mat | Arm | Verified | Print (s) | Mass (g) | Wall (s) | Launches | Strategy / Stop |
|---|---|---|---|---|---:|---:|---:|---:|---|
| development | `flat_plaque` | `pla` | `track6c` | `True` | 1456 | 11.68 | 2.7501 | 1 | ok |
| development | `flat_plaque` | `pla` | `apms_automatic` | `True` | 1379 | 11.62 | 5.2543 | 3 | SEARCH_SPACE_EXHAUSTED |
| development | `flat_plaque` | `pla` | `apms_standard` | `True` | 1379 | 11.62 | 12.0819 | 7 | SEARCH_SPACE_EXHAUSTED |
| development | `flat_plaque` | `pla` | `hybrid_no_history` | `True` | 1379 | 11.62 | 5.2333 | 3 | TARGETED_SEARCH |
| development | `flat_plaque` | `pla` | `hybrid_with_history` | `True` | 1379 | 11.62 | 5.1737 | 3 | TARGETED_SEARCH |
| development | `flat_plaque` | `petg` | `track6c` | `True` | 1463 | 11.51 | 1.8364 | 1 | ok |
| development | `flat_plaque` | `petg` | `apms_automatic` | `True` | 1395 | 11.45 | 5.2079 | 3 | SEARCH_SPACE_EXHAUSTED |
| development | `flat_plaque` | `petg` | `apms_standard` | `True` | 1395 | 11.45 | 12.3936 | 7 | SEARCH_SPACE_EXHAUSTED |
| development | `flat_plaque` | `petg` | `hybrid_no_history` | `True` | 1395 | 11.45 | 5.2316 | 3 | TARGETED_SEARCH |
| development | `flat_plaque` | `petg` | `hybrid_with_history` | `True` | 1395 | 11.45 | 5.1471 | 3 | TARGETED_SEARCH |
| development | `functional_bracket` | `pla` | `track6c` | `True` | 1900 | 8.2 | 2.2369 | 1 | ok |
| development | `functional_bracket` | `pla` | `apms_automatic` | `True` | 1900 | 8.2 | 6.2699 | 3 | SEARCH_SPACE_EXHAUSTED |
| development | `functional_bracket` | `pla` | `apms_standard` | `True` | 1900 | 8.2 | 15.0037 | 7 | SEARCH_SPACE_EXHAUSTED |
| development | `functional_bracket` | `pla` | `hybrid_no_history` | `True` | 1900 | 8.2 | 6.3128 | 3 | TARGETED_SEARCH |
| development | `functional_bracket` | `pla` | `hybrid_with_history` | `True` | 1900 | 8.2 | 6.2011 | 3 | TARGETED_SEARCH |
| development | `functional_bracket` | `petg` | `track6c` | `True` | 2898 | 8.08 | 2.3165 | 1 | ok |
| development | `functional_bracket` | `petg` | `apms_automatic` | `True` | 2898 | 8.08 | 6.2491 | 3 | SEARCH_SPACE_EXHAUSTED |
| development | `functional_bracket` | `petg` | `apms_standard` | `True` | 2898 | 8.08 | 15.2942 | 7 | SEARCH_SPACE_EXHAUSTED |
| development | `functional_bracket` | `petg` | `hybrid_no_history` | `True` | 2898 | 8.08 | 6.2397 | 3 | TARGETED_SEARCH |
| development | `functional_bracket` | `petg` | `hybrid_with_history` | `True` | 2898 | 8.08 | 6.2231 | 3 | TARGETED_SEARCH |
| development | `thin_wall_enclosure` | `pla` | `track6c` | `True` | 1198 | 15.63 | 1.8492 | 1 | ok |
| development | `thin_wall_enclosure` | `pla` | `apms_automatic` | `True` | 1198 | 15.63 | 5.2709 | 3 | SEARCH_SPACE_EXHAUSTED |
| development | `thin_wall_enclosure` | `pla` | `apms_standard` | `True` | 1198 | 15.63 | 12.315 | 7 | SEARCH_SPACE_EXHAUSTED |
| development | `thin_wall_enclosure` | `pla` | `hybrid_no_history` | `True` | 1198 | 15.63 | 5.469 | 3 | TARGETED_SEARCH |
| development | `thin_wall_enclosure` | `pla` | `hybrid_with_history` | `True` | 1198 | 15.63 | 5.3425 | 3 | TARGETED_SEARCH |
| development | `thin_wall_enclosure` | `petg` | `track6c` | `True` | 1964 | 15.4 | 1.8541 | 1 | ok |
| development | `thin_wall_enclosure` | `petg` | `apms_automatic` | `True` | 1964 | 15.4 | 5.2615 | 3 | SEARCH_SPACE_EXHAUSTED |
| development | `thin_wall_enclosure` | `petg` | `apms_standard` | `True` | 1964 | 15.4 | 12.3336 | 7 | SEARCH_SPACE_EXHAUSTED |
| development | `thin_wall_enclosure` | `petg` | `hybrid_no_history` | `True` | 1964 | 15.4 | 5.2825 | 3 | TARGETED_SEARCH |
| development | `thin_wall_enclosure` | `petg` | `hybrid_with_history` | `True` | 1964 | 15.4 | 5.2543 | 3 | TARGETED_SEARCH |
| development | `curved_cosmetic` | `pla` | `track6c` | `True` | 1689 | 8.98 | 3.2213 | 1 | ok |
| development | `curved_cosmetic` | `pla` | `apms_automatic` | `True` | 1689 | 8.98 | 13.5993 | 4 | SEARCH_SPACE_EXHAUSTED |
| development | `curved_cosmetic` | `pla` | `apms_standard` | `True` | 1689 | 8.98 | 22.7064 | 7 | SEARCH_SPACE_EXHAUSTED |
| development | `curved_cosmetic` | `pla` | `hybrid_no_history` | `True` | 1689 | 8.98 | 13.9099 | 4 | TARGETED_SEARCH |
| development | `curved_cosmetic` | `pla` | `hybrid_with_history` | `True` | 1689 | 8.98 | 13.7163 | 4 | TARGETED_SEARCH |
| development | `curved_cosmetic` | `petg` | `track6c` | `True` | 2292 | 8.85 | 3.4245 | 1 | ok |
| development | `curved_cosmetic` | `petg` | `apms_automatic` | `True` | 2292 | 8.85 | 14.1779 | 4 | SEARCH_SPACE_EXHAUSTED |
| development | `curved_cosmetic` | `petg` | `apms_standard` | `True` | 2292 | 8.85 | 24.3066 | 7 | SEARCH_SPACE_EXHAUSTED |
| development | `curved_cosmetic` | `petg` | `hybrid_no_history` | `True` | 2292 | 8.85 | 13.7731 | 4 | TARGETED_SEARCH |
| development | `curved_cosmetic` | `petg` | `hybrid_with_history` | `True` | 2292 | 8.85 | 13.8923 | 4 | TARGETED_SEARCH |
| development | `tall_narrow` | `pla` | `track6c` | `True` | 2764 | 8.48 | 3.2956 | 1 | ok |
| development | `tall_narrow` | `pla` | `apms_automatic` | `True` | 2764 | 8.48 | 13.0948 | 4 | FRONTIER_STAGNATION |
| development | `tall_narrow` | `pla` | `apms_standard` | `True` | 2764 | 8.48 | 23.069 | 7 | SEARCH_SPACE_EXHAUSTED |
| development | `tall_narrow` | `pla` | `hybrid_no_history` | `True` | 2764 | 8.48 | 15.9512 | 5 | TARGETED_SEARCH |
| development | `tall_narrow` | `pla` | `hybrid_with_history` | `True` | 2764 | 8.48 | 16.1682 | 5 | TARGETED_SEARCH |
| development | `tall_narrow` | `petg` | `track6c` | `True` | 5054 | 9.03 | 3.2412 | 1 | ok |
| development | `tall_narrow` | `petg` | `apms_automatic` | `True` | 5054 | 9.03 | 10.014 | 3 | SEARCH_SPACE_EXHAUSTED |
| development | `tall_narrow` | `petg` | `apms_standard` | `True` | 5054 | 9.03 | 20.1045 | 6 | SEARCH_SPACE_EXHAUSTED |
| development | `tall_narrow` | `petg` | `hybrid_no_history` | `True` | 5054 | 9.03 | 9.8359 | 3 | TARGETED_SEARCH |
| development | `tall_narrow` | `petg` | `hybrid_with_history` | `True` | 5054 | 9.03 | 9.8496 | 3 | TARGETED_SEARCH |
| development | `bridge` | `pla` | `track6c` | `True` | 1412 | 5.26 | 2.7394 | 1 | ok |
| development | `bridge` | `pla` | `apms_automatic` | `True` | 1412 | 5.26 | 5.2247 | 2 | SEARCH_SPACE_EXHAUSTED |
| development | `bridge` | `pla` | `apms_standard` | `True` | 1412 | 5.26 | 18.6259 | 7 | SEARCH_SPACE_EXHAUSTED |
| development | `bridge` | `pla` | `hybrid_no_history` | `True` | 1412 | 5.26 | 5.3394 | 2 | ADAPTIVE_SEARCH |
| development | `bridge` | `pla` | `hybrid_with_history` | `True` | 1412 | 5.26 | 5.2261 | 2 | ADAPTIVE_SEARCH |
| development | `bridge` | `petg` | `track6c` | `True` | 2171 | 5.19 | 2.6155 | 1 | ok |
| development | `bridge` | `petg` | `apms_automatic` | `True` | 2171 | 5.19 | 5.2825 | 2 | SEARCH_SPACE_EXHAUSTED |
| development | `bridge` | `petg` | `apms_standard` | `True` | 2171 | 5.19 | 16.1983 | 6 | SEARCH_SPACE_EXHAUSTED |
| development | `bridge` | `petg` | `hybrid_no_history` | `True` | 2171 | 5.19 | 5.3853 | 2 | ADAPTIVE_SEARCH |
| development | `bridge` | `petg` | `hybrid_with_history` | `True` | 2171 | 5.19 | 5.2559 | 2 | ADAPTIVE_SEARCH |
| development | `overhang` | `pla` | `track6c` | `True` | 1492 | 5.06 | 2.5228 | 1 | ok |
| development | `overhang` | `pla` | `apms_automatic` | `True` | 1492 | 5.06 | 9.4954 | 4 | FRONTIER_STAGNATION |
| development | `overhang` | `pla` | `apms_standard` | `True` | 1457 | 4.61 | 17.0322 | 7 | SEARCH_SPACE_EXHAUSTED |
| development | `overhang` | `pla` | `hybrid_no_history` | `True` | 1492 | 5.06 | 9.7457 | 4 | ADAPTIVE_SEARCH |
| development | `overhang` | `pla` | `hybrid_with_history` | `True` | 1492 | 5.06 | 9.6 | 4 | ADAPTIVE_SEARCH |
| development | `overhang` | `petg` | `track6c` | `True` | 1707 | 5.0 | 2.689 | 1 | ok |
| development | `overhang` | `petg` | `apms_automatic` | `True` | 1707 | 5.0 | 10.4151 | 4 | FRONTIER_STAGNATION |
| development | `overhang` | `petg` | `apms_standard` | `True` | 1672 | 4.54 | 16.3792 | 7 | SEARCH_SPACE_EXHAUSTED |
| development | `overhang` | `petg` | `hybrid_no_history` | `True` | 1707 | 5.0 | 9.7963 | 4 | ADAPTIVE_SEARCH |
| development | `overhang` | `petg` | `hybrid_with_history` | `True` | 1707 | 5.0 | 9.5912 | 4 | ADAPTIVE_SEARCH |
| development | `support_required` | `pla` | `track6c` | `True` | 1225 | 4.24 | 2.5452 | 1 | ok |
| development | `support_required` | `pla` | `apms_automatic` | `True` | 1225 | 4.24 | 4.9868 | 2 | SEARCH_SPACE_EXHAUSTED |
| development | `support_required` | `pla` | `apms_standard` | `True` | 1225 | 4.24 | 17.9174 | 7 | SEARCH_SPACE_EXHAUSTED |
| development | `support_required` | `pla` | `hybrid_no_history` | `True` | 1225 | 4.24 | 4.9704 | 2 | ADAPTIVE_SEARCH |
| development | `support_required` | `pla` | `hybrid_with_history` | `True` | 1225 | 4.24 | 4.9897 | 2 | ADAPTIVE_SEARCH |
| development | `support_required` | `petg` | `track6c` | `True` | 1884 | 4.18 | 2.5117 | 1 | ok |
| development | `support_required` | `petg` | `apms_automatic` | `True` | 1884 | 4.18 | 4.9682 | 2 | SEARCH_SPACE_EXHAUSTED |
| development | `support_required` | `petg` | `apms_standard` | `True` | 1884 | 4.18 | 15.5126 | 6 | SEARCH_SPACE_EXHAUSTED |
| development | `support_required` | `petg` | `hybrid_no_history` | `True` | 1884 | 4.18 | 4.9688 | 2 | ADAPTIVE_SEARCH |
| development | `support_required` | `petg` | `hybrid_with_history` | `True` | 1884 | 4.18 | 4.978 | 2 | ADAPTIVE_SEARCH |
| development | `support_free_corrected` | `pla` | `track6c` | `True` | 960 | 3.91 | 2.2088 | 1 | ok |
| development | `support_free_corrected` | `pla` | `apms_automatic` | `True` | 960 | 3.91 | 5.9882 | 3 | SEARCH_SPACE_EXHAUSTED |
| development | `support_free_corrected` | `pla` | `apms_standard` | `True` | 960 | 3.91 | 14.5245 | 7 | SEARCH_SPACE_EXHAUSTED |
| development | `support_free_corrected` | `pla` | `hybrid_no_history` | `True` | 960 | 3.91 | 6.046 | 3 | ADAPTIVE_SEARCH |
| development | `support_free_corrected` | `pla` | `hybrid_with_history` | `True` | 960 | 3.91 | 5.8392 | 3 | ADAPTIVE_SEARCH |
| development | `support_free_corrected` | `petg` | `track6c` | `True` | 1884 | 3.86 | 2.014 | 1 | ok |
| development | `support_free_corrected` | `petg` | `apms_automatic` | `True` | 1884 | 3.86 | 5.8908 | 3 | SEARCH_SPACE_EXHAUSTED |
| development | `support_free_corrected` | `petg` | `apms_standard` | `True` | 1884 | 3.86 | 12.6535 | 6 | SEARCH_SPACE_EXHAUSTED |
| development | `support_free_corrected` | `petg` | `hybrid_no_history` | `True` | 1884 | 3.86 | 5.8662 | 3 | ADAPTIVE_SEARCH |
| development | `support_free_corrected` | `petg` | `hybrid_with_history` | `True` | 1884 | 3.86 | 5.8662 | 3 | ADAPTIVE_SEARCH |
| development | `multi_part_assembly` | `pla` | `track6c` | `True` | 1310 | 8.02 | 2.0605 | 1 | ok |
| development | `multi_part_assembly` | `pla` | `apms_automatic` | `True` | 1221 | 7.98 | 6.1531 | 3 | SEARCH_SPACE_EXHAUSTED |
| development | `multi_part_assembly` | `pla` | `apms_standard` | `True` | 1221 | 7.98 | 13.8834 | 7 | SEARCH_SPACE_EXHAUSTED |
| development | `multi_part_assembly` | `pla` | `hybrid_no_history` | `True` | 1221 | 7.98 | 14.0752 | 3 | TARGETED_SEARCH |
| development | `multi_part_assembly` | `pla` | `hybrid_with_history` | `True` | 1221 | 7.98 | 6.3281 | 3 | TARGETED_SEARCH |
| development | `multi_part_assembly` | `petg` | `track6c` | `True` | 1331 | 7.91 | 2.2423 | 1 | ok |
| development | `multi_part_assembly` | `petg` | `apms_automatic` | `True` | 1241 | 7.86 | 5.9111 | 3 | SEARCH_SPACE_EXHAUSTED |
| development | `multi_part_assembly` | `petg` | `apms_standard` | `True` | 1241 | 7.86 | 13.4349 | 7 | SEARCH_SPACE_EXHAUSTED |
| development | `multi_part_assembly` | `petg` | `hybrid_no_history` | `True` | 1241 | 7.86 | 5.6211 | 3 | TARGETED_SEARCH |
| development | `multi_part_assembly` | `petg` | `hybrid_with_history` | `True` | 1241 | 7.86 | 5.4427 | 3 | TARGETED_SEARCH |
| development | `mixed_plate` | `pla` | `track6c` | `True` | 5475 | 34.94 | 2.8586 | 1 | ok |
| development | `mixed_plate` | `pla` | `apms_automatic` | `True` | 5475 | 34.94 | 7.8553 | 3 | SEARCH_SPACE_EXHAUSTED |
| development | `mixed_plate` | `pla` | `apms_standard` | `True` | 5475 | 34.94 | 19.1978 | 7 | SEARCH_SPACE_EXHAUSTED |
| development | `mixed_plate` | `pla` | `hybrid_no_history` | `True` | 5475 | 34.94 | 7.7964 | 3 | TARGETED_SEARCH |
| development | `mixed_plate` | `pla` | `hybrid_with_history` | `True` | 5475 | 34.94 | 7.8958 | 3 | TARGETED_SEARCH |
| development | `mixed_plate` | `petg` | `track6c` | `True` | 5745 | 34.42 | 2.8285 | 1 | ok |
| development | `mixed_plate` | `petg` | `apms_automatic` | `True` | 5743 | 34.42 | 7.8586 | 3 | SEARCH_SPACE_EXHAUSTED |
| development | `mixed_plate` | `petg` | `apms_standard` | `True` | 5743 | 34.42 | 19.1401 | 7 | SEARCH_SPACE_EXHAUSTED |
| development | `mixed_plate` | `petg` | `hybrid_no_history` | `True` | 5743 | 34.42 | 7.9247 | 3 | TARGETED_SEARCH |
| development | `mixed_plate` | `petg` | `hybrid_with_history` | `True` | 5743 | 34.42 | 7.9512 | 3 | TARGETED_SEARCH |
| development | `unsupported_island` | `pla` | `track6c` | `False` | - | - | 0.073 | 0 | floating_region |
| development | `unsupported_island` | `pla` | `apms_automatic` | `False` | - | - | 0.0825 | 0 | floating_region |
| development | `unsupported_island` | `pla` | `apms_standard` | `False` | - | - | 0.08 | 0 | floating_region |
| development | `unsupported_island` | `pla` | `hybrid_no_history` | `False` | - | - | 0.0662 | 0 | floating_region |
| development | `unsupported_island` | `pla` | `hybrid_with_history` | `False` | - | - | 0.0655 | 0 | floating_region |
| development | `unsupported_island` | `petg` | `track6c` | `False` | - | - | 0.0712 | 0 | floating_region |
| development | `unsupported_island` | `petg` | `apms_automatic` | `False` | - | - | 0.0819 | 0 | floating_region |
| development | `unsupported_island` | `petg` | `apms_standard` | `False` | - | - | 0.0896 | 0 | floating_region |
| development | `unsupported_island` | `petg` | `hybrid_no_history` | `False` | - | - | 0.0736 | 0 | floating_region |
| development | `unsupported_island` | `petg` | `hybrid_with_history` | `False` | - | - | 0.0705 | 0 | floating_region |
| development | `saturn_v_rocket_body` | `petg` | `track6c` | `True` | 7367 | 11.66 | 6.2986 | 1 | ok |
| development | `saturn_v_rocket_body` | `petg` | `apms_automatic` | `True` | 7205 | 11.4 | 28.7129 | 5 | FRONTIER_STAGNATION |
| development | `saturn_v_rocket_body` | `petg` | `apms_standard` | `True` | 7205 | 11.4 | 40.6001 | 7 | SEARCH_SPACE_EXHAUSTED |
| development | `saturn_v_rocket_body` | `petg` | `hybrid_no_history` | `True` | 7205 | 11.4 | 28.8535 | 5 | TARGETED_SEARCH |
| development | `saturn_v_rocket_body` | `petg` | `hybrid_with_history` | `True` | 7205 | 11.4 | 28.7319 | 5 | TARGETED_SEARCH |
| development | `original_f1_engine_cluster` | `petg` | `track6c` | `False` | - | - | 2.8977 | 0 | strict_support_free_geometry_blocker |
| development | `original_f1_engine_cluster` | `petg` | `apms_automatic` | `False` | - | - | 1.9363 | 0 | strict_support_free_geometry_blocker |
| development | `original_f1_engine_cluster` | `petg` | `apms_standard` | `False` | - | - | 1.9254 | 0 | strict_support_free_geometry_blocker |
| development | `original_f1_engine_cluster` | `petg` | `hybrid_no_history` | `False` | - | - | 1.8979 | 0 | strict_support_free_geometry_blocker |
| development | `original_f1_engine_cluster` | `petg` | `hybrid_with_history` | `False` | - | - | 1.9055 | 0 | strict_support_free_geometry_blocker |
| development | `corrected_f1_engine_cluster` | `petg` | `track6c` | `True` | 713 | 1.42 | 4.8861 | 1 | ok |
| development | `corrected_f1_engine_cluster` | `petg` | `apms_automatic` | `True` | 713 | 1.42 | 13.5466 | 4 | FRONTIER_STAGNATION |
| development | `corrected_f1_engine_cluster` | `petg` | `apms_standard` | `True` | 713 | 1.42 | 18.463 | 6 | SEARCH_SPACE_EXHAUSTED |
| development | `corrected_f1_engine_cluster` | `petg` | `hybrid_no_history` | `True` | 713 | 1.42 | 13.6076 | 4 | ADAPTIVE_SEARCH |
| development | `corrected_f1_engine_cluster` | `petg` | `hybrid_with_history` | `True` | 713 | 1.42 | 13.4759 | 4 | ADAPTIVE_SEARCH |
| development | `dragon` | `pla` | `track6c` | `True` | 33870 | 184.2 | 72.1845 | 1 | ok |
| development | `dragon` | `pla` | `apms_automatic` | `True` | 33869 | 184.2 | 158.0085 | 3 | TRIAL_BUDGET_EXHAUSTED |
| development | `dragon` | `pla` | `apms_standard` | `True` | 33870 | 184.2 | 313.5008 | 7 | SEARCH_SPACE_EXHAUSTED |
| development | `dragon` | `pla` | `hybrid_no_history` | `True` | 33869 | 184.2 | 157.4653 | 3 | TARGETED_SEARCH |
| development | `dragon` | `pla` | `hybrid_with_history` | `True` | 33870 | 184.2 | 150.7112 | 3 | TARGETED_SEARCH |
| held_out | `ho_vent_housing` | `pla` | `track6c` | `True` | 3687 | 21.61 | 2.8469 | 1 | ok |
| held_out | `ho_vent_housing` | `pla` | `apms_standard` | `True` | 3687 | 21.61 | 18.3563 | 7 | SEARCH_SPACE_EXHAUSTED |
| held_out | `ho_vent_housing` | `pla` | `hybrid_with_history` | `True` | 3687 | 21.61 | 7.8459 | 3 | TARGETED_SEARCH |
| held_out | `ho_helical_collar` | `pla` | `track6c` | `True` | 1097 | 5.89 | 2.9861 | 1 | ok |
| held_out | `ho_helical_collar` | `pla` | `apms_standard` | `True` | 1097 | 5.89 | 18.0345 | 7 | SEARCH_SPACE_EXHAUSTED |
| held_out | `ho_helical_collar` | `pla` | `hybrid_with_history` | `True` | 1097 | 5.89 | 7.2903 | 3 | TARGETED_SEARCH |
| held_out | `ho_ribbed_plate` | `pla` | `track6c` | `True` | 2083 | 14.82 | 2.3084 | 1 | ok |
| held_out | `ho_ribbed_plate` | `pla` | `apms_standard` | `True` | 2083 | 14.82 | 14.7999 | 7 | SEARCH_SPACE_EXHAUSTED |
| held_out | `ho_ribbed_plate` | `pla` | `hybrid_with_history` | `True` | 2083 | 14.82 | 6.0374 | 3 | TARGETED_SEARCH |
| held_out | `ho_curved_shell` | `pla` | `track6c` | `True` | 2526 | 11.68 | 4.4833 | 1 | ok |
| held_out | `ho_curved_shell` | `pla` | `apms_standard` | `True` | 2526 | 11.68 | 31.1209 | 7 | SEARCH_SPACE_EXHAUSTED |
| held_out | `ho_curved_shell` | `pla` | `hybrid_with_history` | `True` | 2526 | 11.68 | 14.3603 | 3 | ADAPTIVE_SEARCH |
| held_out | `ho_cable_organizer` | `pla` | `track6c` | `True` | 1871 | 10.47 | 2.3477 | 1 | ok |
| held_out | `ho_cable_organizer` | `pla` | `apms_standard` | `True` | 1792 | 10.34 | 15.7543 | 7 | SEARCH_SPACE_EXHAUSTED |
| held_out | `ho_cable_organizer` | `pla` | `hybrid_with_history` | `True` | 1792 | 10.34 | 6.8105 | 3 | TARGETED_SEARCH |
| held_out | `ho_detailed_miniature` | `pla` | `track6c` | `True` | 1378 | 6.11 | 2.912 | 1 | ok |
| held_out | `ho_detailed_miniature` | `pla` | `apms_standard` | `True` | 1378 | 6.11 | 18.8211 | 7 | SEARCH_SPACE_EXHAUSTED |
| held_out | `ho_detailed_miniature` | `pla` | `hybrid_with_history` | `True` | 1378 | 6.11 | 13.9216 | 5 | TARGETED_SEARCH |
| held_out | `ho_tall_container` | `pla` | `track6c` | `True` | 3567 | 18.7 | 3.7914 | 1 | ok |
| held_out | `ho_tall_container` | `pla` | `apms_standard` | `True` | 3567 | 18.7 | 26.9646 | 7 | SEARCH_SPACE_EXHAUSTED |
| held_out | `ho_tall_container` | `pla` | `hybrid_with_history` | `True` | 3567 | 18.7 | 10.619 | 3 | TARGETED_SEARCH |
| held_out | `ho_large_tray` | `pla` | `track6c` | `True` | 3061 | 24.47 | 2.2964 | 1 | ok |
| held_out | `ho_large_tray` | `pla` | `apms_standard` | `True` | 2939 | 24.2 | 15.7134 | 7 | SEARCH_SPACE_EXHAUSTED |
| held_out | `ho_large_tray` | `pla` | `hybrid_with_history` | `True` | 2939 | 24.2 | 6.7686 | 3 | TARGETED_SEARCH |
