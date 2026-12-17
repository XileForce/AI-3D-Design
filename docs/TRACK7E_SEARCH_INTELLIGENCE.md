# Track 7E search intelligence

Algorithm version is `7e.ahm.1`. The Track 7D.2 router remains available as `AHM_TRACK7D2_VERSION`.

Hybrid on `rel_contoured_handle` did search. It did not stop at the baseline. It exhausted a generated candidate set whose selected fingerprint is not the APMS Standard fingerprint. Standard used 8 real trials and stopped on the trial budget. Hybrid used 6 real trials and stopped because its queue was empty.

`_interactions` still proposes the best observed single on each side of a pair. It now also reserves one trial, when the budget allows, for the next infill pattern at the best observed layer height. That is the case where each single change looks worse and the combination does not.

`layer_time_prior` raises the expected savings for a part whose curved-surface fraction is at least 15% and whose baseline prediction is between 400s and 8000s. Very long sculptures and expensive slices stay on the existing expensive-mesh path, so a 45s dragon evaluation is still baseline-only.

Active historical influence is unchanged: off unless the caller enables it. The fresh with-history and without-history print totals were identical, so history did not explain the handle miss.
