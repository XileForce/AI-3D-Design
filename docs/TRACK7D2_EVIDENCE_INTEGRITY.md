# Track 7D.2 — Evidence Integrity & Independent Qualification Architecture

## 1. Purpose

Track 7D.2 replaces assumed qualification evidence with independently observed, on-disk and runtime-verified evidence. An optimizer's return value alone can no longer establish publication, checksum integrity, applied settings, calibration preservation, cache compatibility, or quality-contract compliance.

## 2. Explicit Separation of Responsibilities

```text
Manufacturing execution          studio/manufacturing.py, studio/optimizer/router.py, studio/slicer.py
Observed evidence collection     studio/optimizer/evidence_collector.py::collect_project_evidence
Independent artifact inspection  studio/optimizer/evidence_collector.py::inspect_published_artifact
Evidence validation              studio/optimizer/evidence_collector.py::assemble_qualification_evidence
Qualification gate evaluation    studio/optimizer/qualification.py::evaluate_qualification (14 mandatory gates)
Production promotion             studio/optimizer/qualification.py::promotion_decision
Report generation                benchmarks/track7d2/run_track7d2_bench.py -> reports/track7d2_*.json
```

## 3. Prohibited Evidence Substitutions Removed

| Previous Substitution (Track 7D.1) | Track 7D.2 Required Independent Observation |
|---|---|
| `published = True` | Atomic `reports/publication_record.json` written inside `publish_slice_transaction` with `publication_completed` timestamp and `publication_rolled_back == False`. Missing or rolled-back records yield `UNKNOWN`. |
| `verification_complete = True` | `slice_report.json["verified"]` AND `applied_settings.ok` AND independent `settings_match` AND independent G-code `has_gcode == True` (`toolpath_inspected`). |
| `artifact_present = bool(config_fingerprint)` | Actual filesystem existence and readability check on the published `.3mf` path. |
| `checksum_matches = bool(geometry_sha256)` | Independently recomputed SHA256 of the published `.3mf` compared against `publication_record.json` / `project.json`, PLUS `slice_report.json` SHA256 check, PLUS geometry identity consistency check. |
| `requirements_preserved = bool(applied_settings_ok)` | Complete `quality_contract` compliance verification against embedded `Metadata/project_settings.config` AND actual parsed G-code toolpaths (`support_extrusion_segments`, `ironing_extrusion_segments`). |
| Missing `cache_reuse_checks` -> `[{"compatible": True, "reused": False}]` | Missing cache experiments remain `None` -> mandatory gate `incompatible_cache_reuse` evaluates to `UNKNOWN` and blocks promotion. |
| Missing `execution_kind` -> `"real_bambu_studio"` | Unknown provenance remains `None` -> mandatory gate `mock_contamination` evaluates to `UNKNOWN` and blocks promotion. |
| Missing G-code -> `support_extrusion_segments = 0` | When `has_gcode` is `False`, `support_extrusion_segments` is explicitly `None` -> `strict_support_free_compliance` evaluates to `UNKNOWN`. |

## 4. Independent On-Disk Artifact Inspection (`inspect_published_artifact`)

For every published `.3mf`, `inspect_published_artifact` independently:
1. Confirms the file exists and is readable.
2. Recomputes SHA256 from disk and compares it against the publication transaction and manifest checksums.
3. Extracts `Metadata/project_settings.config` and runs `verify_applied_settings`.
4. Parses `Metadata/plate_*.gcode` via `inspect_gcode_toolpaths` to observe actual `support_extrusion_segments` and `ironing_extrusion_segments`.
5. Resolves the authorized installed Bambu Studio H2D filament preset (`resolve_authorized_filament_calibration`) for the candidate's actual material and variant (e.g., `Bambu PLA Basic @BBL H2D.json`, `Generic PETG @BBL H2D.json`, `Bambu PLA Aero @BBL H2D.json`) and checks protected calibration keys (`nozzle_temperature`, `filament_flow_ratio`, `filament_max_volumetric_speed`, `filament_shrink`).
6. Verifies `quality_contract` compliance against actual embedded settings and G-code.

## 5. Publication Transaction Verification

`studio/revisions.py::publish_slice_transaction` writes `reports/publication_record.json` atomically as part of the slice journal transaction. On failure or interruption, `_rollback_slice` restores the prior `.3mf`, `slice_report.json`, `project.json`, and `publication_record.json` (removing any newly created record if none existed previously).

## 6. 14 Mandatory Qualification Gates & 20-Fault End-to-End Matrix

All 14 mandatory gates emit structured records (`PASS`, `FAIL`, `UNKNOWN`, `NOT_APPLICABLE`) with `evidence_type`, `evidence_source`, `expected_value`, `observed_value`, `evaluated_count`, `violation_count`, `unknown_count`, `evidence_fingerprint`, `algorithm_version`, and `verification_version`. Any `FAIL` or mandatory `UNKNOWN` blocks promotion.

End-to-end fault injection in `tests/test_track7d2.py::test_all_20_end_to_end_fault_injections_detected_upstream_of_collector` injects all 20 required defects upstream of `collect_project_evidence` on isolated published projects and confirms 20/20 detection (100%), while the clean positive control passes all 14 gates.
