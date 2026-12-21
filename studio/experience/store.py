"""SQLite store for physical print experience. User history stays outside the git repo."""

from __future__ import annotations

import base64
import hashlib
import json
import sqlite3
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from studio.experience.schema import (
    EXPORT_TABLES,
    FORMAT_NAME,
    SCHEMA_VERSION,
    ExperienceError,
    ExperienceStorageError,
)

MIGRATIONS: dict[int, str] = {
    1: """
    CREATE TABLE IF NOT EXISTS printer_snapshots (
      printer_snapshot_id TEXT PRIMARY KEY,
      schema_version INTEGER NOT NULL,
      printer_profile TEXT,
      firmware_version TEXT,
      build_plate TEXT,
      nozzle_layout_json TEXT NOT NULL DEFAULT '{}',
      maintenance_notes TEXT,
      created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS material_snapshots (
      material_snapshot_id TEXT PRIMARY KEY,
      schema_version INTEGER NOT NULL,
      material_family TEXT,
      manufacturer TEXT,
      product_line TEXT,
      variant TEXT,
      color TEXT,
      spool_id TEXT,
      lot TEXT,
      profile_id TEXT,
      drying_state TEXT,
      drying_history_json TEXT,
      storage_conditions TEXT,
      opened_on TEXT,
      moisture_concern TEXT,
      condition_notes TEXT,
      created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS environment_snapshots (
      environment_snapshot_id TEXT PRIMARY KEY,
      schema_version INTEGER NOT NULL,
      ambient_temperature_c REAL,
      relative_humidity_pct REAL,
      chamber_temperature_c REAL,
      chamber_humidity_pct REAL,
      build_plate_cleanliness TEXT,
      adhesion_treatment TEXT,
      enclosure_state TEXT,
      draft_exposure TEXT,
      filament_drying_history TEXT,
      created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS manufacturing_snapshots (
      manufacturing_snapshot_id TEXT PRIMARY KEY,
      schema_version INTEGER NOT NULL,
      engine TEXT,
      configuration_version TEXT,
      printer_profile TEXT,
      process_profile TEXT,
      material_profile TEXT,
      settings_json TEXT NOT NULL DEFAULT '[]',
      estimated_duration_s REAL,
      estimated_filament_g REAL,
      applied_settings_verified INTEGER,
      toolpath_json TEXT,
      quality_contract_json TEXT,
      configuration_fingerprint TEXT,
      quality_contract_fingerprint TEXT,
      created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS physical_prints (
      physical_print_id TEXT PRIMARY KEY,
      schema_version INTEGER NOT NULL,
      project_id TEXT,
      design_revision_id TEXT,
      manufacturing_revision_id TEXT,
      geometry_sha256 TEXT,
      sliced_artifact_sha256 TEXT,
      configuration_fingerprint TEXT,
      quality_contract_fingerprint TEXT,
      printer_snapshot_id TEXT REFERENCES printer_snapshots(printer_snapshot_id),
      material_snapshot_id TEXT REFERENCES material_snapshots(material_snapshot_id),
      environment_snapshot_id TEXT REFERENCES environment_snapshots(environment_snapshot_id),
      manufacturing_snapshot_id TEXT REFERENCES manufacturing_snapshots(manufacturing_snapshot_id),
      attempt_number INTEGER,
      started_at REAL,
      completed_at REAL,
      outcome_status TEXT,
      evidence_provenance TEXT,
      identity_level TEXT,
      identity_json TEXT,
      inherited_manufacturing INTEGER NOT NULL DEFAULT 0,
      synthetic INTEGER NOT NULL DEFAULT 0,
      created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS print_attempts (
      attempt_id TEXT PRIMARY KEY,
      physical_print_id TEXT NOT NULL REFERENCES physical_prints(physical_print_id) ON DELETE CASCADE,
      attempt_number INTEGER NOT NULL,
      status TEXT NOT NULL,
      started_at REAL,
      completed_at REAL,
      synthetic INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS physical_outcomes (
      outcome_id TEXT PRIMARY KEY,
      attempt_id TEXT NOT NULL REFERENCES print_attempts(attempt_id) ON DELETE CASCADE,
      evidence_state TEXT NOT NULL,
      quick_rating TEXT,
      user_satisfaction INTEGER,
      print_completed INTEGER,
      original_text TEXT,
      notes TEXT,
      feedback_fingerprint TEXT,
      counts_toward_learning INTEGER NOT NULL DEFAULT 0,
      created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS user_assessments (
      assessment_id TEXT PRIMARY KEY,
      attempt_id TEXT NOT NULL REFERENCES print_attempts(attempt_id) ON DELETE CASCADE,
      source TEXT NOT NULL,
      evidence_state TEXT NOT NULL,
      rating TEXT,
      fit_class TEXT,
      body_json TEXT NOT NULL DEFAULT '{}',
      created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS defect_observations (
      observation_id TEXT PRIMARY KEY,
      attempt_id TEXT NOT NULL REFERENCES print_attempts(attempt_id) ON DELETE CASCADE,
      defect_code TEXT NOT NULL,
      severity TEXT NOT NULL,
      evidence_state TEXT NOT NULL,
      source TEXT NOT NULL,
      original_wording TEXT,
      location_json TEXT NOT NULL DEFAULT '{}',
      created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS photographic_evidence (
      photo_id TEXT PRIMARY KEY,
      attempt_id TEXT NOT NULL REFERENCES print_attempts(attempt_id) ON DELETE CASCADE,
      sha256 TEXT NOT NULL,
      relative_path TEXT NOT NULL,
      thumb_path TEXT,
      display_path TEXT,
      format TEXT,
      width INTEGER,
      height INTEGER,
      file_width INTEGER,
      file_height INTEGER,
      display_name TEXT,
      average_hash TEXT,
      quality_json TEXT NOT NULL DEFAULT '{}',
      viewpoint TEXT,
      component_id TEXT,
      description TEXT,
      scale_reference INTEGER NOT NULL DEFAULT 0,
      captured_at REAL,
      imported_at REAL NOT NULL,
      synthetic INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS annotations (
      annotation_id TEXT PRIMARY KEY,
      photo_id TEXT NOT NULL REFERENCES photographic_evidence(photo_id) ON DELETE CASCADE,
      kind TEXT NOT NULL,
      geometry_json TEXT NOT NULL,
      defect_code TEXT,
      severity TEXT,
      component_id TEXT,
      comment TEXT,
      created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS dimensional_measurements (
      measurement_id TEXT PRIMARY KEY,
      attempt_id TEXT NOT NULL REFERENCES print_attempts(attempt_id) ON DELETE CASCADE,
      feature_id TEXT,
      component_id TEXT,
      measurement_type TEXT,
      nominal_mm REAL,
      measured_mm REAL,
      measurement_uncertainty_mm REAL,
      instrument_type TEXT,
      measurement_method TEXT,
      measurement_direction TEXT,
      location TEXT,
      repeat_number INTEGER,
      analysis_json TEXT NOT NULL DEFAULT '{}',
      observed_at REAL,
      created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS diagnostic_hypotheses (
      hypothesis_id TEXT PRIMARY KEY,
      attempt_id TEXT NOT NULL REFERENCES print_attempts(attempt_id) ON DELETE CASCADE,
      body_json TEXT NOT NULL,
      confirmed INTEGER NOT NULL DEFAULT 0,
      created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS corrective_actions (
      action_id TEXT PRIMARY KEY,
      attempt_id TEXT NOT NULL REFERENCES print_attempts(attempt_id) ON DELETE CASCADE,
      category TEXT NOT NULL,
      summary TEXT NOT NULL,
      reasoning TEXT,
      expected_improvement TEXT,
      disadvantages TEXT,
      status TEXT NOT NULL,
      implementation_evidence TEXT,
      follow_attempt_id TEXT,
      automatic INTEGER NOT NULL DEFAULT 0,
      created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS follow_up_comparisons (
      comparison_id TEXT PRIMARY KEY,
      earlier_attempt_id TEXT NOT NULL REFERENCES print_attempts(attempt_id) ON DELETE CASCADE,
      later_attempt_id TEXT NOT NULL REFERENCES print_attempts(attempt_id) ON DELETE CASCADE,
      body_json TEXT NOT NULL,
      created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS evidence_records (
      evidence_id TEXT PRIMARY KEY,
      evidence_type TEXT NOT NULL,
      attempt_id TEXT REFERENCES print_attempts(attempt_id) ON DELETE CASCADE,
      payload_json TEXT NOT NULL DEFAULT '{}',
      counts_as_physical_success INTEGER NOT NULL DEFAULT 0,
      created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS learning_recommendations (
      recommendation_id TEXT PRIMARY KEY,
      attempt_id TEXT REFERENCES print_attempts(attempt_id) ON DELETE CASCADE,
      text TEXT,
      evidence_class TEXT,
      strength TEXT,
      statistics_json TEXT NOT NULL DEFAULT '{}',
      automatic_override INTEGER NOT NULL DEFAULT 0,
      created_at REAL NOT NULL,
      synthetic INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX IF NOT EXISTS idx_prints_project ON physical_prints(project_id);
    CREATE INDEX IF NOT EXISTS idx_prints_sliced ON physical_prints(sliced_artifact_sha256);
    CREATE INDEX IF NOT EXISTS idx_prints_geometry ON physical_prints(geometry_sha256);
    CREATE INDEX IF NOT EXISTS idx_prints_synthetic_project ON physical_prints(synthetic, project_id);
    CREATE INDEX IF NOT EXISTS idx_materials_family ON material_snapshots(material_family);
    CREATE INDEX IF NOT EXISTS idx_defects_code ON defect_observations(defect_code);
    CREATE INDEX IF NOT EXISTS idx_photos_sha ON photographic_evidence(sha256);
    CREATE INDEX IF NOT EXISTS idx_outcomes_fingerprint ON physical_outcomes(feedback_fingerprint);
    INSERT INTO schema_migrations(version, applied_at)
      SELECT 1, strftime('%s','now') WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version = 1);
    """,
    2: """
    ALTER TABLE learning_recommendations ADD COLUMN evidence_basis_json TEXT;
    ALTER TABLE learning_recommendations ADD COLUMN advisory_only INTEGER NOT NULL DEFAULT 1;
    INSERT INTO schema_migrations(version, applied_at)
      SELECT 2, strftime('%s','now') WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version = 2);
    """,
    3: """
    ALTER TABLE physical_prints ADD COLUMN occurrence_id TEXT;
    ALTER TABLE physical_prints ADD COLUMN association_confidence TEXT;
    ALTER TABLE physical_outcomes ADD COLUMN submission_id TEXT;
    CREATE INDEX IF NOT EXISTS idx_outcomes_submission ON physical_outcomes(submission_id);
    INSERT INTO schema_migrations(version, applied_at)
      SELECT 3, strftime('%s','now') WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version = 3);
    """,
}


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def apply_migrations(conn: sqlite3.Connection, target: int = SCHEMA_VERSION) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
          version INTEGER PRIMARY KEY,
          applied_at REAL NOT NULL
        )
        """
    )
    conn.execute("BEGIN IMMEDIATE")
    current = int(conn.execute("PRAGMA user_version").fetchone()[0])
    while current < target:
        current += 1
        script = MIGRATIONS.get(current)
        if script is None:
            raise ExperienceStorageError(f"Missing experience schema migration {current}.")
        for statement in script.split(";"):
            sql = statement.strip()
            if not sql:
                continue
            try:
                conn.execute(sql)
            except sqlite3.OperationalError as exc:
                if "duplicate column name" not in str(exc).lower():
                    raise
        conn.execute(f"PRAGMA user_version = {current}")
    conn.commit()


def _json(value: Any) -> str:
    return json.dumps(value if value is not None else {}, sort_keys=True, default=str)


class ExperienceStore:
    def __init__(self, root: Path | str, *, profile: str = "production") -> None:
        self.root = Path(root)
        self.profile = profile
        self.db_path = self.root / "experience.sqlite"
        self.attachments = self.root / "attachments"
        self.root.mkdir(parents=True, exist_ok=True)
        self.attachments.mkdir(parents=True, exist_ok=True)
        self._migrate()

    def _migrate(self) -> None:
        conn = sqlite3.connect(self.db_path)
        try:
            apply_migrations(conn, SCHEMA_VERSION)
        except sqlite3.DatabaseError as exc:
            raise ExperienceStorageError("The experience database could not be read. It was not modified.") from exc
        finally:
            conn.close()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def read(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        conn = self.connect()
        try:
            return [dict(row) for row in conn.execute(sql, params)]
        finally:
            conn.close()

    def one(self, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        rows = self.read(sql, params)
        return rows[0] if rows else None

    def explain(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        return self.read(f"EXPLAIN QUERY PLAN {sql}", params)

    def insert(self, conn: sqlite3.Connection, table: str, row: dict[str, Any]) -> None:
        if table not in EXPORT_TABLES:
            raise ExperienceStorageError("Unknown experience table.")
        if self.profile == "production" and row.get("synthetic"):
            raise ExperienceError("Synthetic records cannot enter the production experience store.")
        columns = list(row)
        sql = f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)})"
        conn.execute(sql, [row[column] for column in columns])

    def write_original(self, digest: str, extension: str, data: bytes) -> str:
        relative = f"originals/{digest[:2]}/{digest}.{extension}"
        path = self.safe_attachment(relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise ExperienceStorageError("An existing photograph does not match its checksum.")
            return relative
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_bytes(data)
        observed = hashlib.sha256(temporary.read_bytes()).hexdigest()
        if observed != digest:
            temporary.unlink(missing_ok=True)
            raise ExperienceStorageError("The photograph failed a checksum check and was not kept.")
        temporary.replace(path)
        return relative

    def safe_attachment(self, relative: str) -> Path:
        parts = Path(relative).parts
        if not relative or Path(relative).is_absolute() or ".." in parts:
            raise ExperienceStorageError("Attachment path is not allowed.")
        root = self.attachments.resolve()
        target = (root / relative).resolve()
        if not target.is_relative_to(root):
            raise ExperienceStorageError("Attachment path is not allowed.")
        return target

    def verify_photo(self, photo_id: str) -> dict[str, Any]:
        row = self.one("SELECT * FROM photographic_evidence WHERE photo_id = ?", (photo_id,))
        if row is None:
            return {"intact": False, "reason": "missing_record"}
        path = self.safe_attachment(str(row["relative_path"]))
        if not path.is_file():
            return {"intact": False, "reason": "missing_file", "photo_id": photo_id}
        observed = hashlib.sha256(path.read_bytes()).hexdigest()
        intact = observed == row["sha256"]
        return {"intact": intact, "reason": None if intact else "checksum_mismatch", "photo_id": photo_id, "sha256": observed}

    def find_occurrence_print(self, occurrence_id: str | None) -> dict[str, Any] | None:
        if not occurrence_id:
            return None
        rows = self.read(
            """
            SELECT p.physical_print_id, a.attempt_id, o.outcome_id, o.quick_rating, o.original_text,
                   o.submission_id, o.feedback_fingerprint, o.created_at
            FROM physical_prints p
            JOIN print_attempts a ON a.physical_print_id = p.physical_print_id
            LEFT JOIN physical_outcomes o ON o.attempt_id = a.attempt_id
            WHERE p.occurrence_id = ?
            ORDER BY o.created_at DESC, o.outcome_id DESC
            """,
            (occurrence_id,),
        )
        return rows[0] if rows else None

    def occurrence_print_count(self, occurrence_id: str) -> int:
        row = self.one(
            "SELECT COUNT(*) AS n FROM physical_prints WHERE occurrence_id = ?",
            (occurrence_id,),
        )
        return int((row or {}).get("n") or 0)

    def find_occurrence_feedback(self, occurrence_id: str | None) -> dict[str, Any] | None:
        if not occurrence_id:
            return None
        return self.one(
            """
            SELECT o.outcome_id, o.attempt_id, o.quick_rating, o.submission_id, o.created_at,
                   a.physical_print_id, p.occurrence_id
            FROM physical_outcomes o
            JOIN print_attempts a ON a.attempt_id = o.attempt_id
            JOIN physical_prints p ON p.physical_print_id = a.physical_print_id
            WHERE p.occurrence_id = ?
            ORDER BY o.created_at DESC
            LIMIT 1
            """,
            (occurrence_id,),
        )

    def find_submission(self, submission_id: str | None) -> dict[str, Any] | None:
        if not submission_id:
            return None
        return self.one(
            """
            SELECT o.outcome_id, o.attempt_id, a.physical_print_id
            FROM physical_outcomes o
            JOIN print_attempts a ON a.attempt_id = o.attempt_id
            WHERE o.submission_id = ?
            LIMIT 1
            """,
            (submission_id,),
        )

    def find_feedback(self, *, project_id: str | None, fingerprint: str, sliced_artifact_sha256: str | None) -> dict[str, Any] | None:
        rows = self.read(
            """
            SELECT o.outcome_id, o.attempt_id, a.physical_print_id, p.identity_level
            FROM physical_outcomes o
            JOIN print_attempts a ON a.attempt_id = o.attempt_id
            JOIN physical_prints p ON p.physical_print_id = a.physical_print_id
            WHERE o.feedback_fingerprint = ?
              AND (? IS NULL OR p.project_id = ?)
              AND (? IS NULL OR p.sliced_artifact_sha256 = ?)
            ORDER BY o.created_at DESC
            LIMIT 1
            """,
            (fingerprint, project_id, project_id, sliced_artifact_sha256, sliced_artifact_sha256),
        )
        return rows[0] if rows else None

    def attempt_count(self, *, sliced_artifact_sha256: str | None, design_revision_id: str | None, project_id: str | None) -> int:
        if sliced_artifact_sha256:
            row = self.one(
                "SELECT COUNT(*) AS n FROM physical_prints WHERE sliced_artifact_sha256 = ? AND synthetic = 0",
                (sliced_artifact_sha256,),
            )
        elif design_revision_id:
            row = self.one(
                """
                SELECT COUNT(*) AS n FROM physical_prints
                WHERE design_revision_id = ? AND (? IS NULL OR project_id = ?) AND synthetic = 0
                """,
                (design_revision_id, project_id, project_id),
            )
        else:
            return 1
        return int(row["n"] if row else 0) + 1

    def bundle(self, attempt_id: str) -> dict[str, Any] | None:
        attempt = self.one("SELECT * FROM print_attempts WHERE attempt_id = ?", (attempt_id,))
        if attempt is None:
            return None
        printed = self.one("SELECT * FROM physical_prints WHERE physical_print_id = ?", (attempt["physical_print_id"],))
        if printed is None:
            return None
        material = self.one("SELECT * FROM material_snapshots WHERE material_snapshot_id = ?", (printed["material_snapshot_id"],)) if printed.get("material_snapshot_id") else None
        printer = self.one("SELECT * FROM printer_snapshots WHERE printer_snapshot_id = ?", (printed["printer_snapshot_id"],)) if printed.get("printer_snapshot_id") else None
        manufacturing = self.one(
            "SELECT * FROM manufacturing_snapshots WHERE manufacturing_snapshot_id = ?",
            (printed["manufacturing_snapshot_id"],),
        ) if printed.get("manufacturing_snapshot_id") else None
        settings, corrupt = self._settings(manufacturing)
        warnings: list[str] = []
        if manufacturing and not corrupt:
            try:
                toolpath = json.loads(manufacturing.get("toolpath_json") or "{}")
                warnings = [str(item) for item in toolpath.get("geometry_warnings") or []]
            except json.JSONDecodeError:
                warnings = []
        outcome = self.one(
            "SELECT * FROM physical_outcomes WHERE attempt_id = ? ORDER BY created_at DESC LIMIT 1",
            (attempt_id,),
        )
        return {
            "attempt": attempt,
            "print": printed,
            "outcome": outcome,
            "material_family": None if material is None else material.get("material_family"),
            "material_variant": None if material is None else material.get("variant"),
            "spool_id": None if material is None else material.get("spool_id"),
            "printer_profile": None if printer is None else printer.get("printer_profile"),
            "nozzle_mm": self._nozzle(printer),
            "calibration_id": None if material is None else material.get("profile_id"),
            "geometry_sha256": printed.get("geometry_sha256"),
            "settings": settings,
            "settings_corrupt": corrupt,
            "geometry_warnings": warnings,
            "defects": self.read("SELECT * FROM defect_observations WHERE attempt_id = ?", (attempt_id,)),
            "measurements": self.read("SELECT * FROM dimensional_measurements WHERE attempt_id = ?", (attempt_id,)),
            "photos": self.read(
                "SELECT photo_id, sha256, width, height, viewpoint, component_id, quality_json, scale_reference, relative_path FROM photographic_evidence WHERE attempt_id = ?",
                (attempt_id,),
            ),
            "actual_duration_s": None,
            "actual_material_g": None,
            "synthetic": bool(printed.get("synthetic")),
        }

    def _settings(self, manufacturing: dict[str, Any] | None) -> tuple[list[dict[str, Any]], bool]:
        if not manufacturing:
            return [], False
        try:
            parsed = json.loads(manufacturing.get("settings_json") or "[]")
        except json.JSONDecodeError:
            return [], True
        if not isinstance(parsed, list):
            return [], True
        return [item for item in parsed if isinstance(item, dict)], False

    def _nozzle(self, printer: dict[str, Any] | None) -> float | None:
        if not printer:
            return None
        try:
            layout = json.loads(printer.get("nozzle_layout_json") or "{}")
        except json.JSONDecodeError:
            return None
        value = layout.get("diameter_mm")
        return float(value) if isinstance(value, (int, float)) else None

    def history(self, *, project_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        params: list[Any] = []
        where = "WHERE p.synthetic = 0"
        if self.profile != "production":
            where = "WHERE 1 = 1"
        if project_id:
            where += " AND p.project_id = ?"
            params.append(project_id)
        params.append(int(limit))
        return self.read(
            f"""
            SELECT p.physical_print_id, p.project_id, p.design_revision_id, p.manufacturing_revision_id,
                   p.identity_level, p.outcome_status, p.created_at, p.synthetic, p.geometry_sha256,
                   a.attempt_id, m.material_family, m.variant AS material_variant,
                   o.quick_rating, o.original_text, o.evidence_state
            FROM physical_prints p
            JOIN print_attempts a ON a.physical_print_id = p.physical_print_id
            LEFT JOIN material_snapshots m ON m.material_snapshot_id = p.material_snapshot_id
            LEFT JOIN physical_outcomes o ON o.attempt_id = a.attempt_id
            {where}
            ORDER BY p.created_at DESC
            LIMIT ?
            """,
            tuple(params),
        )

    def experience_rows(self, *, include_synthetic: bool = False) -> list[dict[str, Any]]:
        synthetic_clause = "" if include_synthetic else "WHERE p.synthetic = 0"
        prints = self.read(
            f"""
            SELECT p.physical_print_id, p.geometry_sha256, p.synthetic, p.project_id,
                   a.attempt_id, m.material_family, m.variant AS material_variant, m.spool_id, m.profile_id AS calibration_id,
                   r.printer_profile, r.nozzle_layout_json
            FROM physical_prints p
            JOIN print_attempts a ON a.physical_print_id = p.physical_print_id
            LEFT JOIN material_snapshots m ON m.material_snapshot_id = p.material_snapshot_id
            LEFT JOIN printer_snapshots r ON r.printer_snapshot_id = p.printer_snapshot_id
            {synthetic_clause}
            """
        )
        defect_rows = self.read("SELECT attempt_id, defect_code FROM defect_observations")
        measure_rows = self.read(
            "SELECT attempt_id, nominal_mm, measured_mm FROM dimensional_measurements WHERE nominal_mm IS NOT NULL AND measured_mm IS NOT NULL"
        )
        defects_by_attempt: dict[str, list[str]] = {}
        for item in defect_rows:
            defects_by_attempt.setdefault(str(item["attempt_id"]), []).append(str(item["defect_code"]))
        errors_by_attempt: dict[str, list[float]] = {}
        for item in measure_rows:
            errors_by_attempt.setdefault(str(item["attempt_id"]), []).append(float(item["measured_mm"]) - float(item["nominal_mm"]))
        rows = []
        for printed in prints:
            errors = errors_by_attempt.get(str(printed["attempt_id"]), [])
            nozzle = None
            try:
                nozzle = json.loads(printed.get("nozzle_layout_json") or "{}").get("diameter_mm")
            except json.JSONDecodeError:
                nozzle = None
            rows.append({
                "attempt_id": printed["attempt_id"],
                "geometry_sha256": printed.get("geometry_sha256"),
                "synthetic": bool(printed.get("synthetic")),
                "material_family": printed.get("material_family"),
                "material_variant": printed.get("material_variant"),
                "spool_id": printed.get("spool_id"),
                "calibration_id": printed.get("calibration_id"),
                "printer_profile": printed.get("printer_profile"),
                "nozzle_mm": nozzle,
                "defect_codes": defects_by_attempt.get(str(printed["attempt_id"]), []),
                "attempt_errors_mm": errors,
                "controlled": False,
            })
        return rows

    def learning_summary(self) -> dict[str, Any]:
        prints = self.one("SELECT COUNT(*) AS n FROM physical_prints WHERE synthetic = 0")
        successes = self.one(
            """
            SELECT COUNT(*) AS n
            FROM physical_outcomes o
            JOIN print_attempts a ON a.attempt_id = o.attempt_id
            JOIN physical_prints p ON p.physical_print_id = a.physical_print_id
            WHERE p.synthetic = 0 AND o.quick_rating IN ('excellent', 'good', 'acceptable') AND o.counts_toward_learning = 1
            """
        )
        slicer = self.one(
            "SELECT COUNT(*) AS n FROM evidence_records WHERE evidence_type = 'SLICER_VERIFICATION'"
        )
        counted = self.one(
            "SELECT COUNT(*) AS n FROM evidence_records WHERE evidence_type = 'SLICER_VERIFICATION' AND counts_as_physical_success = 1"
        )
        return {
            "physical_prints": int(prints["n"] if prints else 0),
            "physical_successes": int(successes["n"] if successes else 0),
            "slicer_checkpoints": int(slicer["n"] if slicer else 0),
            "slicer_checkpoints_counted_as_success": int(counted["n"] if counted else 0),
        }

    def note_slicer_checkpoint(self, report: dict[str, Any]) -> dict[str, Any]:
        evidence_id = new_id("ev")
        with self.transaction() as conn:
            self.insert(conn, "evidence_records", {
                "evidence_id": evidence_id,
                "evidence_type": "SLICER_VERIFICATION",
                "attempt_id": None,
                "payload_json": _json({
                    "sliced_3mf_sha256": report.get("sliced_3mf_sha256"),
                    "verified": report.get("verified"),
                    "note": "Slicer verification is not a physical print outcome.",
                }),
                "counts_as_physical_success": 0,
                "created_at": time.time(),
            })
        return {"evidence_id": evidence_id, "physical_outcome_created": False, "counts_as_physical_success": False}

    def delete_print(self, physical_print_id: str) -> dict[str, Any]:
        photos = self.read(
            """
            SELECT pe.relative_path, pe.thumb_path, pe.display_path, pe.sha256
            FROM photographic_evidence pe
            JOIN print_attempts a ON a.attempt_id = pe.attempt_id
            WHERE a.physical_print_id = ?
            """,
            (physical_print_id,),
        )
        with self.transaction() as conn:
            conn.execute("DELETE FROM physical_prints WHERE physical_print_id = ?", (physical_print_id,))
            for table, column in (
                ("printer_snapshots", "printer_snapshot_id"),
                ("material_snapshots", "material_snapshot_id"),
                ("environment_snapshots", "environment_snapshot_id"),
                ("manufacturing_snapshots", "manufacturing_snapshot_id"),
            ):
                conn.execute(
                    f"""
                    DELETE FROM {table}
                    WHERE NOT EXISTS (
                      SELECT 1 FROM physical_prints p WHERE p.{column} = {table}.{column}
                    )
                    """
                )
        removed = []
        for photo in photos:
            still = self.one("SELECT 1 AS n FROM photographic_evidence WHERE sha256 = ?", (photo["sha256"],))
            if still:
                continue
            for key in ("relative_path", "thumb_path", "display_path"):
                relative = photo.get(key)
                if not relative:
                    continue
                path = self.safe_attachment(str(relative))
                if path.is_file():
                    path.unlink()
                    removed.append(str(relative))
        return {"deleted": True, "physical_print_id": physical_print_id, "files_removed": removed}

    def export_document(self, *, include_attachments: bool = False) -> dict[str, Any]:
        tables: dict[str, list[dict[str, Any]]] = {}
        synthetic = False
        for name in EXPORT_TABLES:
            rows = self.read(f"SELECT * FROM {name}")
            if any(row.get("synthetic") for row in rows):
                synthetic = True
            tables[name] = rows
        if include_attachments:
            for row in tables["photographic_evidence"]:
                check = self.verify_photo(str(row["photo_id"]))
                row["attachment_intact"] = bool(check["intact"])
                if check["intact"]:
                    data = self.safe_attachment(str(row["relative_path"])).read_bytes()
                    row["bytes_base64"] = base64.b64encode(data).decode("ascii")
        return {
            "format": FORMAT_NAME,
            "schema_version": SCHEMA_VERSION,
            "exported_at": time.time(),
            "synthetic": synthetic,
            "tables": tables,
        }

    def import_document(self, document: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(document, dict) or document.get("format") != FORMAT_NAME:
            raise ExperienceError("This file is not an experience export.")
        version = document.get("schema_version")
        if version not in {1, 2, 3}:
            raise ExperienceError("Unsupported experience export version.")
        tables = document.get("tables")
        if not isinstance(tables, dict):
            raise ExperienceError("The export has no tables.")
        if self.profile == "production" and (document.get("synthetic") or _any_synthetic(tables)):
            raise ExperienceError("Synthetic records cannot enter the production experience store.")
        imported = 0
        with self.transaction() as conn:
            for name in EXPORT_TABLES:
                for row in tables.get(name) or []:
                    if not isinstance(row, dict):
                        raise ExperienceError(f"A {name} record is not an object.")
                    clean = {key: value for key, value in row.items() if key not in {"bytes_base64", "attachment_intact"}}
                    if name == "photographic_evidence" and row.get("bytes_base64"):
                        self._restore_attachment(row)
                    self.insert(conn, name, clean)
                    imported += 1
        return {"imported_rows": imported, "synthetic_rejected": False}

    def _restore_attachment(self, row: dict[str, Any]) -> None:
        data = base64.b64decode(str(row["bytes_base64"]))
        observed = hashlib.sha256(data).hexdigest()
        if observed != row.get("sha256"):
            raise ExperienceError("A photograph checksum does not match. The import was rejected.")
        self.write_original(observed, str(row.get("format") or "bin"), data)

    def corrupt_settings_for_test(self, manufacturing_snapshot_id: str) -> None:
        with self.transaction() as conn:
            conn.execute(
                "UPDATE manufacturing_snapshots SET settings_json = ?, applied_settings_verified = 0 WHERE manufacturing_snapshot_id = ?",
                ("{", manufacturing_snapshot_id),
            )

    def bulk_synthetic(self, count: int, *, geometries: int = 20) -> None:
        if self.profile == "production":
            raise ExperienceError("Synthetic records cannot enter the production experience store.")
        now = time.time()
        with self.transaction() as conn:
            for index in range(count):
                material_id = new_id("mat")
                print_id = new_id("pp")
                attempt_id = new_id("at")
                self.insert(conn, "material_snapshots", {
                    "material_snapshot_id": material_id,
                    "schema_version": SCHEMA_VERSION,
                    "material_family": "PETG" if index % 2 == 0 else "PLA",
                    "manufacturer": None,
                    "product_line": None,
                    "variant": "Generic PETG" if index % 2 == 0 else "PLA Basic",
                    "color": None,
                    "spool_id": f"spool-{index % 5}",
                    "lot": None,
                    "profile_id": None,
                    "drying_state": None,
                    "drying_history_json": None,
                    "storage_conditions": None,
                    "opened_on": None,
                    "moisture_concern": None,
                    "condition_notes": None,
                    "created_at": now,
                })
                self.insert(conn, "physical_prints", {
                    "physical_print_id": print_id,
                    "schema_version": SCHEMA_VERSION,
                    "project_id": f"synthetic-{index % geometries}",
                    "design_revision_id": f"rev-{index % geometries}",
                    "manufacturing_revision_id": None,
                    "geometry_sha256": f"geo-{index % geometries}",
                    "sliced_artifact_sha256": f"slice-{index}",
                    "configuration_fingerprint": None,
                    "quality_contract_fingerprint": None,
                    "printer_snapshot_id": None,
                    "material_snapshot_id": material_id,
                    "environment_snapshot_id": None,
                    "manufacturing_snapshot_id": None,
                    "attempt_number": 1,
                    "started_at": None,
                    "completed_at": None,
                    "outcome_status": "unknown",
                    "evidence_provenance": "synthetic",
                    "identity_level": "EXACT_MATCH",
                    "identity_json": "{}",
                    "inherited_manufacturing": 0,
                    "synthetic": 1,
                    "created_at": now + index / 1000,
                })
                self.insert(conn, "print_attempts", {
                    "attempt_id": attempt_id,
                    "physical_print_id": print_id,
                    "attempt_number": 1,
                    "status": "unknown",
                    "started_at": None,
                    "completed_at": None,
                    "synthetic": 1,
                })

    def run_rollback_probe(self, probe: Callable[[sqlite3.Connection], None]) -> None:
        with self.transaction() as conn:
            probe(conn)
            raise RuntimeError("forced rollback")


def _any_synthetic(tables: dict[str, Any]) -> bool:
    for rows in tables.values():
        if isinstance(rows, list) and any(isinstance(row, dict) and row.get("synthetic") for row in rows):
            return True
    return False


