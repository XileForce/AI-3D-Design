# Track 8C.4 Windows runbook

Cloud execution can run the simulated harness. Real Bambu Studio qualification belongs on the H2D workstation. This runbook never starts a print.

## Commands

```powershell
.\scripts\Validate-Track8C4.ps1 -Mode Preflight -Backend Real
.\scripts\Validate-Track8C4.ps1 -Mode Smoke -Backend Real
.\scripts\Validate-Track8C4.ps1 -Mode Historical -Backend Real
.\scripts\Validate-Track8C4.ps1 -Mode HandleRegression -Backend Real
.\scripts\Validate-Track8C4.ps1 -Mode Full -Backend Real
.\scripts\Validate-Track8C4.ps1 -Mode Full -Backend Real -Resume
.\scripts\Validate-Track8C4.ps1 -Mode Audit -Backend Real
```

Python equivalents:

```powershell
.\.venv\Scripts\python.exe -m benchmarks.track8c4.harness --mode Preflight --backend REAL_BAMBU_STUDIO
.\.venv\Scripts\python.exe -m benchmarks.track8c4.harness --mode Smoke --backend SIMULATED
```

If Bambu Studio is absent, real mode returns `DEPENDENCY_UNAVAILABLE`. Simulation is never substituted for a requested real run.

## Populations

Smoke, comparable manufacturing cases, 43 historical engine jobs, F-1 rejection cases, and contoured-handle cases remain separate. Enumerated counts are in `reports/track8c4_qualification_manifest.json`.

## Shortlist

For budget-8 synthetic confirmation, qualify Pairwise first, then cost-aware hierarchical Pairwise, MOSAIC, hierarchical Pairwise, and geometry-weighted Maximin. Keep Track 6C and Hybrid as references. Keep AMS adaptive as a stopping challenger.
