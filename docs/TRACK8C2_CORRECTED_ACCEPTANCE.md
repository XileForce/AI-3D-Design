# Track 8C.2 Corrected Track 8C.1 Acceptance

This document is generated from the immutable Track 8C.1 registry and reports by `benchmarks/track8c2/reaudit_track8c1.py`. Corrected verdicts are not editorial overrides: they are the output of the current independent contract evaluator. The original registry and `reports/track8c1_*.json` files are not modified.

Registry SHA-256: `1ed3b29d33ff7550814a73cc012931af4965c181bfa6cec081270a6318cb1e78`
Baseline hash match: `True`

## A-Z original vs corrected verdicts

| Gate | Capability | Original | Corrected | Changed |
| --- | --- | --- | --- | --- |
| A | `evidence_integrity` | PASS | INVALID_EVIDENCE | True |
| B | `evidence_provenance` | PASS | INVALID_EVIDENCE | True |
| C | `negative_acceptance` | PASS | INVALID_EVIDENCE | True |
| D | `observer_lifecycle` | PASS | INVALID_EVIDENCE | True |
| E | `live_camera` | PASS_WITH_LIMITATIONS | INVALID_EVIDENCE | True |
| F | `inspection_queue_durability` | PASS | INVALID_EVIDENCE | True |
| G | `gaming_deferral` | PASS | INVALID_EVIDENCE | True |
| H | `vision_inference` | PASS_WITH_LIMITATIONS | INVALID_EVIDENCE | True |
| I | `http_physical_feedback` | PASS | INVALID_EVIDENCE | True |
| J | `browser_workflow` | PASS | INVALID_EVIDENCE | True |
| K | `optimizer_generators` | PASS | INVALID_EVIDENCE | True |
| L | `optimizer_hybrid_reference` | PASS | INVALID_EVIDENCE | True |
| M | `optimizer_matched_trials` | PASS | INVALID_EVIDENCE | True |
| N | `optimizer_matched_expense` | PASS | INVALID_EVIDENCE | True |
| O | `optimizer_quantity` | PASS | INVALID_EVIDENCE | True |
| P | `optimizer_confirmation_6000` | PASS | INVALID_EVIDENCE | True |
| Q | `historical_7d3_qualification` | PASS_WITH_LIMITATIONS | INVALID_EVIDENCE | True |
| R | `real_slicing_pairwise` | PASS_WITH_LIMITATIONS | INVALID_EVIDENCE | True |
| S | `effective_settings_verification` | PASS | INVALID_EVIDENCE | True |
| T | `contoured_handle_regression` | PASS_WITH_LIMITATIONS | INVALID_EVIDENCE | True |
| U | `f1_typed_rejection` | PASS | INCOMPATIBLE_EVIDENCE | True |
| V | `bed_arrangement` | PASS_WITH_LIMITATIONS | INVALID_EVIDENCE | True |
| W | `advanced_settings` | PASS | INVALID_EVIDENCE | True |
| X | `physical_experience_isolation` | PASS | INVALID_EVIDENCE | True |
| Y | `production_safety_defaults` | PASS | INVALID_EVIDENCE | True |
| Z | `real_physical_print_lifecycle` | PENDING_REAL_PHYSICAL_PRINT | PENDING_REAL_PHYSICAL_PRINT | False |

## 13.1 Evidence-integrity and provenance correction

Gates A-C relied on schema-v1 receipts whose observations summarized the desired outcome but omitted the stronger independent fields now required by the v2 contracts. Their historical observations remain useful audit facts, but they do not establish the current evidence-integrity, lineage, or mandatory-mutation gates.

## 13.2 Observer, camera, queue, and deferral correction

Gates D-G are not promoted from v1 observations. Missing worker identity, chronology, exact queue accounting, occurrence identity, artifact verification, and live/non-synthetic fields must be re-executed and independently observed rather than inferred from terse success booleans.

## 13.3 Vision operational evidence boundary

- `qwen3-vl:4b-instruct`: cold `25.859` s, warm `8.154` s, assessment `INSUFFICIENT_EVIDENCE`.
- `qwen3-vl:8b-instruct`: cold `18.448` s, warm `15.164` s, assessment `INSUFFICIENT_EVIDENCE`.
- `qwen3.5:9b`: cold `15.847` s, warm `4.077` s, assessment `INSUFFICIENT_EVIDENCE`.

These are preserved as real local single-frame inference measurements. They do not establish autonomous observer inspection, temporal inspection, or calibrated defect detection because the historical evidence used one frame and produced `INSUFFICIENT_EVIDENCE` assessments.

## 13.4 Real-slicing population reconstruction

- Smoke rows reconstructed: `5`
- Unique STL probes: `2`
- Verified outputs: `5`
- Missing estimated print durations: `5`
- Missing filament measurements: `5`
- Expected-case gap: `41`

Five successful smoke slices are genuine findings, but they cannot satisfy the full manufacturing population and their null durations/materials are never silently converted to zero.

## 13.5 Contoured-handle regression correction

- `Bambu PLA Basic`: baseline verified `True`, alternative verified `False`.
- `Generic PETG`: baseline verified `True`, alternative verified `False`.
- `Bambu PETG HF`: baseline verified `False`, alternative verified `False`.

Alternatives verified: `0/3`. The complete terminal population contradicts the broad `NEVER_GENERATED` interpretation: baseline PLA/PETG sliced, alternatives failed, and PETG HF was unavailable for both branches.

## 13.6 Optimizer confirmation, expense, and protocol correction

- Reported synthetic outcome vectors: `6000` over `30` fixed pool/geometry families.
- Raw outcome vectors committed: `False`; independent statistical reconstruction validity: `INVALID` / `INVALID`.
- Hybrid prefix shortcut present: `True`.
- Future-cost stopping source detected: `True`.
- Post-hoc protocol write detected: `True`.

The confirmation therefore remains a synthetic internal experiment, not an independently valid manufacturing qualification. The protocol artifact was written after execution rather than demonstrably frozen before it.

## 13.7 Historical Track 7D.3 qualification correction

The isolated worktree and hashes were verified, but `43` historical jobs remained unexecuted. Worktree integrity is not completion of the outstanding manufacturing population.

## 13.8 Browser, feedback, arrangement, and advanced-settings evidence

The browser workflow, HTTP physical feedback, bed-arrangement smoke slices, and advanced-settings audit are preserved as narrow findings. They do not overcome missing v2 execution evidence, full population coverage, artifact verification, or cross-field consistency requirements in their corresponding gates.

## 13.9 Physical-print status and recovery requirements

Gate Z remains `PENDING_REAL_PHYSICAL_PRINT`. No new physical print was initiated during Track 8C.1, and synthetic, replay, slicer-only, or smoke evidence cannot substitute for a complete physical lifecycle. Recovery requires re-executing incomplete capabilities with complete schema-v2 typed evidence, exact populations, compatible source/protocol identity, disk-verifiable artifacts, and an actual physical print only when deliberately performed.
