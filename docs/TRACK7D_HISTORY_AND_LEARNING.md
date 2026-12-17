# Track 7D — Historical Manufacturing Intelligence & Experience-Based Learning

## 1. Track 7C Audit Findings

In Track 7C, `studio/optimizer/history.py` existed with `sanitize_history_record()`, `append_history_record()`, `load_history_records()`, and `query_compatible_history()`, but **zero** production paths (`studio/optimizer/engine.py`, `studio/manufacturing.py`, `studio/workstation.py`) called `load_history_records()` or `append_history_record()`. History was disconnected from production decisions.

## 2. Track 7D Architecture (`studio/optimizer/history.py` + `studio/optimizer/similarity.py`)

### 2.1 Storage & Contamination Prevention
- **SQLite + JSONL support:** `optimization_history.sqlite` (WAL mode, indexed by `(provenance, material, nozzle_mm, objective)`) for atomic concurrent updates and fast indexed queries, with JSONL backward compatibility.
- **Strict Provenance Streams:** `user_production`, `synthetic_benchmark`, `mock_evaluation`, `development_experiment`, `held_out_qualification`, and `physical_outcome` are stored and queried separately. Benchmark, mock, and held-out runs never contaminate `user_production` history.
- **Chronological & Leave-One-Family-Out Guards:** `exclude_fixture_ids`, `exclude_geometry_shas`, and `max_timestamp` prevent future or held-out leakage.

### 2.2 Interpretable Geometry + Purpose Similarity (`similarity.py`)
Similarity is computed over normalized dimension ratios, log-scale bounding dimensions, surface-to-volume ratio, curvature %, overhang severity ratio, contiguous top-surface coverage, thin-wall/thin-Z flags, component count, and **manufacturing purpose family** (`mechanical`, `organic_artistic`, `general`). A purpose-mismatch penalty (`+0.45` distance) prevents a large organic sculpture from matching a mechanically precise enclosure solely on bounding-box size.

### 2.3 Compatibility Filtering, Warm Starts & Confidence
- **Exact Slice Reuse vs. Comparable Guidance:** Exact slice reuse requires matching `artifact_sha256`, `settings_fingerprint`, `sliced_3mf_sha256`, `live_slicer`, and `slicer_version`. Comparable guidance never bypasses Level 4 Bambu Studio verification.
- **Independent-Geometry Confidence:** Records are grouped by `geometry_sha256` / `fixture_id` so 10 trials on one object count as 1 independent geometry. Confidence scales with independent geometry count, max similarity, and positive-effect consistency, dropping to `0.0` when there are zero positive demonstrations or high failure rates (`misleading_risk`).
- **Recompiled Warm Starts:** Winning parameter deltas from compatible historical neighbors are recompiled against the current object's `baseline` and checked by `pre_slice_constraints()` before entering `HISTORICAL_WARM_START`.

## 3. Verification
- `tests/test_track7d.py::test_genuine_historical_learning_vs_control_and_incompatibility`: Demonstrates starting from an empty SQLite history, optimizing 2 related objects, persisting verified results, and retrieving warm-start candidates on a 3rd unseen object—improving routing and trial efficiency vs a history-disabled control while ignoring incompatible PETG records.
- `tests/test_track7d.py::test_misleading_history_reduces_confidence` and `test_similarity_prevents_organic_matching_mechanical_enclosure`: Verify robustness against misleading and cross-domain records.
