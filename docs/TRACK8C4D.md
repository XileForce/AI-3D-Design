# Track 8C.4D — Live verification and a smaller search

Production remains Track 6C. Historical influence stays off. No printer commands are sent.

## Commands

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -m benchmarks.track8c4d audit-existing --run-id local-audit-01
& $py -m benchmarks.track8c4d plan --run-id pilot-01
& $py -m benchmarks.track8c4d pilot --run-id pilot-01 --backend REAL_BAMBU_STUDIO
& $py -m benchmarks.track8c4d audit --run-id pilot-01
```

The campaign smoke gate now calls the same independent verifier as the CLI. A failed smoke audit prevents the pilot from starting.

## Discovery

The four-setting subset is reconstructed from archived indices only. Future runs identify candidates by compiled settings and fingerprints. The 41 historical winners are fastest observed settings, not recovered native optimizer choices.
