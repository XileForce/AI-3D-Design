# Track 7D — Adaptive Hybrid Manufacturing, Experience-Based Optimization, and Production Readiness

**Starting Reference:** `49e84970e5b7a6c00bd6660b8d48cb0079fc41c0` (HEAD `5edf567`)  
**Workstation:** Windows 11, Bambu Studio `02.09.02.65`, Bambu Lab H2D (`0.4 mm` nozzle)  
**Algorithm:** `7d.ahm.1` (`engine="hybrid"`, `PRODUCTION_ENGINE = "track6c"` retained pending full gate pass)

---

## 1. Confirmed Track 7C Defects & Corrections Implemented

1. **Subprocess Invocation Instrumentation (`studio/slicer_telemetry.py`, `studio/slicer.py`, `studio/workstation.py`):**
   - Instrumented `subprocess.Popen` directly with `SlicerTelemetrySession`, distinguishing `REAL_SLICER_INVOCATION`, `REAL_SLICER_RETRY`, `CACHE_HIT`, `VERIFICATION_ONLY`, `MOCK_EVALUATION`, `PLANNING_ONLY`, and `GEOMETRY_REJECTION`.
2. **Canonical Metrics Reconciliation (`studio/optimizer/metrics.py`):**
   - Single source of truth reproducing Track 7C (`95,284s` / `94,716s` / `94,648s`; `125.79s` / `335.23s` / `679.85s`; `+358.56s` net benefit) and explaining the `7/9 (78%)` vs canonical `6/8 (75.0% count, 88.98% magnitude)` discrepancy, with `5s`, `10s`, `30s`, `1%`, `2%`, `5%` sensitivity analyses.
3. **Cache & Mock-to-Real Isolation (`studio/slicer.py`, `studio/optimizer/cache.py`):**
   - Separated physical `evaluation_key` from policy `decision_key`; enforced `live_slicer` check so mocked reports never enter real-slicer selection.
4. **Connected Historical Learning (`studio/optimizer/history.py`, `studio/optimizer/similarity.py`):**
   - Wired SQLite/JSONL history retrieval, purpose-aware geometry similarity, independent-geometry confidence, and constraint-checked warm starts into `run_adaptive_hybrid()`.
5. **Opportunity-Aware Stopping (`studio/optimizer/search.py`):**
   - Prevented `FRONTIER_STAGNATION` from halting while untested high/moderate-relevance parameter families remain in the queue.

---

## 2. Adaptive Hybrid Manufacturing (AHM) Architecture

- **Router (`studio/optimizer/router.py`):** Implements `BASELINE_ONLY`, `HISTORICAL_WARM_START`, `TARGETED_SEARCH`, `ADAPTIVE_SEARCH`, `EXTENDED_SEARCH`, and `MANUFACTURING_REVIEW`. Evaluates the baseline once and passes `pre_evaluated_baseline` into `run_apms()` without re-slicing.
- **Opportunity Assessment (`studio/optimizer/opportunity.py`):** Evaluates all 13 parameter families into `REQUIRED_INVESTIGATION`, `HIGH_VALUE`, `MODERATE_VALUE`, `LOW_VALUE`, `NEGLIGIBLE`, `UNKNOWN`, `LOCKED`, `INAPPLICABLE`, plus coupled interactions.
- **Batch Production Economics (`studio/optimizer/economics.py`, `studio/intent.py`):** Supports `print_quantity`, `requested_part_count`, `expected_production_quantity`, `expected_repeat_jobs`, `fill_plate`, `filament_cost_per_kg`, `preparation_urgency` (`immediate | balanced | background`), break-even quantities, and plate capacity.
- **Track 8 Readiness (`studio/physical_outcomes.py`):** Independent `PhysicalPrintOutcome` schema linking exact revisions/checksums without conflating `SLICE_VERIFIED` with physical print success.

---

## 3. Real Workstation Comparative Qualification (`reports/track7d_results.json`)

- **Total real Bambu Studio `02.09.02.65` invocations:** `525` (`2233.45s` wall clock)
- **Development (25 comparable verified pairs):**
  - `track6c`: `139.23s` prep / `91,224s` print
  - `apms_automatic`: `364.70s` prep / `90,735s` print
  - `apms_standard`: `736.67s` prep / `90,666s` print
  - `hybrid_with_history`: `358.85s` prep / `90,736s` print (`-51.3%` prep vs Standard, `+268.38s` net elapsed-time benefit vs Track 6C, `+4.85s` vs APMS Automatic)
- **Held-Out Independent Geometries (8 new procedural families):**
  - `100%` opportunity retention by magnitude (`1.0`), `+151.32s` net elapsed-time benefit vs Track 6C.
- **Mandatory Correctness Gates:** `10/10` passed (`0` violations).
