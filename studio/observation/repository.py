"""Durable local repository for observation sessions, alerts, and transitions."""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any

from studio.observation.evidence import _atomic_write_json, ensure_session_dirs


class ObservationRepository:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.sessions_index = self.root / "sessions.json"
        self.alerts_path = self.root / "alerts.jsonl"

    def new_occurrence(
        self,
        *,
        task_name: str | None = None,
        gcode_filename: str | None = None,
        sliced_artifact_sha256: str | None = None,
        design_revision_id: str | None = None,
        association_confidence: str = "UNASSOCIATED",
        state: str = "UNKNOWN",
        now: float | None = None,
    ) -> dict[str, Any]:
        ts = time.time() if now is None else now
        occ_id = f"occ-{time.strftime('%Y%m%dT%H%M%S', time.gmtime(ts))}-{uuid.uuid4().hex[:8]}"
        session_dir = ensure_session_dirs(self.root, occ_id)
        session = {
            "occurrence_id": occ_id,
            "created_at": ts,
            "updated_at": ts,
            "task_name": task_name,
            "gcode_filename": gcode_filename,
            "sliced_artifact_sha256": sliced_artifact_sha256,
            "design_revision_id": design_revision_id,
            "association_confidence": association_confidence,
            "state": state,
            "frame_count": 0,
            "keyframe_count": 0,
            "inspection_count": 0,
            "printer_reported_complete": False,
            "confirmed_physical_success": False,
            "transitions": [],
        }
        _atomic_write_json(session_dir / "session.json", session)
        index = self._load_index()
        index["sessions"].append({
            "occurrence_id": occ_id,
            "created_at": ts,
            "task_name": task_name,
            "association_confidence": association_confidence,
            "state": state,
        })
        index["active_occurrence_id"] = occ_id
        _atomic_write_json(self.sessions_index, index)
        return session

    def get_session(self, occurrence_id: str) -> dict[str, Any] | None:
        path = self.root / occurrence_id / "session.json"
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return data if isinstance(data, dict) else None

    def save_session(self, session: dict[str, Any]) -> None:
        occ_id = str(session["occurrence_id"])
        session["updated_at"] = time.time()
        session_dir = ensure_session_dirs(self.root, occ_id)
        _atomic_write_json(session_dir / "session.json", session)
        index = self._load_index()
        found = False
        for row in index["sessions"]:
            if row.get("occurrence_id") == occ_id:
                row["state"] = session.get("state")
                row["task_name"] = session.get("task_name")
                row["updated_at"] = session["updated_at"]
                row["association_confidence"] = session.get("association_confidence")
                found = True
                break
        if not found:
            index["sessions"].append({
                "occurrence_id": occ_id,
                "created_at": session.get("created_at"),
                "updated_at": session["updated_at"],
                "task_name": session.get("task_name"),
                "state": session.get("state"),
                "association_confidence": session.get("association_confidence"),
            })
        _atomic_write_json(self.sessions_index, index)

    def active_session(self) -> dict[str, Any] | None:
        index = self._load_index()
        occ_id = index.get("active_occurrence_id")
        if occ_id:
            return self.get_session(str(occ_id))
        return None

    def list_sessions(self, *, limit: int = 50) -> list[dict[str, Any]]:
        index = self._load_index()
        rows = list(index.get("sessions") or [])
        rows.sort(key=lambda r: float(r.get("created_at") or 0), reverse=True)
        out = []
        for row in rows[: max(1, int(limit))]:
            detail = self.get_session(str(row.get("occurrence_id")))
            out.append(detail or row)
        return out

    def list_frames(self, occurrence_id: str, *, limit: int = 100) -> list[dict[str, Any]]:
        idx_path = self.root / occurrence_id / "frames_index.jsonl"
        if not idx_path.is_file():
            return []
        rows = []
        for line in idx_path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        rows.sort(key=lambda r: float(r.get("epoch") or 0), reverse=True)
        return rows[: max(1, int(limit))]

    def list_inspections(self, occurrence_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        folder = self.root / occurrence_id / "inspections"
        if not folder.is_dir():
            return []
        rows = []
        for path in sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[: max(1, int(limit))]:
            try:
                rows.append(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError):
                continue
        return rows

    def record_alert(self, alert: dict[str, Any], *, cooldown_s: float = 300.0) -> dict[str, Any]:
        """Deduplicate advisory alerts within cooldown window."""
        now = time.time()
        key = (alert.get("occurrence_id"), alert.get("category"), alert.get("fusion_state"))
        existing = self.list_alerts(limit=50)
        for row in existing:
            rkey = (row.get("occurrence_id"), row.get("category"), row.get("fusion_state"))
            if rkey == key and not row.get("acknowledged") and (now - float(row.get("created_at") or 0)) < cooldown_s:
                return {"recorded": False, "deduplicated": True, "alert": row}
        entry = {
            "alert_id": f"alt-{uuid.uuid4().hex[:10]}",
            "created_at": now,
            "acknowledged": False,
            "false_positive": False,
            "advisory_only": True,
            "printer_intervention": False,
            **alert,
        }
        try:
            with self.alerts_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, sort_keys=True, default=str) + "\n")
        except OSError:
            return {"recorded": False, "reason": "write_error"}
        return {"recorded": True, "deduplicated": False, "alert": entry}

    def list_alerts(self, *, limit: int = 50) -> list[dict[str, Any]]:
        if not self.alerts_path.is_file():
            return []
        rows = []
        for line in self.alerts_path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        rows.sort(key=lambda r: float(r.get("created_at") or 0), reverse=True)
        return rows[: max(1, int(limit))]

    def acknowledge_alert(self, alert_id: str, *, false_positive: bool = False) -> dict[str, Any]:
        rows = self.list_alerts(limit=500)
        updated = None
        for row in rows:
            if row.get("alert_id") == alert_id:
                row["acknowledged"] = True
                row["acknowledged_at"] = time.time()
                row["false_positive"] = bool(false_positive)
                updated = row
                break
        if updated is None:
            return {"ok": False, "reason": "alert_not_found"}
        tmp = self.alerts_path.with_suffix(".jsonl.tmp")
        tmp.write_text("".join(json.dumps(r, sort_keys=True, default=str) + "\n" for r in reversed(rows)), encoding="utf-8")
        tmp.replace(self.alerts_path)
        return {"ok": True, "alert": updated}

    def _load_index(self) -> dict[str, Any]:
        if not self.sessions_index.is_file():
            return {"sessions": [], "active_occurrence_id": None}
        try:
            data = json.loads(self.sessions_index.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {"sessions": [], "active_occurrence_id": None}
        if not isinstance(data, dict):
            return {"sessions": [], "active_occurrence_id": None}
        data.setdefault("sessions", [])
        return data
