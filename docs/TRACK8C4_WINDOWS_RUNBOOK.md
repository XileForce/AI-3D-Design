# Track 8C.4 Windows runbook

This runbook prepares workstation slicing qualification. Cloud execution does not run Bambu Studio and does not claim real manufacturing qualification.

## Commands

```powershell
.\scripts\Validate-Track8C4.ps1 -Mode Preflight
.\scripts\Validate-Track8C4.ps1 -Mode Smoke
.\scripts\Validate-Track8C4.ps1 -Mode Historical
.\scripts\Validate-Track8C4.ps1 -Mode HandleRegression
.\scripts\Validate-Track8C4.ps1 -Mode Full
.\scripts\Validate-Track8C4.ps1 -Mode Full -Resume
.\scripts\Validate-Track8C4.ps1 -Mode Audit
```

Python equivalent:

```powershell
.\.venv\Scripts\python.exe -m benchmarks.track8c4.dry_run --mode Preflight
```

## Population notes

Do not combine the previous 5 smoke slices and 41 historical comparable cases into an assumed 46-case population. The 43 outstanding historical engine jobs remain a separate replay population. F-1 rejection cases and contoured-handle regression cases remain separate.

## Recommended real-slicer shortlist

Keep Track 6C, APMS Standard, and current Hybrid as references. From confirmation evidence, qualify hierarchical pairwise and geometry-weighted Maximin first. Keep AMS as a targeted falsification challenger because it beat Hybrid on unmatched budget-8 regret but did not beat pairwise covering.

Estimated workstation workload: tens to low hundreds of real slices for the shortlist, not thousands of slices for dominated strategies.
