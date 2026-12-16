# Track 7A synthetic benchmark

This directory documents the command. It does not store meshes or slicer output.

```powershell
.\.venv\Scripts\python.exe -c "from studio.optimizer.track7a_bench import run_track7a_suite; import json; print(json.dumps(run_track7a_suite(seeds=(0,1,2), held_out=(100,101,102)), indent=2))"
```

Development seeds are 0, 1, and 2. Held-out seeds are 100, 101, and 102. Optima are computed over the exact 432-configuration Cartesian product of active benchmark parameters (`regret >= 0.0`), with per-seed landscape variation and 8-optimizer comparisons. Results are documented in `docs/TRACK7A.md`.
