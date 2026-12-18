"""One read-only H2D camera frame through Home Assistant. No other cameras are queried."""

from __future__ import annotations

import hashlib
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from studio.experience.photos import prepare_image
from studio.printer_intelligence import credentials_path, load_credentials

EXTERNAL_IMAGE_TRANSFERS = 0


def _camera_root() -> Path:
    return credentials_path().parent / "observation"


def capture_h2d_snapshot() -> dict:
    """Fetch the configured H2D camera. The image stays under the local AppData folder."""
    home = load_credentials().get("home_assistant")
    home = home if isinstance(home, dict) else {}
    entity = str(home.get("camera_entity_id") or "")
    base = str(home.get("base_url") or home.get("url") or "")
    token = str(home.get("token") or "")
    if not entity or not base or not token:
        return {"status": "BLOCKED_DEPENDENCY", "saved": False, "reason": "camera_not_configured"}
    if not entity.startswith("camera.") or "h2d" not in entity.lower():
        return {"status": "BLOCKED_DEPENDENCY", "saved": False, "reason": "camera_is_not_the_h2d"}
    url = base.rstrip("/") + "/api/camera_proxy/" + urllib.parse.quote(entity)
    request = urllib.request.Request(url, headers={"Authorization": "Bearer " + token})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            data = response.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {"status": "BLOCKED_DEPENDENCY", "saved": False, "reason": exc.__class__.__name__}
    if not data:
        return {"status": "BLOCKED_DEPENDENCY", "saved": False, "reason": "empty_frame"}
    try:
        prepared = prepare_image(data, filename="h2d-camera.jpg")
    except Exception as exc:
        return {"status": "BLOCKED_DEPENDENCY", "saved": False, "reason": exc.__class__.__name__, "defects_implied": False}
    root = _camera_root()
    root.mkdir(parents=True, exist_ok=True)
    target = root / "latest.jpg"
    temporary = target.with_suffix(".jpg.tmp")
    temporary.write_bytes(data)
    if hashlib.sha256(temporary.read_bytes()).hexdigest() != prepared["sha256"]:
        temporary.unlink(missing_ok=True)
        return {"status": "FAILED", "saved": False, "reason": "checksum_mismatch"}
    temporary.replace(target)
    return {
        "status": "LIVE_CAMERA_VERIFIED",
        "saved": True,
        "bytes": len(data),
        "width": prepared["width"],
        "height": prepared["height"],
        "sha256": prepared["sha256"],
        "limitations": prepared["quality"]["limitations"],
        "defects_implied": False,
        "transmitted_externally": EXTERNAL_IMAGE_TRANSFERS,
        "local_only": True,
    }
