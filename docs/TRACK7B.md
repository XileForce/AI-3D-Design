# Track 7B — Windows Workstation Qualification & Real H2D Comparative Slicing

**Baseline:** `bb1740661f56bf1250b3a6dc62b63c32eb487866` (Track 7A.1)  
**Workstation:** Windows 11, Bambu Studio `02.09.02.65`, Bambu Lab H2D (`0.4 mm` nozzle)  
**Production Default:** `PRODUCTION_ENGINE = "track6c"` (kept unchanged pending user review of this report)

---

## Phase 7B.1 — Qualification Defect Fixes

All five defects identified in the Track 7A.1 review were fixed and covered by automated regression tests in [tests/test_track7b_qualification.py](file:///c:/Github/AI-3D-Design/tests/test_track7b_qualification.py):

1. **Canonical effort trial caps preserved (`studio/workstation.py`):**
   - `run_harness(..., budget: int | None = None)` and `--budget` now default to `None` so `effort_budget(effort_name)` preserves canonical caps (`track6c = 1`, `apms_quick = 3`, `apms_standard = 8`, `apms_exceptional = 18`). Every row records `max_trials`.
2. **End-to-end production planner & real geometry blockers (`studio/workstation.py`):**
   - Added `pipeline="production"` (default) alongside `pipeline="isolated"`. Production mode runs `plan_purpose_driven_manufacturing()` + `studio.assessment.assess()` to extract real geometry blockers (`floating_region`, `horizontal_lip`, `shallow_overhang`, etc.) and pass them into both Track 6C and APMS for PLA and Generic PETG.
   - Real `assess()` also uncovered that `_support_free_corrected()` in [studio/qualification/fixtures.py](file:///c:/Github/AI-3D-Design/studio/qualification/fixtures.py) previously had an inverted gusset prism leaving an unsupported lip; corrected to a 51-degree chamfered gusset supporting the full arm underside.
3. **Mock-to-real checkpoint contamination guard (`studio/workstation.py`):**
   - `.state.json` checkpoints and every result row now record `execution_kind` (`"mock"` vs `"real_bambu_studio"`), `slicer_version`, `apms_version`, `pipeline`, `budget_override`, `geometry_sha256`, `material`, and `profile_fingerprint`.
   - `--resume` invalidates mismatched checkpoints (`checkpoint_invalidated_reason`), and `REAL_SLICER_VERIFIED` requires every row to match `execution_kind == "real_bambu_studio"` and live `slicer_version`.
4. **Negative benchmark regret integrity (`studio/optimizer/track7a_bench.py`):**
   - Replaced `max(0.0, ... - optimum)` with `_compute_regret(..., REGRET_TOLERANCE = 1e-6)` which raises `ValueError("Benchmark integrity failure ...")` if regret is `< -1e-6`.
5. **Specific expected-failure verification (`studio/workstation.py`):**
   - `_classify_rejection_code()` distinguishes geometry/support-free rejections (`floating_region`, `strict_support_free_geometry_blocker`, `strict_support_free_violation`) from `slicer_exception`, `missing_profile`, and `executable_error`.
   - `_check_expected_outcomes()` rejects unrelated exceptions on `unsupported_island` and `original_f1_engine_cluster`.

---

## Phase 7B.2 — H2D Profile & Process Verification

- **Discovered executable:** `C:\Program Files\Bambu Studio\bambu-studio.exe` (`02.09.02.65`).
- **PLA resolved chain:** `['fdm_filament_common.json', 'fdm_filament_pla.json', 'Bambu PLA Basic @base.json', 'Bambu PLA Basic @BBL H2D.json']`.
- **PETG resolved chain:** `['fdm_filament_common.json', 'fdm_filament_pet.json', 'Generic PETG @base.json', 'Generic PETG @BBL H2D.json']`.
- Every verified slice confirmed `verify_applied_settings(ok=True, missing=[], mismatches=[])` and parsed G-code via `inspect_gcode_toolpaths()`.

---

## Phase 7B.3 — Real Comparative PLA & Generic PETG Slicing (`reports/track7b_smoke_pla_petg.json`)

Executed with `mode="smoke"`, `pipeline="production"`, `materials=("pla", "petg")`, `budget=None` (canonical caps `1 / 3 / 8`).  
Result: **`REAL_SLICER_VERIFIED`** (`exit_code: 0`, 30/30 runs matched expected outcomes, `print_job_started: false`).

| Fixture | Material | Arm (Cap) | Verified | Time (s) | Mass (g) | Support Segs | Cold Wall (s) | Warm Wall (s) | New Trials / Stop |
|---|---|---|---:|---:|---:|---:|---:|---:|---|
| `flat_plaque` | `pla` | `track6c` (1) | `True` | 1456 | 11.68 | 0 | 11.34 | 1.02 | - |
| `flat_plaque` | `pla` | `apms_quick` (3) | `True` | 1456 | 11.68 | 0 | 12.75 | - | 3 / `trial_budget_exhausted` |
| `flat_plaque` | `pla` | `apms_standard` (8) | `True` | **1379** (-5.3%) | **11.62** (-0.5%) | 0 | 17.57 | - | 7 / `search_complete` |
| `flat_plaque` | `petg` | `track6c` (1) | `True` | 1465 | 11.42 | 0 | 5.27 | 1.04 | - |
| `flat_plaque` | `petg` | `apms_quick` (3) | `True` | 1465 | 11.42 | 0 | 12.88 | - | 3 / `trial_budget_exhausted` |
| `flat_plaque` | `petg` | `apms_standard` (8) | `True` | **1398** (-4.6%) | **11.36** (-0.5%) | 0 | 16.98 | - | 7 / `search_complete` |
| `functional_bracket` | `pla` | `track6c` / `quick` / `std` | `True` | 1900 | 8.20 | 0 | 6.66 / 19.65 / 25.22 | 1.03 (`track6c`) | 3 / 7 (`search_complete`) |
| `functional_bracket` | `petg` | `track6c` / `quick` / `std` | `True` | 3034 | 8.02 | 0 | 7.52 / 20.90 / 24.18 | 1.02 (`track6c`) | 3 / 7 (`search_complete`) |
| `bridge` | `pla` | `track6c` / `quick` / `std` | `True` | 1412 | 5.26 | 8008 | 6.61 / 19.04 / 24.84 | 1.00 (`track6c`) | 3 / 7 (`search_complete`) |
| `bridge` | `petg` | `track6c` / `quick` / `std` | `True` | 2477 | 5.15 | 8008 | 7.26 / 19.02 / 21.49 | 1.03 (`track6c`) | 3 / 6 (`search_complete`) |
| `support_free_corrected` | `pla` | `track6c` / `quick` / `std` | `True` | 960 | 3.91 | 0 | 5.11 / 13.08 / 18.87 | 1.01 (`track6c`) | 3 / 7 (`search_complete`) |
| `support_free_corrected` | `petg` | `track6c` / `quick` / `std` | `True` | 2077 | 3.83 | 0 | 5.30 / 14.37 / 16.06 | 1.02 (`track6c`) | 3 / 6 (`search_complete`) |
| `unsupported_island` | `pla` & `petg` | `track6c` / `quick` / `std` | `False` | - | - | - | 0.01–0.10 | - | Rejected: `floating_region` |

---

## Phase 7B.4 — Real Workstation Models, `apms_exceptional` (Cap 18) & `isolated` Contrast (`reports/track7b_local_and_exceptional.json`)

Result: **`all_expected_ok: True`** (`02.09.02.65`, `print_job_started: false`).

| Model / Fixture | Material (Pipeline) | Arm (Cap) | Verified | Time (s) | Mass (g) | Support Segs | Wall (s) | New Trials / Note |
|---|---|---|---:|---:|---:|---:|---:|---|
| `saturn_v_rocket_body` | `petg` (`production`) | `track6c` (1) | `True` | 7483 | 11.57 | 0 | 10.39 | - |
| `saturn_v_rocket_body` | `petg` (`production`) | `apms_quick` (3) | `True` | 7483 | 11.57 | 0 | 19.34 | 3 trials |
| `saturn_v_rocket_body` | `petg` (`production`) | `apms_standard` (8) | `True` | **7320** (-2.2%) | **11.31** (-2.2%) | 0 | 24.81 | 7 trials |
| `original_f1_engine_cluster` | `petg` (`production`) | `track6c` / `quick` / `std` | `False` | - | - | - | 0.002–0.94 | Rejected: `strict_support_free_geometry_blocker` |
| `corrected_f1_engine_cluster` | `petg` (`production`) | `track6c` (1) | `True` | 758 | 1.41 | 0 | 5.96 | - |
| `corrected_f1_engine_cluster` | `petg` (`production`) | `apms_quick` / `std` / `exceptional` (3/8/18) | `True` | 758 | 1.41 | 0 | 8.84 / 10.40 / 6.39 | 3 / 6 / 5 trials (no further gain) |
| `dragon` | `pla` (`production`) | `track6c` (1) | `True` | 33869 | 184.20 | 17968 | 47.42 | - |
| `dragon` | `pla` (`production`) | `apms_quick` (3) | `True` | 33868 | 184.20 | 17968 | 125.85 | 3 trials (-1 s for +78.4 s wall) |
| `dragon` | `pla` (`production`) | `apms_standard` (8) | `True` | 33868 | 184.20 | 17968 | 123.25 | 7 trials (-1 s for +75.8 s wall) |
| `functional_bracket` | `pla` (`production`) | `track6c` (1) vs `apms_exceptional` (18) | `True` | 1900 vs 1900 | 8.20 vs 8.20 | 0 | 3.83 vs 13.55 | 5 trials (warm-cached) |
| `flat_plaque` | `pla` (`isolated`) | `track6c` (1) vs `apms_standard` (8) | `True` | 1117 vs 1117 | 12.62 vs 12.62 | 0 | 3.23 vs 13.81 | 7 trials (isolated 4-wall baseline already optimal) |

---

## Phase 7B.5 — Optimization Quality vs Computational Overhead

- **Where APMS Standard helped:** On `flat_plaque` (PLA `-5.3%` time / `-0.5%` mass; PETG `-4.6%` time / `-0.5%` mass) and `saturn_v_rocket_body` (PETG `-2.2%` / `-163 s` time and `-2.2%` / `-0.26 g` mass), `apms_standard` found faster/lighter verified configurations for an extra `~6–14 s` of slicing time.
- **Where Track 6C already matched APMS:** On `functional_bracket`, `bridge`, `support_free_corrected`, and `corrected_f1_engine_cluster`, `track6c` matched APMS's time and mass in **1 slice (~3.8–7.5 s)** vs APMS's **3–7 trials (~8.8–25.2 s)**, and warm-cache Track 6C slices completed in **~1.00–1.04 s**.
- **Where APMS overhead was high for negligible return:** On `dragon` (`184.2 g`, ~9.4 h print), `apms_quick` and `apms_standard` spent **`+75.8 s` to `+78.4 s`** of extra workstation wall-clock time (`123.3–125.9 s` vs `47.4 s`) to save **1 second** (`33868 s` vs `33869 s`).

---

## Phase 7B.6 — Promotion Decision & Remaining Requirements

- **Recommendation:** Keep `PRODUCTION_ENGINE = "track6c"` as the default for now, while keeping APMS available as an opt-in (`--engine apms` / WebViewer engine selector).
- **Rationale:** Track 6C (`plan_purpose_driven_manufacturing` + `assess`) already hits the optimal or near-optimal configuration on 5 of 7 verified geometries at 2–4x lower wall-clock cost, while APMS Standard shows modest 2–5% print-time improvements on some geometries (`flat_plaque`, `saturn_v_rocket_body`) but incurs significant wall-clock overhead on heavy organic meshes (`dragon`). APMS candidate diversity should be expanded only if broader Pareto gains are needed, and **physical print validation** (`PHYSICAL_VALIDATION_REQUIRED`) remains required before claiming physical strength, fit, or surface improvements.
