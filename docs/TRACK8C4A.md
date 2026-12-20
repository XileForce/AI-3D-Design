# Track 8C.4A — Make the real Bambu Studio comparison trustworthy

Base: `origin/main` at `28ae12f6c82b32b9528a49510c79e5def38e3410`, which contains the reviewed 8C.3C tip `c1a266f`.

This track restores verification, closes optimizer isolation and audit gaps, and replaces synthetic preselection with case-level candidate evaluation. It does not run the Windows 8C.4B real-slicer campaign.

## Verification repairs

- The Track 8C.1 registry keeps its historical CRLF digest `1ed3b29d33ff7550814a73cc012931af4965c181bfa6cec081270a6318cb1e78`. LF checkouts hash to `2adff8694eb6cb7ff193bc211c5a05308b939c574abe14e64aa856e6dcd58264`. Verification reports the raw digest and accepts either checkout only when the canonical CRLF content matches the historical pin.
- The gaming queue restart test uses supported modes and injected hardware observations.
- Evidence workflow path filters now include 8C.3B, 8C.3C, 8C.4, optimizer, observation, slicer, and the PowerShell wrapper.

## Isolation and audit

Restricted pools reject out-of-pool evaluation, widening, mutable expansion logs, and shared configuration mutation. The independent auditor rejects mixed campaign identity, mixed quantity, and missing evaluated outcomes.

Archived confirmation reconstruction from `reports/track8c3c/confirmation-interaction-b8/instances.jsonl.gz` recovered 6,000 instances, 18 engines, 5,800 eligible cases across 29 families, and 200 `none_feasible` cases. Pairwise positive-net jobs remain 3,996: 66.6% of 6,000 and 68.9% of 5,800.

## Manufacturing path

Cloud comparisons evaluate proposed configurations on the resolved case through the simulated backend. Synthetic `Problem.score` is not used on that path. Real Bambu Studio execution in this environment returns `DEPENDENCY_UNAVAILABLE` with exit code 3.

Production remains Track 6C. No print is started.

## 8C.4B handoff

```powershell
.\scripts\Validate-Track8C4.ps1 -Mode Preflight -Backend Real
.\scripts\Validate-Track8C4.ps1 -Mode Smoke -Backend Real
.\scripts\Validate-Track8C4.ps1 -Mode Historical -Backend Real
.\scripts\Validate-Track8C4.ps1 -Mode HandleRegression -Backend Real
.\scripts\Validate-Track8C4.ps1 -Mode Full -Backend Real
.\scripts\Validate-Track8C4.ps1 -Mode Full -Backend Real -Resume
.\scripts\Validate-Track8C4.ps1 -Mode Audit -Backend Real
```

Live qualification remains pending until the Windows workstation runs those commands against installed Bambu Studio.
