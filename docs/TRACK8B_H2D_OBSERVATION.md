# H2D observation

The observer reads Home Assistant through the existing credential file. It cannot pause, cancel, or start a print.

Lifecycle states are `DISCONNECTED`, `IDLE`, `PREPARING`, `PRINTING`, `PAUSED`, `FINISHING`, `COMPLETED`, `FAILED`, `CANCELLED`, and `UNKNOWN`. Progress at 100 percent does not mean the print succeeded. A disconnect does not mean the print failed.

Job association uses the sliced-file checksum first. A file name alone is not enough when two prepared files share it.

This session verified a live H2D connection (`connection_status: online`, model Bambu Lab H2D, telemetry not stale). Job state was not in the normalized telemetry, so the print state stays `UNKNOWN`.
