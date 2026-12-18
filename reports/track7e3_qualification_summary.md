# Track 7E.3 qualification summary

No print was sent to the H2D.

| Step | Result |
|---|---|
| Preflight | WINDOWS_PREFLIGHT_PASSED |
| Smoke | REAL_SLICER_VERIFIED |
| Acquire missing historical evidence | Historical winner files are absent. Fresh contoured-handle slices ran. Status REAL_SLICER_FAILED because those missing originals are recorded as unavailable, not because a slice was invented. |
| Full matrix | 222 jobs, 701 slicer invocations. 171 passed. 43 unavailable because frozen Track 7D.3 is not isolated in this tree. 8 original F-1 rows were rejected under strict support-free. That rejection is the safety result for the known unsafe cluster. Harness status REAL_SLICER_FAILED. Production qualified: false. |
| Independent audit | INDEPENDENT_AUDIT_PASSED. Production qualified: false. |

Bambu Studio 02.09.02.65. Production engine remains Track 6C.

The fresh contoured-handle traces, which are not the missing historical winners, estimated 1,661 s for PLA on APMS standard, 1,803 s for Bambu PETG HF on APMS standard, and 2,029 s for Generic PETG on hybrid without history. The older 196 s and 124 s gaps cannot be reproduced from the missing original assignments.
