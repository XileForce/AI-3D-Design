# Track 8B

Track 8B adds read-only print observation, local image checks, and stricter physical-print identity on top of Track 8A.

What is implemented:

- A sliced-file checksum that does not match a saved version is a conflict. It does not fall through to a geometry match.
- Geometry-only matches do not copy manufacturing settings.
- The same feedback text for two occurrence ids stays two prints. Repeating a submission id is idempotent.
- Printer observation is read-only. The viewer button "Check printer" does not start or stop a job.
- Home Assistant on this machine is configured and returned a live H2D connection. The normalized telemetry does not yet include job progress, so automatic print detection is not operational.
- No camera entity is configured. Automatic capture is not live.
- Visual inspection does usability checks. Model weights were not loaded.
- The RTX 5080 reports about 16 GB VRAM. Inference was deferred.

Enable monitoring later with `python -m studio.cli observe status` while the studio is running. To validate the next real print, start it yourself in Bambu Studio, then use Check printer. Do not expect a confirmed physical success until you record it.
