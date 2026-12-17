# Track 7D.1 routing and learning

## Why baseline-only never ran in Track 7D

The router treated a short list of editable settings as enough reason to search. Expected savings were also scaled from the predicted print duration, so a long print looked valuable even when the mesh was expensive to slice and the available settings could not change the result. The dragon path was that case: about 78 extra preparation seconds and the same predicted print time.

The corrected rule is in `studio/optimizer/value.py`. It uses the measured baseline slice cost, a capped geometry prior, and the requested repetition count. The default support flag does not by itself suppress a flat-top layer-height check, and it does not by itself schedule a full candidate list.

On the fresh matrix the heavy organic sphere stayed on the verified baseline. Preparation overhead versus Track 6C was 2.6%.

## Why history retrieval was zero

`retrieve_historical_guidance` called `query_compatible_history` without the benchmark provenance. The default allow-list was `user_production`. The benchmark wrote `development_experiment`. Every record was rejected before similarity was computed.

Retrieval now takes the provenance of the history file being read. Material, nozzle, and strict support-free mismatches still reject a record. H2D profile names match as a family. A different objective does not create a warm start.

The fresh history-enabled arm read a snapshot built from the development fixtures and excluded the held-out names. 15 of 21 runs retrieved compatible rows. On the decorative relief panel, the history-enabled search selected a verified configuration predicted at 1,597 s; the history-disabled search on the same mesh stayed at 2,566 s.

## Overhang

Track 7D APMS Standard reached 1,457 s on the PLA overhang fixture. Track 7D.1 evaluated five fresh configurations, including the interaction expansion, and the verified result stayed at 1,492 s. The saving was not recovered. No fixture-specific exception was added.

## Quantity

Expected repetition changes the net-benefit test. The unit test `test_quantity_changes_the_search_budget_on_the_same_geometry` uses one mesh and shows a larger trial cap at 100 expected copies than at one copy. The fresh slicer matrix was single-copy.
