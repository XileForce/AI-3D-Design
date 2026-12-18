# Track 8A data model

Schema version 2. Export format `ai3d.experience`. The database is SQLite. JSON export and import use the same tables.

## Why SQLite

A print has a printer, a material, an environment, a manufacturing snapshot, attempts, defects, photos, measurements, and follow-ups. Those are relations. SQLite gives transactions, foreign keys, and indexes without a server. JSON remains the portable copy.

## Entities

| Table | Role |
|---|---|
| `physical_prints` | One recorded attempt's identity and revision link |
| `print_attempts` | The attempt row used by observations |
| `printer_snapshots` | Profile, plate, firmware, nozzle layout actually supplied |
| `material_snapshots` | Family, variant, spool, drying, lot |
| `environment_snapshots` | Only values you entered |
| `manufacturing_snapshots` | Settings with provenance |
| `physical_outcomes` | Rating and original text |
| `user_assessments` | Stated and extracted assessments, kept apart |
| `defect_observations` | One row per observation, including disagreements |
| `photographic_evidence` | Checksum, paths, quality limits |
| `annotations` | Original-image coordinates |
| `dimensional_measurements` | Nominal, measured, uncertainty, calculated error |
| `diagnostic_hypotheses` | Advisory causes, `confirmed` always 0 |
| `corrective_actions` | Proposed, accepted, rejected, or implemented |
| `follow_up_comparisons` | Earlier and later attempts |
| `evidence_records` | Including slicer checkpoints that are not physical successes |
| `learning_recommendations` | Text plus `advisory_only` |

## Evidence states

`UNKNOWN`, `REPORTED`, `OBSERVED`, `MEASURED`, `INFERRED`, `VERIFIED`.

A missing material stays null. It is not stored as PLA. A missing nozzle stays null. It is not stored as 0.4 mm. An empty rating is not a success.

## Setting provenance

`REQUESTED_SETTING`, `PLANNED_SETTING`, `EMBEDDED_SETTING`, `TOOLPATH_CONFIRMED_SETTING`, `USER_REPORTED_OVERRIDE`.

A manual Bambu Studio change is stored as an override beside the embedded setting. It does not replace the embedded value.

## Identity levels

`EXACT_MATCH` requires one sliced-file checksum. `STRONG_MATCH` is an explicit version, a unique geometry, or a unique timestamp with no inheritance of settings when the basis is only time. `AMBIGUOUS_MATCH` keeps the note and asks which version. `UNRESOLVED` is used when nothing matches, including an imported file this studio did not slice.

The current publication is not a tie-break.

## Migration

Version 1 creates the tables. Version 2 adds `evidence_basis_json` and `advisory_only` on recommendations. Opening the store applies the next migration. A failed transaction rolls back. A database file that is not SQLite is left untouched.
