# Track 8A — physical print feedback

Track 8A records what you actually printed. It does not start a print, change a slicer profile, or edit calibration.

The local store is SQLite under `%APPDATA%\AI-3D-Design\experience\`. Photographs stay beside that database. Nothing in this track uploads them.

## What you can do

In the viewer, use **How did this print turn out?** Or from PowerShell:

```powershell
.\.venv\Scripts\python.exe -m studio.cli experience feedback --project YOUR-PROJECT --rating good --text "The stand fits, but the peg is slightly too tight."
.\.venv\Scripts\python.exe -m studio.cli experience history --project YOUR-PROJECT
.\.venv\Scripts\python.exe -m studio.cli experience summary
.\.venv\Scripts\python.exe -m studio.cli experience export
```

Pick the version you printed. If you do not, the note is saved and the current publication is not assumed. A sliced-file checksum is an exact match when it is one of the saved slices.

## What the advice is

The diagnosis is a list of possible causes with the evidence that supports them and the evidence that is missing. It is not a confirmed cause. A slicer verification does not become a physical success.

## Where the code lives

| Piece | Path |
|---|---|
| Store, identity, photos, diagnosis | `studio/experience/` |
| Viewer card | `studio/static/experience/` |
| Tests | `tests/test_track8a.py` |
| Data model | `docs/TRACK8A_PHYSICAL_DATA_MODEL.md` |
| Workflow | `docs/TRACK8A_FEEDBACK_WORKFLOW.md` |
| Reasoning | `docs/TRACK8A_DIAGNOSTIC_REASONING.md` |
| Privacy | `docs/TRACK8A_PRIVACY_AND_STORAGE.md` |
| Research | `docs/research/TRACK8A_PHYSICAL_MANUFACTURING_INTELLIGENCE.md` |

The older one-line outcome form still writes `reports/print_outcomes.json`. Track 8A does not replace those files.

## What is still unknown

No physical print was recorded by the implementation itself. Advice will stay thin until you save real attempts. Computer vision is an interface only; see `docs/TRACK8B_VISION_IMPLEMENTATION_PLAN.md`.
