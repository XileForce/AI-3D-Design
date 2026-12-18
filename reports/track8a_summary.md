# Track 8A summary

Track 8A stores physical print feedback on this computer. It does not start a print or change calibration.

## Behavior

- A note can be saved from the viewer or `studio.cli experience`.
- The current publication is not assumed. An exact sliced-file checksum or an explicit version is required before manufacturing settings are copied onto the note.
- Photographs stay local. A bad checksum is not treated as intact.
- Measurements use measured minus nominal. Diametral clearance is socket minus peg.
- Advice names possible causes and missing evidence. It does not present a confirmed cause.
- Slicer verification does not count as a physical success.
- Synthetic rows cannot enter the production store.

## Checks

`tests/test_track8a.py`: 14 passed.

Browser check on a temporary viewer: a Good rating and the sentence about a slightly tight peg were saved. The history line said the version was not identified. The advice asked for peg and socket measurements and said printer settings were not changed.

## Performance

Synthetic temporary databases, not production history:

| Records | Registration | Indexed query | Advice retrieval | Export |
|---:|---:|---:|---:|---:|
| 100 | 0.008 s | 0.002 s | 0.004 s | 0.022 s |
| 1,000 | 0.046 s | 0.002 s | 0.005 s | 0.035 s |
| 10,000 | 0.492 s | 0.002 s | 0.013 s | 0.177 s |

The project query uses `idx_prints_project`. All 10,000 synthetic rows were excluded from advice.

## Limits

No physical print was made. The advice is not evidence that a recommendation works. Vision weights were not downloaded. HEIC works only if the installed image library can decode it.
