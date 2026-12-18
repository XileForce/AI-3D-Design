# Track 8C Operator Guide — Read-Only H2D Observation

All observation commands are strictly read-only. They never start, pause, resume, cancel, or upload a print, and never modify calibration or Home Assistant entities.

## Everyday Commands

Run from `C:\Github\AI-3D-Design` in PowerShell:

```powershell
# Check Home Assistant, camera, and local Ollama availability
.\.venv\Scripts\python.exe -m studio.cli observe capabilities

# Start the detached persistent background observer (survives closing this terminal)
.\.venv\Scripts\python.exe -m studio.cli observe start

# Live printer + observer health status
.\.venv\Scripts\python.exe -m studio.cli observe status
.\.venv\Scripts\python.exe -m studio.cli observe health

# Full diagnostics (GPU, RAM, resource policy, Ollama models, session/alert counts)
.\.venv\Scripts\python.exe -m studio.cli observe diagnostics

# Capture a frame right now and run local Qwen 3.5 9B structured inspection
.\.venv\Scripts\python.exe -m studio.cli observe snapshot
.\.venv\Scripts\python.exe -m studio.cli observe inspect --model qwen3.5:9b

# Browse recorded physical print occurrences and history
.\.venv\Scripts\python.exe -m studio.cli observe sessions
.\.venv\Scripts\python.exe -m studio.cli observe history

# Gracefully stop the observer
.\.venv\Scripts\python.exe -m studio.cli observe stop
```

## Optional Start at Windows Login (Disabled by Default)

Startup persistence is never enabled automatically. To enable or disable it explicitly:

```powershell
# Enable
.\.venv\Scripts\python.exe -c "from studio.observation.supervisor import set_login_startup; print(set_login_startup(True))"

# Disable / remove
.\.venv\Scripts\python.exe -c "from studio.observation.supervisor import set_login_startup; print(set_login_startup(False))"
```

## Resource Modes

Switch modes in the WebViewer (`http://127.0.0.1:8765/` under **Printer observation**) or via `%APPDATA%\AI-3D-Design\observation\config.json`:

- `AUTOMATIC` — adapts to detected GPU VRAM (workstation `BALANCED` on RTX 5080).
- `FULL_PERFORMANCE` — higher image edge and CPU workers.
- `BALANCED` — default local visual inspection enabled.
- `LOW_RESOURCE` — observation only with CPU fallback metadata.
- `GAMING` — keeps lightweight telemetry & camera capture running, defers GPU/Ollama inference and bulk slicing, limits CPU workers to 2.
- `OBSERVATION_ONLY` — never loads visual models.

## Recording Physical Outcomes

Printer-reported completion is never counted as confirmed physical success. Use the **How did this print turn out?** card in the WebViewer or `studio.cli experience feedback` to record quality, defects, photos, and measurements locally.
