# Track 8C.1 Evidence Corrections

Original Track 8C reports (`reports/track8c_*.json`) are preserved unchanged for historical review. This document records which prior acceptance claims are superseded because they lacked independent receipt provenance.

| Source | Prior Claim | Classification | Remediation |
| --- | --- | --- | --- |
| `benchmarks/track8c/generate_reports.py` | `live_start_stop_verified: True` | Unsupported (hardcoded) | Re-executed via `LIVE_TELEMETRY` receipt in Track 8C.1 |
| `benchmarks/track8c/generate_reports.py` | `production_pipeline_executed: True` | Unsupported (hardcoded) | Re-executed via `LOCAL_MODEL_INFERENCE` receipt |
| `benchmarks/track8c/generate_reports.py` | `structured_schema_validated: True` | Unsupported (hardcoded) | Verified directly from persisted schema check |
| `benchmarks/track8c/generate_reports.py` | `sample_live_assessment: INSUFFICIENT_EVIDENCE` | Hardcoded literal | Read directly from inspection storage |
| `benchmarks/track8c/generate_reports.py` | `concurrent_retry_test_passed: True` | Unsupported (hardcoded) | Live HTTP 4-thread retry asserting all 4 succeeded |
| `benchmarks/track8c/run_benchmark.py` | Optimizer comparison using pool slices / constant 5s cost | Exploratory only | Replaced with real generators, Hybrid, cost ledger, 6,000 fresh confirmation instances |
| `benchmarks/track8c/audit_acceptance.py` | Unconditional PASS flags | Invalid evidence | Replaced with `benchmarks/track8c1/independent_audit.py` and 15/15 negative mutation suite |
