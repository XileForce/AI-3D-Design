# Track 8C.5 Windows runbook

Production remains Track 6C. Historical influence stays off. Observation is read-only.

## Software checks

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -m pytest tests/evidence/test_track8c5c_boundaries.py tests/evidence/test_track8c5d.py -q
& $py -m pytest tests/evidence/test_track8c5d_browser.py -q
& $py -m pytest tests/evidence/test_track8c4d.py tests/test_track8c1_queue.py -q
& $py -m pytest tests/evidence/ tests/test_track8c1_evidence.py tests/test_track8c1_queue.py -q
& $py -m studio.cli verify evidence --negative --json
& $py -m studio.cli verify mutations --json
& $py benchmarks/track8c2/deterministic_mutations.py
& $py benchmarks/track8c2/verifier_mutation_testing.py
& $py benchmarks/track8c3/check_platform_compatibility.py --skip-ci-check
```

## Workstation preflight

Do not start a second observer until the running worker and its build are identified. `observe health` reports `build_id`. Use the corrected build before relying on automatic attribution. Do not interrupt an active print. Test background deferral only in an isolated replay directory.

```powershell
& $py -m studio.cli observe capabilities
& $py -m studio.cli observe health
& $py -m studio.cli observe status
& $py -m studio.cli observe sessions --limit 5
& $py -m benchmarks.track8c4d audit-existing --run-id local-audit-8c5
```

Audit existing 4D archives in place. Do not re-slice. Missing local files stay missing. A cloud or replay pass is not live camera, live telemetry, local model, or physical evidence.

## Observer and review

If the observer is inactive, start it with `python -m studio.cli observe start`. Use gaming mode while gaming. Review one occurrence with:

```powershell
& $py -m studio.cli observe review --occurrence ID
& $py -m studio.cli observe review --occurrence ID --export reports/track8c5_review_redacted.json
```

Leave the physical outcome unknown until a person records feedback. A filename alone cannot import settings. A checksum conflict cannot fall back to geometry.

## Next ordinary print

Observe only a job started independently. Check occurrence continuity, capture reasons, delayed follow-up, prior-frame order, alerts, and feedback linkage. If no print occurs, leave that step pending.
