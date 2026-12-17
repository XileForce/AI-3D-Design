# Track 7E independent release audit

The auditor is `benchmarks/track7e/independent_audit.py`. It reads raw JSON and does not import `studio.optimizer.metrics`, `qualification`, `router`, or `search`.

Fresh release membership is `section == "release"` and `evidence_origin == "fresh_bambu_studio"`. That is 12 verified rows for each of the five engines. Repaired fixtures in the same file stay in `REPAIRED_FIXTURE` and are not in the promotion denominator.

Continuous comparisons use an absolute tolerance of `1e-6` or a relative tolerance of `1e-6`. Population membership, engine identity, and failure counts are exact. The six published promotion metrics disagree with the fresh reconstruction. That disagreement blocks promotion.

The published heavy-object overhead `-0.2255` is flagged as a hardcoded historical measurement. It is not derived from the fresh rows.

Corruption checks in `tests/test_track7e_acceptance.py` cover a duplicate record, a relabeled engine, a dropped baseline pair, a rewritten print time, and a changed population fingerprint.
