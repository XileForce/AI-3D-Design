# Track 7D.2 — Manufacturing Quality Contracts, Evidence Integrity & Final Optimizer Qualification

## 1. Overview

Track 7D.2 closes out the software manufacturing optimization track before Track 8 physical print learning. It delivers four core engineering outcomes:

1. **Independent On-Disk & Runtime Evidence Collection** (`studio/optimizer/evidence_collector.py`, `studio/revisions.py`, `studio/optimizer/qualification.py`) — removes all assumed qualification defaults (`published=True`, `verification_complete=True`, identifier-as-checksum, synthetic cache checks) and enforces 14 mandatory gates backed by actual `.3mf` SHA256 recomputation, embedded `Metadata/project_settings.config`, G-code toolpath inspection, authorized Bambu Studio calibration profiles, and atomic `reports/publication_record.json` transactions.
2. **Manufacturing Quality Contract** (`studio/optimizer/quality_contract.py`, `studio/optimizer/objectives.py`, `studio/optimizer/router.py`, `studio/optimizer/history.py`) — immutable contract (`7d2.mqc.1`) resolved before candidate exploration, with explicit requirement origins, severities, 5 ironing intent states (`REQUIRED`, `PREFERRED`, `AUTOMATIC`, `DISABLED`, `INAPPLICABLE`), multidimensional candidate evaluation, quality-aware historical filtering, and explicit optional trade-off disclosure.
3. **Targeted Engineering Fixes** —
   - **Decorative relief panel ironing regression**: reproduced (`2,863s -> 1,894s`, `4,388 -> 0` ironing segments under `hybrid_7d1_ref`) and eliminated under Track 7D.2 (`2,863s`, `4,388` ironing segments preserved; same protection verified on unseen held-out `ho_decorative_nameplate_stepped` `6,014` segments and `ho_recessed_instrument_bezel` `3,061` segments).
   - **Overhang generalized interaction recovery** (`studio/optimizer/search.py::_interactions`): recovered `1,677s` on PLA overhang (`-112s` vs Track 6C/APMS Standard `1,789s`) and `1,948s` on Generic PETG overhang (`-56s` vs `2,004s`).
   - **Original dragon heavy-object overhead**: reduced to `80.61s` (`1` launch) vs Track 6C `104.08s` (`-22.55%`) and APMS Automatic `201.09s` (`-59.9%`).
   - **PLA Aero compatibility**: verified on real Bambu Studio (`Bambu PLA Aero @BBL H2D.json`, `flow_ratio=0.6`, `max_volumetric_speed=6`, `ironing=no ironing`, `cal_changed=False`, strict history isolation from generic PLA).
4. **Honest Production Engine Decision** — **Option A: Retain `track6c` as `PRODUCTION_ENGINE`**. See `docs/TRACK7D2_PRODUCTION_ASSESSMENT.md`.

## 2. Engine Selection & Rollback

All three manufacturing engines remain selectable at runtime:
- `track6c` (default production engine)
- `apms`
- `hybrid` (`7d2.ahm.1`)

Override via CLI (`--engine hybrid`, `--engine track6c`, `--engine apms`) or environment variable (`AI3D_MANUFACTURING_ENGINE=track6c`).

## 3. Related Documents & Artifacts

- `docs/research/TRACK7D2_MANUFACTURING_QUALITY.md`
- `docs/TRACK7D2_EVIDENCE_INTEGRITY.md`
- `docs/TRACK7D2_MANUFACTURING_QUALITY_CONTRACT.md`
- `docs/TRACK7D2_PRODUCTION_ASSESSMENT.md`
- `docs/TRACK8_PHYSICAL_LEARNING_READINESS.md`
- `benchmarks/track7d2/held_out_geometries.py`
- `benchmarks/track7d2/run_track7d2_bench.py`
- `reports/track7d2_*.{json,md}`
