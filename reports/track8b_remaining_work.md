# Remaining Track 8B and Track 7 work

Run these only after the workstation is free:

1. `.\scripts\Validate-Track7E.ps1 -Mode Preflight` and then Smoke, AcquireMissingEvidence, Full, and Audit.
2. The corrected Track 7E.2 development, validation, and held-out sweeps, with workers raised only when gaming is finished.
3. Add the H2D camera entity to the local Home Assistant credentials, then take one authorized snapshot.
4. Extend normalized telemetry so print progress is available. Until then, automatic print detection stays incomplete.
5. Load a local vision model only for an explicit inspection benchmark. Do not treat that run as calibrated defect detection.
