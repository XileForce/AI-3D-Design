# Track 7B workstation runbook

Run this on the Windows machine that has Bambu Studio 02.09.02.65 and the H2D profiles. Do not run it as a substitute for a cloud unit test, and do not start a print.

## Commands

```powershell
.\scripts\Validate-Track7.ps1 -Mode Preflight
.\scripts\Validate-Track7.ps1 -Mode Smoke
.\scripts\Validate-Track7.ps1 -Mode Full
.\scripts\Validate-Track7.ps1 -Mode Full -Resume
```

Preflight checks Python, writes `reports/track7_workstation.json`, and lists portable fixtures plus local projects such as Saturn V. Exit 0 means the report was written. It does not mean a slice ran.

Smoke and Full exit 2 with `BLOCKED_DEPENDENCY` when `bambu-studio.exe` is missing. When Bambu Studio is present, `studio/workstation.py` executes comparative slicing (`track6c` vs `apms_quick` / `apms_standard` / `apms_exceptional`) across the procedural qualification fixtures and available local projects, writes both JSON and Markdown reports, and supports `--resume` via `.state.json` checkpoints. `REAL_SLICER_VERIFIED` is set only when real Bambu Studio ran and all expected outcomes passed.

## What the Windows agent should add when Studio is present

For each portable fixture from `studio.qualification.fixtures`, and for each local project that exists:

1. Slice with Track 6C.
2. Slice with APMS Quick, Standard, and, for two representative parts, Exceptional.
3. Record the configuration fingerprint, slicer version, geometry checksum, applied settings from `verify_applied_settings`, toolpath support and ironing counts, time, and grams.
4. Repeat one fixture with a warm cache and record both times.
5. Write JSON and a short Markdown summary. Use `REAL_SLICER_VERIFIED` only when the sliced 3MF was opened and the applied settings matched. Use `REAL_SLICER_FAILED` when Studio ran and the check failed. Use `FIXTURE_UNAVAILABLE` per missing local project, not for the whole run.

## Promotion

Leave `PRODUCTION_ENGINE` on `track6c` until that real-slicer report is reviewed. Physical strength, appearance, and fit stay `PHYSICAL_VALIDATION_REQUIRED`.
