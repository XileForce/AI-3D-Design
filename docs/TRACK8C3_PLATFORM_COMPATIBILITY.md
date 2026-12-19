# Track 8C.3 Phase D — Linux and Windows platform compatibility

Evidence artifact: `reports/track8c3_platform_compatibility.json` (regenerate with
`.\.venv\Scripts\python.exe benchmarks/track8c3/check_platform_compatibility.py`).

## What was changed

### D1 — Platform separation of Windows-only discovery

`studio/bambu.py` previously imported `winreg` at module top level, making every
transitive consumer (`studio.slicer`, `studio.manufacturing`, `studio.cli`,
the evidence verifier pathway, and all Track 7/8 benchmarks) unimportable on
Linux. The import is now lazy:

- `_registry_candidates()` returns an empty list immediately when
  `sys.platform != "win32"` or when `import winreg` raises `ImportError`.
- No fake `winreg` module is installed anywhere; production imports work on
  their own.

Audit of the remaining Windows-specific APIs in `studio/`:

| Location | Mechanism | Import-time safe | Runtime behavior off-Windows |
| --- | --- | --- | --- |
| `studio/bambu.py` | lazy `import winreg` inside `_registry_candidates` | yes | empty registry candidate list |
| `studio/resources.py` | `ctypes.windll` inside `try/except Exception` in a function | yes | RAM fields `None` |
| `studio/benchmark.py` | same guarded pattern | yes | RAM fields `None` |
| `studio/inspection/resources.py` | same guarded pattern | yes | RAM fields `None` |
| `studio/observation/health.py` | `os.name == "nt"` guard, POSIX `os.kill` fallback | yes | POSIX pid liveness |
| `studio/revisions.py` | `os.name != "nt"` guard, POSIX `os.kill` fallback | yes | POSIX pid liveness |
| `benchmarks/track8c3/baseline_audit.py` | guarded, with `/proc/meminfo` Linux fallback | yes | reads `/proc/meminfo` |

Verification evidence: each of `studio.evidence`, `studio.optimizer`,
`studio.optimizer.router`, `studio.optimizer.space`, `studio.bambu`,
`studio.slicer`, `studio.revisions`, `studio.observation.health`,
`studio.resources`, `benchmarks.track7e2`, `benchmarks.track8c2`, and
`benchmarks.track8c3` is imported in a **clean subprocess** with
`sys.modules["winreg"] = None` (which makes `import winreg` raise
`ImportError`). All import cleanly; exact per-module results are in the JSON
report.

### D2 — Portable subprocess execution

`benchmarks/track8c2/verifier_mutation_testing.py` previously hardcoded
`ROOT / ".venv" / "Scripts" / "python.exe"` — a Windows-only layout. It now
uses `Path(sys.executable)`, so the mutation campaign runs under whatever
interpreter launched it. A repository audit found no other hardcoded Windows
interpreter paths in `benchmarks/track8c2/` or `benchmarks/track8c3/`; the
audit is re-run mechanically by `check_platform_compatibility.py`.

Verifier source mutation testing was re-run after the change with unchanged
results: 54 mutants, 52 killed, 2 documented equivalent, 0 surviving, score
1.0.

### D3 — CI matrix

`.github/workflows/verify-evidence.yml` now runs an `ubuntu-latest` +
`windows-latest` matrix (fail-fast disabled) that:

1. installs `requirements.txt` + pinned Hypothesis;
2. verifies the cross-platform imports in a subprocess with `winreg` blocked;
3. runs the evidence regression tests, the cross-field invariant tests, and
   the deterministic negative-acceptance CLI;
4. runs `benchmarks/track8c2/deterministic_mutations.py`;
5. runs portable `benchmarks/track8c2/verifier_mutation_testing.py`;
6. runs `benchmarks/track8c3/check_platform_compatibility.py`.

**Honesty note:** hosted GitHub Actions was NOT executed as part of the local
Track 8C.3 verification. The workflow file content is audited mechanically,
but first real matrix execution happens on the next push/PR. Any
Linux-specific dependency or test issue that only manifests on hosted runners
is not yet observed evidence.

## Bambu Studio discovery semantics (Phase E2, documented here for operators)

- An explicitly configured executable (`BAMBU_STUDIO_EXE` or
  `printer/local.json` `bambu_studio`) is **authoritative**: if it is missing,
  discovery does not silently fall back to another installation. The
  executable identity is part of qualification evidence; a silent substitution
  would corrupt it.
- When nothing is configured, the normal fallback chain applies: default
  install location, per-user `LOCALAPPDATA` install, then registry discovery
  (Windows only).
- `BAMBU_STUDIO_DISABLE_FALLBACK=1` or `discover_studio(allow_fallback=False)`
  is the explicit isolation policy for tests and off-workstation runs.
