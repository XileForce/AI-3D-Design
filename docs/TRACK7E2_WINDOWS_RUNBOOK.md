# Track 7E.2 Windows runbook

Use a workstation with Bambu Studio and the H2D machine, process, Bambu PLA Basic, Generic PETG and Bambu PETG HF presets. Use a separate report path per run and reuse the Full report path for resume. These commands do not print or contact a printer.

```powershell
.\scripts\Validate-Track7E.ps1 -Mode Preflight -Report reports\track7e2_preflight.json
.\scripts\Validate-Track7E.ps1 -Mode Smoke -Report reports\track7e2_smoke.json
.\scripts\Validate-Track7E.ps1 -Mode AcquireMissingEvidence -Report reports\track7e2_acquire.json
.\scripts\Validate-Track7E.ps1 -Mode Full -Report reports\track7e2_full.json
.\scripts\Validate-Track7E.ps1 -Mode Full -Resume -Report reports\track7e2_full.json
.\scripts\Validate-Track7E.ps1 -Mode Audit -AuditInput reports\track7e2_full.json -Report reports\track7e2_review.json
```

Stop on missing mandatory dependencies. Retain the work directory and checkpoint with the report for resume and audit. Missing original fixtures and an unavailable frozen 7D.3 engine block complete comparison; do not substitute a modern engine. Real slicer evidence and independent reconciliation are still required, and neither establishes physical material performance.
