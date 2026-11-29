BEGIN IMMEDIATE;

CREATE TABLE IF NOT EXISTS dtc_definitions (
    id INTEGER PRIMARY KEY,
    brand TEXT NOT NULL,
    code TEXT NOT NULL,
    description TEXT NOT NULL,
    system TEXT,
    component TEXT,
    severity TEXT,
    recommendation TEXT,
    manufacturer TEXT,
    source_name TEXT,
    source_file TEXT NOT NULL,
    source_url TEXT,
    reference TEXT,
    license TEXT,
    notes TEXT,
    raw_json TEXT NOT NULL,
    imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(brand, code, source_file)
);

CREATE INDEX IF NOT EXISTS idx_dtc_brand_code
    ON dtc_definitions(brand, code);

CREATE INDEX IF NOT EXISTS idx_dtc_system
    ON dtc_definitions(system);

CREATE INDEX IF NOT EXISTS idx_dtc_severity
    ON dtc_definitions(severity);

INSERT OR IGNORE INTO migration_history
    (version, migration_file, applied_at)
VALUES
    (3, '003_dtc_catalog.sql', CURRENT_TIMESTAMP);

PRAGMA user_version = 3;

COMMIT;
