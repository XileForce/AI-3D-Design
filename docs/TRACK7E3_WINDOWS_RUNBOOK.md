# Track 7E.3 Windows qualification runbook

Use a Windows workstation with Bambu Studio already installed, this repository at the intended qualification revision, and its Python virtual environment. The commands below run offline manufacturing preparation and headless slicing. They do not contact a printer or send a print job. Track 6C remains the production default; historical influence remains off unless explicitly enabled.

## Start with Preflight

Run from the repository root in PowerShell. Use a new report set for each qualification revision.

```powershell
.\scripts\Validate-Track7E.ps1 -Mode Preflight -Report reports\track7e3_preflight.json
.\scripts\Validate-Track7E.ps1 -Mode Smoke -Report reports\track7e3_smoke.json
.\scripts\Validate-Track7E.ps1 -Mode AcquireMissingEvidence -Report reports\track7e3_acquire.json
.\scripts\Validate-Track7E.ps1 -Mode Full -Report reports\track7e3_full.json
.\scripts\Validate-Track7E.ps1 -Mode Full -Resume -Report reports\track7e3_full.json
.\scripts\Validate-Track7E.ps1 -Mode Audit -AuditInput reports\track7e3_full.json -Report reports\track7e3_review.json
```

Stop if Preflight reports `BLOCKED_DEPENDENCY` (exit 2). Inspect the individual observations: the harness requires a discoverable Bambu Studio executable and version, the 0.4 mm H2D machine preset and the matching process and filament presets. Bambu PLA Basic, Generic PETG, and Bambu PETG HF are three distinct variants; do not substitute one for another. Preflight also verifies Python imports, the release fixture manifest, and writable report and temporary storage with at least 512 MiB free. A passing Preflight says nothing about slicing results.

Run Smoke before Full. Inspect the Smoke report for both verified manufacturing artifacts and expected geometry/profile rejections. A positive real Smoke run should report `REAL_SLICER_VERIFIED`; a simulated result is not a substitute. AcquireMissingEvidence reports which historical operations can run and which lack the original assignment, preset, or artifact. Do not reconstruct missing inputs by guessing.

## Checkpoints and review

- Use `-Resume` only after an interrupted Full run and with the exact same report path. Keep the `.full.state.json` and `.full.work` siblings. Compatible completed jobs are revalidated against on-disk evidence before they are skipped. If the checkpoint is stale, preserve it and start a new Full report instead of editing its identity.
- Keep the Full report, state, work tree, recorded slicer version, and repository SHA together. Audit uses the retained project artifacts, not just the report. It writes a report ending in `.audit.json`. A clean audit of an incomplete report means the recorded accounting reconciles, not that all mandatory jobs ran.
- The harness can start without operator-written code. Complete real qualification is not yet demonstrated: the frozen 7D.3 workstation pathway and original mandatory fixture artifacts are not available to the current harness. Do not replace the former with current Hybrid or label generated stand-ins as original parts. Review all unavailable and failed rows separately from expected rejections.
- On the cloud Windows host, Preflight reported `BLOCKED_DEPENDENCY` (exit 2); the executable, version, and required H2D presets were absent. No real-slicer run, printer contact, or physical print was performed. Real slicing must still establish preset compatibility, actual embedded settings, toolpaths, and preparation measurements. Fit, strength, and finish require separate physical evidence.

Neither mock integration nor synthetic search results authorize production promotion.
