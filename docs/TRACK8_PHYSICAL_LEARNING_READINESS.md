# Track 8 — Physical Print Learning Readiness

Track 8A is implemented as local, advisory print feedback. See `docs/TRACK8A.md`. Slicer verification is still not a physical success, and no recommendation changes calibration.



## 1. Current State After Track 7D.2

Track 7D.2 establishes the trustworthy software and qualification foundation required before learning from real prints:
- **Independent on-disk evidence** (`studio/optimizer/evidence_collector.py`) verifies exact `.3mf` SHA256, embedded process settings, G-code toolpaths, and authorized calibration profiles.
- **Immutable Manufacturing Quality Contracts** (`studio/optimizer/quality_contract.py`) tag every revision with its `contract_fingerprint`, requirement origins, severities, and ironing intent.
- **Extended physical outcome schema** (`studio/physical_outcomes.py::PhysicalOutcomeRecord`) links each future print outcome to:
  - `geometry_sha256`, `sliced_3mf_sha256`, `settings_fingerprint`, `quality_contract_fingerprint`
  - `printer_profile`, `nozzle_mm`, `build_plate`, `material_brand`, `material_variant`, `calibration_profile`, `ironing_type`, `manufacturing_settings`
  - `actual_print_duration_s`, `dimensional_measurements_mm`, `assembly_fit`, `surface_quality`, `adhesion_result`, `warping_observed`, `stringing_observed`, `support_removal_difficulty`, `defect_tags`, `photo_paths`, `user_notes`
- **Strict evidence separation**: slicer measurements (`SLICER_DERIVED`) and geometry proxies (`GEOMETRY_DERIVED`) are never conflated with `PHYSICALLY_MEASURED` outcomes. Unknown fields remain `None`.

## 2. What Remains Unknown Until Physical Prints Are Recorded

No slicing benchmark can establish:
1. **Ironing value vs. time cost**: Whether ironing on a given material (`Bambu PLA Basic`, `Generic PETG`, matte/silk variants) visibly improves top-surface appearance enough to justify 30–60% extra print time, or introduces drag/pillowing defects.
2. **Material-specific process sensitivity**: Especially foaming `Bambu PLA Aero` (actual printed mass, foaming density vs. nozzle temperature/flow, and surface texture), `Generic PETG` stringing/cooling limits, and `ABS`/`ASA` warping on specific build plates.
3. **Empirical overhang thresholds**: Which geometric overhang angles and bridge spans actually sag or curl on the H2D with its part cooling fan vs. conservative `MATERIAL_OVERHANG_LIMITS_DEG` heuristics.
4. **Mating tolerances & dimensional accuracy**: Actual XY hole/shaft shrinkage and sliding clearance on the H2D for assemblies like the Saturn V F-1 engine cluster and precision sliding covers.
5. **Structural & surface reliability**: Real layer adhesion, snap-clip fatigue, bed adhesion failure modes, and support-interface scarring on visible surfaces.
6. **Cross-geometry historical transfer**: Whether configurations that saved time in slicing actually produced defect-free prints when transferred to new designs.

## 3. Recommended Track 8 Roadmap

| Track | Capability |
|---|---|
| **8A** | Print feedback capture UI/CLI, photograph ingestion, and append-only `PhysicalOutcomeRecord` store linked by `sliced_3mf_sha256` and `quality_contract_fingerprint`. |
| **8B** | Local computer-vision defect detection on post-print photographs (warping, stringing, under-extrusion, ironing drag, support scarring, layer shift). |
| **8C** | Personalized printer/material recommendations derived from verified physical outcomes (only after minimum real-print sample thresholds are met). |
| **8D** | Controlled calibration experiments (explicit opt-in test coupons — never automatic silent calibration edits) to validate flow, shrinkage, ironing, and overhang limits empirically. |
