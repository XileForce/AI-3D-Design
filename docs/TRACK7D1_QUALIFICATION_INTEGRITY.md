# Track 7D.1 qualification integrity

Track 7D's promotion file set eight mandatory counts to the constant `0` and treated that as a pass. `studio/optimizer/qualification.py` replaces that report.

## What a gate returns

Each gate returns `PASS`, `FAIL`, `UNKNOWN`, or `NOT_APPLICABLE`. The result records the population, the counts, the expected condition, the observed condition, and a fingerprint of the evidence that was actually read. A missing key is `UNKNOWN`. An empty mandatory population is `UNKNOWN`. `NOT_APPLICABLE` is used only when the population genuinely does not contain that situation, and the reason is stored on the result.

The optimizer's `verified=True` flag is not accepted as a gate. The qualification function never receives the desired status as an argument.

## Fault injection

`tests/test_track7d1.py` builds one valid evidence bundle, then breaks one field at a time: support settings, toolpath acceptance, calibration, artifact checksum, mock execution labeled real, launch reconciliation, ineligible history, print dispatch, replay mismatch, interrupted publication, and dropped user requirements. Each broken bundle fails qualification. An empty bundle is entirely `UNKNOWN` and cannot promote Hybrid.

## Print dispatch

`blocked_print_dispatch()` raises before any network or printer call. The workstation benchmark records that exception as the dispatch probe. It does not send a print.

## What this does not prove

A passing gate proves the recorded evidence matched the condition. It does not prove dimensional accuracy, strength, or surface quality of a physical part.
