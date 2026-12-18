# Remaining Track 8B and Track 7 work

Run these only after the workstation is free:

1. `.\scripts\Validate-Track7E.ps1 -Mode Preflight` and then Smoke, AcquireMissingEvidence, Full, and Audit.
2. The corrected Track 7E.2 development, validation, and held-out sweeps, with workers raised only when gaming is finished.
3. Camera snapshots already work. Timelapse stays unused because the printer reports no SD card.
4. Print status and progress now come from the H2D sensors. A running job is printer-reported, not a confirmed physical success.
5. Load a local vision model only for an explicit inspection benchmark. Do not treat that run as calibrated defect detection.
