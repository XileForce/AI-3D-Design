# Camera integration

Automatic capture is implemented as a policy and a retention cleaner. It is not running against the printer.

The Home Assistant credentials do not name an H2D camera entity. The observer will not scan other household cameras. Until `camera_entity_id` is set in the local credentials file, camera status is `BLOCKED_DEPENDENCY`.

Capture defaults: no idle snapshots, one frame at start or pause or failure or completion, about every 30 seconds during first layers, and about every 3 minutes during ordinary printing. Confirmed and annotated frames are kept when temporary frames expire. Nothing is uploaded.
