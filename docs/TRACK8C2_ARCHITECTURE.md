# Track 8C.2 evidence trust architecture

Track 8C.2 separates execution, observation, evidence storage, reconstruction, acceptance, and reporting. The design goal is that a successful-looking summary can never promote itself: acceptance must be recomputed from typed evidence and independently reconstructed populations.

## Six layers

### 1. Execution layer

Producers perform real work or explicit test work and emit execution receipts. Every receipt declares an execution class such as `UNIT_TEST`, `INTEGRATION_TEST`, `SYNTHETIC`, `REPLAY`, `LIVE_TELEMETRY`, `LIVE_CAMERA`, `LOCAL_MODEL_INFERENCE`, `REAL_SLICER`, or `PHYSICAL_MANUFACTURING`. A weaker class never satisfies a stronger contract.

### 2. Observation layer

Observation systems capture typed facts: observer lifecycle events, camera frames, queue transitions, browser workflow artifacts, slicer subprocess telemetry, optimizer traces, and physical-experience records. Observations are data, not verdicts. A boolean such as `verified=True` is insufficient unless its type, provenance, execution identity, and reconstruction requirements are satisfied.

### 3. Evidence layer

`studio/evidence/schema.py` defines schema v2 while preserving strict v1 compatibility. Schema v2 requires producer identity, campaign/capability identity, execution kind, revision and source fingerprints, configuration/input/environment/backend fingerprints, timezone-aware chronology, execution status, typed observations, artifact references, parent lineage, limitations, and failure details.

Validation is strict:

- booleans are not integers;
- integers are not booleans;
- bytes are not strings;
- null is not zero;
- NaN and infinity are not measurements;
- missing observations are not defaulted into success;
- malformed JSON-compatible values are rejected.

Receipts are immutable JSONL records. Artifact digests must be recomputed from disk at the applicable verification level. Private/local artifacts may produce an explicit limitation in sanitized review; they are not silently treated as available evidence.

### 4. Reconstruction layer

`studio/evidence/reconstruction.py` independently reconstructs populations and metrics rather than trusting producer aggregates:

- logical-job population reconciliation, including retries, failed jobs, unavailable jobs, and unaccounted rows;
- slicer aggregation and equal engine case coverage, without converting null durations or material measurements into zero;
- optimizer evaluation/expense ledgers, causal availability, stopping decisions, future-cost leakage, eligible selection, and budget overruns;
- canonical regret decomposition;
- distributions, paired differences, bootstrap counts, and metric mismatches.

A correct mean over the wrong or incomplete population is not qualification evidence.

### 5. Acceptance layer

`studio/evidence/validators.py` evaluates versioned capability contracts. It combines strict schema validation, execution-class compatibility, source and campaign compatibility, artifact checks, duplicate handling, field predicates, cross-field rules, population requirements, and allowlisted limitations.

The ten statuses are explicit: `PASS`, `PASS_WITH_LIMITATIONS`, `PARTIAL`, `FAIL`, `INVALID_EVIDENCE`, `MISSING_EVIDENCE`, `INCOMPATIBLE_EVIDENCE`, `BLOCKED_DEPENDENCY`, `PENDING_REAL_PHYSICAL_PRINT`, and `NOT_APPLICABLE`. Process semantics resolve deterministically to exit codes 0 through 5.

### 6. Reporting layer

Reports are derived artifacts. `benchmarks/track8c2/publish_results.py` exports the contract registry, executes regression commands (or explicitly records operator-supplied regression provenance when `--use-existing-regression` is selected), computes checksums, evaluates publication gates A-X from measured artifacts, derives acceptance from that audit, and generates markdown from the JSON results. Reports may summarize evidence, but they are not themselves proof unless their inputs and checksums are preserved.

## Provenance, lineage, campaigns, and compatibility

Every relevant receipt carries producer, source revision, scoped source fingerprint, runtime configuration, input, environment, backend, campaign, and parent lineage identity. Campaign validation rejects cross-campaign reuse, incompatible protocol chronology, confirmation before protocol freeze, retry-inflated denominators, conflicting terminal outcomes, and empty populations.

The scoped source fingerprint is intentionally limited to relevant executable source files. It is not a claim that the entire repository is immutable, and unrelated documentation edits do not invalidate evidence.

## Streaming and scale

`studio/evidence/streaming.py` validates JSONL receipts incrementally, detects duplicate execution IDs, tracks campaign/capability/logical-job counters, and avoids retaining complete receipt bodies. The committed synthetic benchmark covers 100, 1,000, 10,000, and 100,000 receipt populations and records validation time, peak Python allocations, throughput, duplicate detection, artifact-check cost, and failure-reporting overhead.

## Trust boundaries

The architecture provides software-instrumented evidence integrity, not hardware-backed proof of execution. In particular:

- a malicious producer with control over the runtime may fabricate inputs before instrumentation;
- a digest proves that a file matched at verification time, not that the physically observed event occurred;
- local private artifacts unavailable to a reviewer cannot be independently inspected by that reviewer;
- self-generated adversarial challenges are internal testing and remain subject to external independent review;
- smoke tests, single-frame inference, synthetic populations, and full physical qualification are distinct evidence classes.

These boundaries are intentional. They prevent the verification system from overstating what software evidence can prove.
