# H2D observation

The observer reads Home Assistant through the existing credential file. It cannot pause, cancel, or start a print.

Lifecycle states are `DISCONNECTED`, `IDLE`, `PREPARING`, `PRINTING`, `PAUSED`, `FINISHING`, `COMPLETED`, `FAILED`, `CANCELLED`, and `UNKNOWN`. Progress at 100 percent does not mean the print succeeded. A disconnect does not mean the print failed.

Job association uses the sliced-file checksum first. A file name alone is not enough when two prepared files share it.

Job state comes from the H2D print-status, progress, filename, and time sensors in Home Assistant. Timelapse is ignored because the printer has no SD card. A finish state is printer-reported completion, not a confirmed physical success. The gcode path inside the printer is often a generic plate file, so the task name is only a probable association.
