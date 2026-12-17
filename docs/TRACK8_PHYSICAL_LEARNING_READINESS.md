# Track 8 Readiness — Physical Print Learning Architecture

## 1. Separation of Concerns
Track 7D maintains a strict boundary between:
- **Slicer Optimization Estimates** (`optimization_history.sqlite` / `.jsonl`): `prediction_seconds`, `filament_grams`, G-code toolpath counts.
- **Physical Print Outcomes** (`studio/physical_outcomes.py`, `physical_outcomes.jsonl`): Actual print duration, actual filament mass, dimensional measurements, surface quality, support removal, bed adhesion, stringing, warping, failures, user satisfaction, and optional photo paths.

**Invariant:** Successful slicing (`SLICE_VERIFIED`) is never interpreted as successful physical printing (`PHYSICAL_VALIDATION_REQUIRED`). Unknown physical measurements are preserved as `None`.

## 2. Implemented Data Interface (`studio/physical_outcomes.py`)
- `PhysicalPrintOutcome`: Dataclass capturing exact `published_revision`, `geometry_sha256`, `sliced_3mf_sha256`, `settings_fingerprint`, `printer_profile`, `nozzle_mm`, `material_brand`, `material_variant`, `calibration_profile`, `manufacturing_settings`, estimated vs actual duration/mass, physical quality/defect fields, and photo paths.
- `create_outcome_from_slice_report()`: Links a physical outcome directly to the exact verified slice report and published revision.
- `append_physical_outcome()` / `load_physical_outcomes()`: Appends and reads `evidence_class="physical_print_outcome"` records independently of optimization history.

## 3. Remaining Requirements for Track 8
1. **Home Assistant / Printer Telemetry Ingestion:** Poll actual print completion, elapsed duration, and filament spool delta from Bambu Lab H2D telemetry without modifying active prints.
2. **Physical Calibration Feedback Loop:** Use verified physical outcomes (dimensional error, surface quality, stringing/warping) to propose bounded, user-approved calibration updates—never modifying physical calibration automatically.
3. **Closed-Loop Quality Correlation:** Compare slicer predictions against physical actuals to calibrate runtime prediction error and material-specific overhang/ironing/speed recommendations.
