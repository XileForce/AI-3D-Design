# Track 8C.4C issue report

| Issue | Status | Evidence |
| --- | --- | --- |
| Platform scanner false positive on historical command text | Repaired | `tests/evidence/test_track8c4c.py::test_scanner_ignores_inert_historical_command_and_flags_subprocess` |
| Hardcoded historical interpreter in 8C.4B campaign | Repaired | `sys.executable` in `benchmarks/track8c4b/campaign.py` |
| Real audit parsed JSON before backend dispatch | Repaired | `tests/evidence/test_track8c4c.py::test_json_named_3mf_does_not_qualify_real_backend` |
| Smoke audit accepted duplicated rejected jobs | Repaired | `benchmarks/track8c4c/smoke_audit.py` |
| 3MF inspector treated comment `G1`/`E` as extrusion | Repaired | `tests/evidence/test_track8c4c.py::test_comment_g1_e_is_not_extrusion` |
| Compiler discarded hierarchical `stage` | Repaired | `tests/evidence/test_track8c4c.py::test_compiler_preserves_stage_without_changing_fingerprint` |
| Engine-row quantity mutation | Added | `engine_row_quantity` in `benchmarks/track8c3c/independent_audit.py` |
| Protocol source fingerprint mismatch | Unresolved retrospective limit | frozen `eedc6415…` vs current campaign hash |
| Native optimizer selection vs fastest logged success | Partially repaired in reconstruction; 8C.4B reports unchanged | `reports/track8c4b_comparison.json` |
| Fresh three-candidate timed pilot | Pending Windows holdout | `docs/TRACK8C4C_WINDOWS_DRY_PLAN.md` |
| Physical validation | Pending Track 8C.5 | no print started |

## Reviewer table

| Claim | Link |
| --- | --- |
| 43×10, 2602 evaluations, 2493/108/1 | `reports/track8c4c_reconstruction.json` |
| Pairwise cache 70/344, hierarchical 328/344 | same |
| Three-candidate retrospective 39 improve, 2 tie | `reports/track8c4c_three_candidate_replay.json` |
| Production remains Track 6C | `studio/optimizer/flags.py` |
