# Track 8C Research Notes

This document summarizes the primary sources and engineering decisions adopted for Track 8C. No heavyweight external dependencies (e.g., scikit-learn, OpenCV, PyTorch) are added because `numpy`, `scipy`, `Pillow`, and `websockets` are already installed in `.venv` and satisfy every requirement.

## 1. Observation and Camera Integration

### Home Assistant WebSocket API
- **Source:** [Home Assistant WebSocket API](https://developers.home-assistant.io/docs/api/websocket/)
- **Applicable finding:** Clients authenticate with a long-lived access token via `{"type": "auth", "access_token": ...}`, reconcile initial state with `get_states`, and subscribe to `state_changed` events via `subscribe_events`.
- **Why it fits:** Event-driven updates avoid unnecessary HTTP polling and deliver sub-second lifecycle transitions while keeping the connection strictly read-only.
- **Implementation decision:** Implement `studio/observation/telemetry.py` with a `websockets` 17.4 client that subscribes to `state_changed`, filters strictly to the configured H2D `entity_prefix`, protects against out-of-order and duplicate events, and falls back to HTTP polling with exponential backoff and jitter.
- **Expected limitations:** Some HA setups or proxies drop idle WebSockets; periodic REST reconciliation covers missed events.
- **Validation methodology:** Replay event streams with disconnects, duplicates, out-of-order timestamps, and live HA subscription verification.

### Home Assistant Camera Integration
- **Source:** [Home Assistant Camera Integration](https://www.home-assistant.io/integrations/camera/)
- **Applicable finding:** Still snapshots are served via `GET /api/camera_proxy/{entity_id}` using the same Bearer authorization token.
- **Implementation decision:** Restrict camera access strictly to the configured `camera.*h2d*` entity. Write immutable timestamped frames under `<observation_root>/<occurrence_id>/frames/` with SHA-256 deduplication and atomic replace; keep `latest.jpg` only as a convenience pointer.
- **Expected limitations:** Chamber camera resolution (`1680x1080`) cannot resolve small surface defects such as micro-pilling or fine stringing.
- **Validation methodology:** Live capture checksum verification, corrupt-frame fault injection, and retention tests.

### Bambu Lab H2D Telemetry Semantics
- **Source:** Installed H2D Home Assistant entity mapping verified on this workstation (`studio/observation/home_assistant.py`).
- **Applicable finding:** `print_progress == 100` can occur while `print_status` is still `"running"`; completion requires an explicit terminal status (`finish`/`finished`/`done`) or separate operator confirmation.
- **Implementation decision:** Separate connectivity health (`ONLINE`/`OFFLINE`) from the 15-state manufacturing lifecycle (`UNKNOWN` through `OUTCOME_UNKNOWN`). Never mark `confirmed_physical_success = True` from telemetry alone.

## 2. Visual Inspection

### Ollama Structured Outputs & Vision
- **Source:** [Ollama Structured Outputs](https://docs.ollama.com/capabilities/structured-outputs) and [Ollama Vision](https://docs.ollama.com/capabilities/vision)
- **Applicable finding:** `/api/chat` supports base64-encoded images alongside a JSON schema passed via the `format` parameter, constraining the local multimodal model to schema-valid JSON without external API calls.
- **Implementation decision:** Add a local-only Ollama adapter in `studio/inspection/ollama.py` targeting `http://127.0.0.1:11434` and defaulting to `qwen3.5:9b`. Validate every returned object strictly against our inspection schema, reject invalid responses, bound retries and timeouts, and preserve the original frame on failure. No tool calling or printer control is exposed to the model.
- **Expected limitations:** Single-frame chamber inspection has low sensitivity for fine defects and must remain advisory with explicit abstention (`INSUFFICIENT_EVIDENCE`).
- **Validation methodology:** Live inference on an actual H2D chamber frame measuring latency, VRAM residency, and schema compliance; fault injection for unavailable Ollama and malformed JSON responses.

### Temporal Analysis & Occlusion Awareness
- **Source:** Standard deterministic image quality and structural similarity methods implemented directly with `numpy`/`Pillow`.
- **Implementation decision:**
  - Stage A (`studio/inspection/layers.py`): deterministic sharpness (Laplacian variance), brightness, contrast, clipping ratio, frozen-frame SHA-256 check, and corruption check.
  - Stage B: registered frame diff, block-wise SSIM approximation, edge-density change, and average-hash Hamming distance.
  - Stage C: geometry-aware context summary (expected silhouette bounds, object count, height, material, support policy) with explicit registration uncertainty.
  - Stage D: local Ollama `qwen3.5:9b` structured visual inspection.
- **Fusion rule:** Repeated near-identical frames are treated as correlated evidence and never multiplied as independent votes.

## 3. Combinatorial & Adaptive Manufacturing Optimization

### NIST Automated Combinatorial Testing (Pairwise / Covering Arrays)
- **Source:** [NIST Combinatorial Testing](https://csrc.nist.gov/projects/automated-combinatorial-testing-for-software)
- **Applicable finding:** Pairwise (t=2) covering arrays expose the vast majority of interaction faults using far fewer trials than Cartesian expansion while remaining deterministic and cheap under small budgets.
- **Implementation decision:** Build genuine hierarchical candidate generation (`studio/optimizer/generator.py`) with:
  - Stage A: valid Track 6C baseline.
  - Stage B: geometry-conditioned single-factor changes.
  - Stage C: constrained greedy pairwise covering of active interaction pairs.
  - Stage D: bounded higher-order (t>=3) combinations gated by geometry features.
  - Stage E: sequential local refinement generating new neighbors around observed winners.
  - Stage F: Pareto-diverse competitive alternatives.

### Mixed-Variable Surrogate & Sequential Model-Based Optimization
- **Source:** [SMAC3](https://github.com/automl/SMAC3) and [BoTorch](https://botorch.org/)
- **Applicable finding:** Tree-based ensembles (Random Forest / Extra Trees) handle mixed categorical and ordinal conditional spaces naturally at low evaluation budgets, with ensemble variance serving as a practical acquisition uncertainty proxy.
- **Implementation decision:** Implement a lightweight pure-`numpy` ExtraTrees-style regression surrogate in `studio/optimizer/challengers_8c.py` with cost-aware Expected Improvement acquisition and cold-start seeding from constrained pairwise diversity. Compare it honestly against Pairwise, Hierarchical Pairwise, Maximin, and Geometry-weighted Maximin on a fresh 6,000-instance confirmation population.
- **Expected limitations:** Small budgets (e.g., 4–8 trials) often leave too few observations for a surrogate to beat deterministic covering arrays.
- **Validation methodology:** Preregistered confirmation benchmark with seed-block bootstrap (2,000 draws, 95% CIs) across both matched realized evaluation counts and matched expense budgets.
