# Track 8C.3C audit repairs

The reviewed Track 8C.3B auditor assigned several mutation detections unconditionally, including `incorrect_candidate_selection`, `incorrect_quantity`, and `incompatible_confirmation_source`.

The repaired auditor:

- reconstructs regret from selected, baseline, and oracle outcomes
- rejects a selected candidate that was never evaluated
- compares expense, evaluation counts, denominators, campaign identity, quantity, protocol, and source fingerprints
- runs 32 mutation cases, each starting from a passing control
- exits unsuccessfully if any mandatory mutation survives

The previous reviewer fixture, selecting candidate B after evaluating only candidate A, is now rejected with `unevaluated_selection` and a non-empty findings list.
