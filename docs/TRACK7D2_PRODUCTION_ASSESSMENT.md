# Track 7D.2 — Production Engine Assessment & Qualification Decision

## 1. Qualification Scope

- **Bambu Studio version:** `02.09.02.65` (real local Windows execution, zero mocked real-slicer claims)
- **Total real Bambu Studio subprocess launches:** `632`
- **Populations evaluated:**
  - Core development & diagnostic regressions (PLA + Generic PETG + `decorative_relief_panel` ironing states + `overhang` + `unsupported_island`)
  - Real local project assets (`original_dragon`, `saturn_v_rocket_body`, `original_f1_engine_cluster`, `corrected_f1_engine_cluster`)
  - Real `pla_aero` (`Bambu PLA Aero @BBL H2D.json`) verification on `ho_curved_aero_fairing`
  - 8 genuinely new independent held-out geometry families (PLA + Generic PETG, 16 pairs, 12 verified printable pairs across 6 printable families) across all 6 engines (`track6c`, `apms_automatic`, `apms_standard`, `hybrid_7d1_ref`, `hybrid_no_history`, `hybrid_with_history`)
  - 7 real cache qualification experiments & 5 batch-quantity runs (`1, 5, 10, 25, 100`)
  - 20/20 end-to-end fault injections upstream of `collect_project_evidence` + clean positive control

## 2. Held-Out 8-Family (12 Verified PLA/PETG Pairs) Engine Comparison

| Engine | Verified | Median Prep (s) | Total Prep (s) | Total Print (s) | Filament (g) | Launches |
|---|---:|---:|---:|---:|---:|---:|
| `track6c` | 12 | 4.558 | 52.069 | 36,469.0 | 226.21 | 16 |
| `apms_automatic` | 12 | 16.197 | 182.862 | 35,717.0 | 225.19 | 68 |
| `apms_standard` | 12 | 19.400 | 234.629 | 35,718.0 | 225.19 | 84 |
| `hybrid_7d1_ref` (no contract) | 12 | 10.794 | 110.060 | 33,805.0* | 225.31 | 38 |
| `hybrid_no_history` (`7d2.ahm.1`) | 12 | 10.886 | 110.170 | 35,719.0 | 225.19 | 38 |
| `hybrid_with_history` (`7d2.ahm.1`) | 12 | 10.429 | 109.690 | 35,714.0 | 225.18 | 38 |

*\*`hybrid_7d1_ref` achieved 33,805s ONLY by silently dropping ironing on `ho_decorative_nameplate_stepped` (6,014 -> 0 segments) and `ho_recessed_instrument_bezel` (3,061 -> 0 segments) — classified as unverified finish trade-offs, NOT contract-preserving savings.*

## 3. Preregistered Performance Targets (`hybrid_no_history`)

| Target | Observed | Preregistered Threshold | Result |
|---|---:|---:|---|
| Median preparation reduction vs APMS Automatic | **32.79%** | >= 25% | **PASS** |
| Aggregate preparation reduction vs APMS Standard | **53.05%** | >= 50% | **PASS** |
| Unnecessary search reduction vs APMS Automatic | **44.12%** (38 vs 68 launches) | >= 50% | **FAIL** |
| Heavy low-opportunity original dragon overhead vs Track 6C | **-22.55%** (80.61s vs 104.08s) | <= 25% | **PASS** |
| Aggregate net elapsed benefit vs Track 6C | **+691.90s** | > 0 | **PASS** |
| Aggregate net elapsed benefit vs APMS Automatic | **+70.69s** | > 0 | **PASS** |

Paired grouped bootstrap 95% CIs across the 6 verified independent held-out families:
- `hybrid_no_history` vs `track6c` net benefit: **+57.66s/family** (95% CI: `[-4.86s, +141.59s]`)
- `hybrid_no_history` vs `apms_automatic` net benefit: **+5.89s/family** (95% CI: `[+2.26s, +10.54s]`)
- `hybrid_with_history` vs `hybrid_no_history` print delta: **+0.42s/family** (95% CI: `[0.00s, +1.08s]`, `0/16` held-out runs selected a history candidate)

## 4. Production Decision: Option A — Retain Track 6C

`PRODUCTION_ENGINE = "track6c"` is retained as the safe production default:
1. `unnecessary_search_reduction_vs_apms_auto_pct` reached `44.12%`, falling 5.88 percentage points short of the preregistered `>= 50%` threshold (which is NOT relaxed post-hoc).
2. During the qualification run, `unauthorized_calibration_changes` reported `UNKNOWN` (`0` violations) on PETG runs because `MATERIAL_FILAMENT_MAP["petg"]` referenced uninstalled `Bambu PETG HF @BBL H2D.json` instead of installed `Generic PETG @BBL H2D.json` (subsequently corrected in code, not assumed away in the frozen report).
3. Active historical influence did not demonstrate statistically meaningful contract-preserving savings on unseen held-out families (`+0.42s/family`, `0/16` history selections) once silent ironing removal was blocked, and remains experimental.
4. Physical print quality, surface finish equivalence, and PLA Aero foaming density require Track 8 physical print validation.

## 5. Rollback & Opt-In

- Default production behavior requires no action (`PRODUCTION_ENGINE = "track6c"`).
- Users may opt into Hybrid (`7d2.ahm.1`) via `--engine hybrid` or `AI3D_MANUFACTURING_ENGINE=hybrid`, and immediately revert via `--engine track6c` or `AI3D_MANUFACTURING_ENGINE=track6c`.
