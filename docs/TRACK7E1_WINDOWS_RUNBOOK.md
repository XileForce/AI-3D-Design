# Track 7E.1 Windows runbook

Run this on the machine with Bambu Studio 02.09.02.65 and the H2D profiles. Do not start a print.

```powershell
.\scripts\Validate-Track7E.ps1 -Mode Preflight
.\scripts\Validate-Track7E.ps1 -Mode Smoke
.\scripts\Validate-Track7E.ps1 -Mode AcquireMissingEvidence
.\scripts\Validate-Track7E.ps1 -Mode Full
.\scripts\Validate-Track7E.ps1 -Mode Full -Resume
.\scripts\Validate-Track7E.ps1 -Mode Audit
```

Preflight writes a report and does not slice. Smoke and Full exit 2 with `BLOCKED_DEPENDENCY` when `bambu-studio.exe` is missing. A run that injects a slicer callable is `MOCK_VERIFIED` and `production_qualified` stays false.

`AcquireMissingEvidence` reads `reports/track7e_missing_evaluations.json`. The queued items are the PLA and PETG contoured-handle configurations whose Standard fingerprints were not stored as process settings. Do not invent those settings. Capture the candidate journal on the next real Standard and Hybrid runs.

Full should compare Track 6C, APMS Automatic, APMS Standard, the frozen Track 7D.3 Hybrid, and `7e.ahm.1` Hybrid without history. Use Generic PETG for a bare PETG request. Use Bambu PETG HF only when the request names it. The ten `rel7e_*` families in `benchmarks/track7e/release_manifest.json` are frozen and were not used to tune the cloud search.

`Audit` reruns the independent reconstruction. Promotion stays on Track 6C until that audit agrees on a fresh Windows population and the qualification gates pass. Physical strength, fit, and appearance remain unmeasured.
