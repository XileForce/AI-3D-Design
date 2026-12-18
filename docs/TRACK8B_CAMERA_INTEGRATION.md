# Camera integration

Automatic capture is implemented as a policy and a retention cleaner. It is not running against the printer.

The H2D camera entity is stored in the local credentials file as `camera_entity_id`. The observer only requests an entity whose id starts with `camera.` and contains `h2d`. It does not scan other household cameras. A snapshot uses the existing Home Assistant token and is saved under `%APPDATA%\AI-3D-Design\observation\`.

Capture defaults: no idle snapshots, one frame at start or pause or failure or completion, about every 30 seconds during first layers, and about every 3 minutes during ordinary printing. Confirmed and annotated frames are kept when temporary frames expire. Nothing is uploaded.
