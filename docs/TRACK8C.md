# Track 8C — Autonomous Manufacturing Observation, Visual Intelligence and Adaptive Optimization

Base revision: `29608077da4b0a0e89ecb1d30e4161dc3bc8a366`

Track 8C connects the studio's observation, local visual inspection, physical feedback, WebViewer, hierarchical candidate generation, and combinatorial/adaptive optimization subsystems into one read-only, privacy-preserving local workflow.

## Production Safety & Defaults

- **Production manufacturing engine:** `track6c` (unchanged).
- **Historical recommendation influence:** disabled by default (shadow retrieval only).
- **Printer control capability:** none. Observation and inspection are strictly read-only.
- **External APIs:** none. Camera frames and designs stay on this workstation.

## Subsystems Implemented

- **Persistent H2D Observer (`studio/observation/`):**
  - `configuration.py`: explicit local config (`%APPDATA%\AI-3D-Design\observation\config.json`), resource modes, retention caps, reversible login startup flag (off by default).
  - `lifecycle.py`: 15-state manufacturing lifecycle separated from connectivity health, progress-100 guard (`COMPLETION_PENDING`), conflicting terminal state detection (`OUTCOME_UNKNOWN`), missing completion event handling.
  - `telemetry.py`: Home Assistant WebSocket API (`state_changed` filtered to H2D `entity_prefix`) with initial `get_states` reconciliation, duplicate/out-of-order suppression, exponential backoff with jitter, and HTTP polling fallback.
  - `evidence.py` & `repository.py`: immutable session-associated directory layout (`observation/<occurrence_id>/{session.json,telemetry,frames,keyframes,inspections,annotations,outcome}`), atomic writes, SHA-256 deduplication, retention with deletion audit, alert deduplication & acknowledgment.
  - `scheduler.py`: adaptive capture scheduling (first layers, normal interval, 10% milestones, anomaly bursts, terminal & post-completion follow-up).
  - `health.py`, `recovery.py`, `supervisor.py`, `worker.py`: single-instance detached background worker with heartbeat, crash lock recovery, rotating log, and identity-verified shutdown.
  - `http.py`: safe local-only `/api/observe/*` endpoints wired into `studio/serve.py` and `studio/static/experience/observe.js`.
- **Multi-Stage Local Visual Inspection (`studio/inspection/`):**
  - `layers.py`: Stage A frame quality (sharpness, brightness, contrast, clipping), Stage B temporal analysis (hash, SSIM, pixel diff, edge delta, frozen-frame detection), Stage C geometry-aware expectations with uncalibrated registration notice.
  - `ollama.py`: local-only Ollama structured JSON schema adapter (`qwen3.5:9b`, retries, timeouts, no tool calling).
  - `service.py`: conservative temporal evidence fusion (correlated duplicates never multiplied).
  - `resources.py`: hardware-aware scheduler (`AUTOMATIC`, `FULL_PERFORMANCE`, `BALANCED`, `LOW_RESOURCE`, `GAMING`, `OBSERVATION_ONLY`) plus simulated 12 GB / 8 GB / CPU-only policies.
- **Experience Integrity (`studio/experience/`):**
  - Propagated `submission_id` and `occurrence_id` through HTTP `/api/experience/feedback`.
  - Thread-safe transactional idempotency lock preventing concurrent retry duplicates.
  - `retrieval.py`: independent outcome dimensions and empirical-Bayes shrinkage shadow retrieval.
- **Hierarchical Generation & Adaptive Search (`studio/optimizer/`):**
  - `generator.py`: canonical config fingerprinting, conditional parameter activation, Stage A baseline, Stage B single changes, Stage C constrained greedy pairwise covering, Stage D higher-order, Stage E `refine_after_observations()`, Stage F Pareto alternatives, full accounting.
  - `challengers_8c.py`: pure-`numpy` Pairwise, Hierarchical Pairwise, Cost-Aware Hierarchical Pairwise, ExtraTrees SMBO with cost-aware EI, and value-of-information stopping rule.
  - `capabilities_8c.py`: Bambu Studio advanced settings capability registry and conservative dynamic ironing policy.
- **Typed Rejection Classification (`benchmarks/track7e/rejections.py`):**
  - Structured rejection taxonomy keeping dependency failures separate from expected geometry rejections.
- **Independent Benchmark (`benchmarks/track8c/`):**
  - Fresh non-overlapping seeds (dev 1,000, val 1,000, confirmation 6,000 across 30 families).
  - Matched realized evaluation counts AND matched expense budgets **including Pairwise**.
  - Seed-block bootstrap (2,000 draws, 95% CIs).

## Evidence Reports

See `reports/track8c_*.json` and `docs/TRACK8C_OPERATOR_GUIDE.md` for live commands, measurements, and remaining work.
