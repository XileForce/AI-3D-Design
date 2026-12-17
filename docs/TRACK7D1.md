# Track 7D.1 — Qualification integrity and routing correction

Track 7D.1 corrects the measurement, history, and routing defects found in Track 7D. It does not add another optimizer. The production engine remains Track 6C.

## What changed

- Qualification gates in `studio/optimizer/qualification.py` read evidence and return `PASS`, `FAIL`, `UNKNOWN`, or `NOT_APPLICABLE`. A missing or empty mandatory population cannot pass.
- Preparation comparisons name the reference engine. The Track 7D Standard comparison no longer uses Track 6C as that reference. See `preparation_reduction` in `studio/optimizer/metrics.py`.
- History retrieval uses the provenance of the stream being read. Track 7D wrote `development_experiment` records and queried `user_production`, so every history-enabled benchmark saw zero rows.
- The router estimates expected printing savings minus the cost of the extra slices (`studio/optimizer/value.py`). A configurable setting is not treated as a reason to slice. `BASELINE_ONLY` is selected when that net benefit is not positive.
- Search expands into neighborhood and interaction candidates when the diverse list is finished, including when the diverse allocation was larger than the list.

## How to run it

```powershell
.\.venv\Scripts\python.exe benchmarks\track7d1\run_track7d1_bench.py
```

The fresh evidence is in `reports/track7d1_results.json`. The decision is in `reports/track7d1_promotion_decision.json`.

## Engines

`track6c`, `apms`, and `hybrid` (`7d1.ahm.1`) remain selectable. Hybrid is opt-in:

```powershell
$env:AI3D_MANUFACTURING_ENGINE = "hybrid"
```

or `--engine hybrid`. Clearing the variable, or setting it to `track6c`, restores the production path without regenerating geometry.

## Evidence labels

Fresh workstation slices in this track are `REAL_SLICER_VERIFIED` for the settings and toolpaths that Bambu Studio produced. They are not physical-print results. Synthetic router tests are `UNIT_VERIFIED`. Replay of a requested candidate is `REPLAY_VERIFIED` only for that requested row.
