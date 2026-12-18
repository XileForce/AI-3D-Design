# Track 7E.2B

Population accounting now separates the preregistered seed range from a requested `--limit`. A limited manifest cannot be labeled complete. `benchmarks/track7e2/population.py` rebuilds the expected population from `experimental_protocol.json`.

The 12,000-instance development, validation, and held-out sweeps were not run. This workstation was in use, so bulk synthetic search and Bambu Studio campaigns stayed deferred. Track 6C remains the production default. Historical influence stays off.

Geometry-aware proposals are in `studio/optimizer/generator.py`. They are legal candidates only. They are not sliced settings and they do not change the production engine.
