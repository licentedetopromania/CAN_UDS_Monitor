"""SQLite storage and versioned migrations for the vehicle catalog."""

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


DEFAULT_DATABASE_PATH = (
    Path(__file__).resolve().parent.parent
    / "data"
    / "vehicle_ecu"
    / "catalog.sqlite3"
)

SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS catalog_sources (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    version TEXT,
    license TEXT,
    source_url TEXT,
    source_hash TEXT,
    imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(name, version)
);

CREATE TABLE IF NOT EXISTS manufacturers (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS vehicle_models (
    id INTEGER PRIMARY KEY,
    manufacturer_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    FOREIGN KEY (manufacturer_id) REFERENCES manufacturers(id),
    UNIQUE(manufacturer_id, name)
);

CREATE TABLE IF NOT EXISTS vehicle_variants (
    id INTEGER PRIMARY KEY,
    vehicle_model_id INTEGER NOT NULL,
    version TEXT,
    year_range_raw TEXT,
    created_at_source TEXT,
    updated_at_source TEXT,
    FOREIGN KEY (vehicle_model_id) REFERENCES vehicle_models(id)
);

CREATE INDEX IF NOT EXISTS idx_vehicle_variants_model
ON vehicle_variants(vehicle_model_id);

CREATE TABLE IF NOT EXISTS source_records (
    id INTEGER PRIMARY KEY,
    source_id INTEGER NOT NULL,
    manufacturer_id INTEGER NOT NULL,
    vehicle_model_id INTEGER NOT NULL,
    vehicle_variant_id INTEGER,
    source_file TEXT NOT NULL,
    version_file TEXT,
    raw_json TEXT NOT NULL,
    imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (source_id) REFERENCES catalog_sources(id),
    FOREIGN KEY (manufacturer_id) REFERENCES manufacturers(id),
    FOREIGN KEY (vehicle_model_id) REFERENCES vehicle_models(id),
    FOREIGN KEY (vehicle_variant_id) REFERENCES vehicle_variants(id),
    UNIQUE(source_id, source_file)
);

CREATE INDEX IF NOT EXISTS idx_source_records_model
ON source_records(vehicle_model_id);

CREATE INDEX IF NOT EXISTS idx_source_records_variant
ON source_records(vehicle_variant_id);

CREATE TABLE IF NOT EXISTS vehicle_configurations (
    id INTEGER PRIMARY KEY,
    source_record_id INTEGER NOT NULL,
    config_key TEXT NOT NULL,
    engine_raw TEXT,
    power_kw REAL,
    raw_json TEXT NOT NULL,
    FOREIGN KEY (source_record_id)
        REFERENCES source_records(id) ON DELETE CASCADE,
    UNIQUE(source_record_id, config_key)
);

CREATE INDEX IF NOT EXISTS idx_vehicle_configurations_record
ON vehicle_configurations(source_record_id);

CREATE TABLE IF NOT EXISTS ecu_units (
    id INTEGER PRIMARY KEY,
    ecu_type TEXT NOT NULL,
    supplier TEXT,
    model TEXT NOT NULL,
    UNIQUE(ecu_type, supplier, model)
);

CREATE TABLE IF NOT EXISTS ecu_configuration_units (
    id INTEGER PRIMARY KEY,
    configuration_id INTEGER NOT NULL,
    ecu_unit_id INTEGER NOT NULL,
    FOREIGN KEY (configuration_id)
        REFERENCES vehicle_configurations(id) ON DELETE CASCADE,
    FOREIGN KEY (ecu_unit_id) REFERENCES ecu_units(id),
    UNIQUE(configuration_id, ecu_unit_id)
);

CREATE INDEX IF NOT EXISTS idx_ecu_configuration_units_config
ON ecu_configuration_units(configuration_id);

CREATE INDEX IF NOT EXISTS idx_ecu_configuration_units_ecu
ON ecu_configuration_units(ecu_unit_id);

CREATE TABLE IF NOT EXISTS source_evidence (
    id INTEGER PRIMARY KEY,
    source_record_id INTEGER NOT NULL,
    url TEXT NOT NULL,
    FOREIGN KEY (source_record_id)
        REFERENCES source_records(id) ON DELETE CASCADE,
    UNIQUE(source_record_id, url)
);
"""


class CatalogDatabase:
    """Manages the SQLite database and its schema migrations."""

    def __init__(self, database_path=None):
        self.database_path = Path(
            database_path or DEFAULT_DATABASE_PATH
        )

    @contextmanager
    def connection(self):
        self.database_path.parent.mkdir(parents=True, exist_ok=True)

        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")

        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _backup_database(self, version):
        """Create a consistent SQLite backup using SQLite's backup API."""
        backup_dir = (
            self.database_path.parent
            / "backups"
            / "vehicle_catalog"
        )
        backup_dir.mkdir(parents=True, exist_ok=True)

        timestamp = datetime.now(timezone.utc).strftime(
            "%Y%m%dT%H%M%SZ"
        )
        backup_path = backup_dir / (
            f"catalog_v{version}_pre_migration_{timestamp}.sqlite3"
        )

        source = sqlite3.connect(self.database_path)
        destination = sqlite3.connect(backup_path)

        try:
            source.backup(destination)
        finally:
            destination.close()
            source.close()

        check = sqlite3.connect(backup_path)
        try:
            result = check.execute("PRAGMA integrity_check").fetchone()[0]
            if result != "ok":
                backup_path.unlink(missing_ok=True)
                raise RuntimeError(
                    f"Backup integrity check failed: {result}"
                )
        finally:
            check.close()

        return backup_path

    def _check_integrity(self, connection):
        result = connection.execute(
            "PRAGMA integrity_check"
        ).fetchone()[0]

        if result != "ok":
            raise RuntimeError(
                f"SQLite integrity check failed: {result}"
            )

        violations = connection.execute(
            "PRAGMA foreign_key_check"
        ).fetchall()

        if violations:
            raise RuntimeError(
                f"Foreign key violations detected: {len(violations)}"
            )

    def _apply_migration(self, connection, version):
        migration_file = (
            Path(__file__).resolve().parent
            / "migrations"
            / f"{version:03d}_technical_catalog.sql"
        )

        if not migration_file.is_file():
            raise RuntimeError(
                f"Missing migration file: {migration_file}"
            )

        script = migration_file.read_text(encoding="utf-8")
        connection.executescript(script)

        connection.execute(
            """
            INSERT INTO migration_history (
                version, migration_file, applied_at
            )
            VALUES (?, ?, CURRENT_TIMESTAMP)
            """,
            (version, migration_file.name)
        )
        connection.commit()

        self._check_integrity(connection)

    def initialize(self):
        """Create the initial schema and apply pending migrations."""
        self.database_path.parent.mkdir(parents=True, exist_ok=True)

        with self.connection() as connection:
            current_version = connection.execute(
                "PRAGMA user_version"
            ).fetchone()[0]

            if current_version > SCHEMA_VERSION:
                raise RuntimeError(
                    f"Database version {current_version} is newer "
                    f"than supported version {SCHEMA_VERSION}"
                )

            if current_version == 0:
                tables = connection.execute(
                    """
                    SELECT name FROM sqlite_master
                    WHERE type = 'table'
                      AND name NOT LIKE 'sqlite_%'
                    """
                ).fetchall()

                if tables:
                    raise RuntimeError(
                        "Unversioned database contains tables. "
                        "Refusing automatic schema modification."
                    )

                connection.executescript(SCHEMA)
                connection.execute("PRAGMA user_version = 1")
                connection.commit()
                current_version = 1

            connection.execute("""
                CREATE TABLE IF NOT EXISTS migration_history (
                    version INTEGER PRIMARY KEY,
                    migration_file TEXT NOT NULL,
                    applied_at TEXT NOT NULL
                )
            """)
            connection.commit()

            while current_version < SCHEMA_VERSION:
                next_version = current_version + 1

                backup_path = self._backup_database(current_version)
                try:
                    self._apply_migration(
                        connection, next_version
                    )
                except Exception:
                    connection.rollback()
                    raise RuntimeError(
                        f"Migration V{current_version} -> "
                        f"V{next_version} failed. "
                        f"Original database preserved. "
                        f"Backup: {backup_path}"
                    ) from None

                current_version = connection.execute(
                    "PRAGMA user_version"
                ).fetchone()[0]

                if current_version != next_version:
                    raise RuntimeError(
                        f"Migration did not set expected version "
                        f"{next_version}"
                    )

            self._check_integrity(connection)

    def get_schema_version(self):
        if not self.database_path.is_file():
            return 0

        with self.connection() as connection:
            return connection.execute(
                "PRAGMA user_version"
            ).fetchone()[0]

    def list_tables(self):
        if not self.database_path.is_file():
            return []

        with self.connection() as connection:
            rows = connection.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'table'
                  AND name NOT LIKE 'sqlite_%'
                ORDER BY name
                """
            ).fetchall()

        return [row["name"] for row in rows]
