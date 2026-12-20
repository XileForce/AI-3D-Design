# Track 8C.4B — Windows real Bambu Studio qualification

This track runs on the H2D workstation. It never starts a print. Production remains Track 6C.

## Sequence

1. Preflight: Bambu Studio `02.09.02.65`, exact H2D profiles, geometry hashes, disk, historical revision `7f92134`.
2. Seven smoke entries, including Generic PETG identity and the missing-variant rejection.
3. Independent audit of smoke 3MFs.
4. Pilot covering PLA, Generic PETG, the contoured handle, strict support-free rejection, and original versus corrected F-1.
5. Freeze the comparison protocol before inspecting full results.
6. Execute the 43 historical jobs with the frozen 7D.3 Hybrid in an isolated worktree.
7. Handle stage diagnosis and separate original/corrected F-1 accounting.
8. Quantity-one paired comparison with quality-equivalent and quality-changed rows kept apart.

## Process preset repair

Installed Bambu Studio no longer ships `0.24mm Draft @BBL H2D.json`. The 0.4 mm nozzle map now uses the installed `0.24mm Standard @BBL H2D.json`. A missing mapped process preset fails closed instead of substituting an unrelated H2D process.

## Commands

```powershell
.\.venv\Scripts\python.exe -m benchmarks.track8c4b --stage preflight
.\.venv\Scripts\python.exe -m benchmarks.track8c4b --stage smoke
.\.venv\Scripts\python.exe -m benchmarks.track8c4b --stage pilot
.\.venv\Scripts\python.exe -m benchmarks.track8c4b --stage all
```
