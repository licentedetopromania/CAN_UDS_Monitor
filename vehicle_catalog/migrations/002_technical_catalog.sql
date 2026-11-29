BEGIN IMMEDIATE;

CREATE TABLE engine_definitions (
    id INTEGER PRIMARY KEY,
    namespace TEXT NOT NULL DEFAULT '',
    code TEXT NOT NULL,
    name TEXT,
    fuel_type TEXT,
    raw_json TEXT,
    UNIQUE(namespace, code)
);

CREATE TABLE mcu_definitions (
    id INTEGER PRIMARY KEY,
    manufacturer TEXT NOT NULL,
    model TEXT NOT NULL,
    raw_json TEXT,
    UNIQUE(manufacturer, model)
);

CREATE TABLE ecu_definitions (
    id INTEGER PRIMARY KEY,
    supplier TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL,
    raw_json TEXT,
    UNIQUE(supplier, model)
);

CREATE TABLE ecu_identifiers (
    id INTEGER PRIMARY KEY,
    ecu_definition_id INTEGER NOT NULL,
    source_id INTEGER NOT NULL,
    identifier_raw TEXT NOT NULL,
    supplier_raw TEXT,
    model_raw TEXT,
    source_file TEXT,
    FOREIGN KEY (ecu_definition_id) REFERENCES ecu_definitions(id),
    FOREIGN KEY (source_id) REFERENCES catalog_sources(id)
);

CREATE INDEX idx_ecu_identifiers_definition
ON ecu_identifiers(ecu_definition_id);

CREATE TABLE engine_application_claims (
    id INTEGER PRIMARY KEY,
    configuration_id INTEGER NOT NULL,
    engine_definition_id INTEGER,
    engine_raw TEXT NOT NULL,
    source_record_id INTEGER NOT NULL,
    FOREIGN KEY (configuration_id)
        REFERENCES vehicle_configurations(id) ON DELETE CASCADE,
    FOREIGN KEY (engine_definition_id)
        REFERENCES engine_definitions(id),
    FOREIGN KEY (source_record_id)
        REFERENCES source_records(id) ON DELETE CASCADE
);

CREATE TABLE ecu_application_claims (
    id INTEGER PRIMARY KEY,
    configuration_id INTEGER NOT NULL,
    ecu_definition_id INTEGER NOT NULL,
    role_raw TEXT NOT NULL,
    identifier_raw TEXT NOT NULL,
    source_record_id INTEGER NOT NULL,
    raw_json TEXT,
    FOREIGN KEY (configuration_id)
        REFERENCES vehicle_configurations(id) ON DELETE CASCADE,
    FOREIGN KEY (ecu_definition_id)
        REFERENCES ecu_definitions(id),
    FOREIGN KEY (source_record_id)
        REFERENCES source_records(id) ON DELETE CASCADE
);

CREATE INDEX idx_ecu_application_configuration
ON ecu_application_claims(configuration_id);

CREATE INDEX idx_ecu_application_definition
ON ecu_application_claims(ecu_definition_id);

CREATE TABLE ecu_mcu_claims (
    id INTEGER PRIMARY KEY,
    ecu_definition_id INTEGER NOT NULL,
    mcu_definition_id INTEGER NOT NULL,
    source_id INTEGER,
    source_file TEXT,
    raw_json TEXT,
    FOREIGN KEY (ecu_definition_id) REFERENCES ecu_definitions(id),
    FOREIGN KEY (mcu_definition_id) REFERENCES mcu_definitions(id),
    FOREIGN KEY (source_id) REFERENCES catalog_sources(id)
);

CREATE TABLE catalog_claims (
    id INTEGER PRIMARY KEY,
    subject_type TEXT NOT NULL,
    subject_id INTEGER NOT NULL,
    property TEXT NOT NULL,
    value_raw TEXT,
    source_id INTEGER,
    source_file TEXT,
    evidence_url TEXT,
    status TEXT NOT NULL DEFAULT 'unreviewed',
    raw_json TEXT,
    FOREIGN KEY (source_id) REFERENCES catalog_sources(id)
);

CREATE INDEX idx_catalog_claims_subject
ON catalog_claims(subject_type, subject_id);

-- Importă definițiile ECU fără a include rolul în identitate.
INSERT INTO ecu_definitions (supplier, model)
SELECT DISTINCT COALESCE(supplier, ''), model
FROM ecu_units;

-- Păstrează identificatorii și proveniența sursei.
INSERT INTO ecu_identifiers (
    ecu_definition_id, source_id, identifier_raw,
    supplier_raw, model_raw, source_file
)
SELECT DISTINCT
    d.id,
    sr.source_id,
    CASE
        WHEN eu.supplier IS NULL OR eu.supplier = ''
        THEN eu.model
        ELSE eu.supplier || '/' || eu.model
    END,
    eu.supplier,
    eu.model,
    sr.source_file
FROM ecu_configuration_units ecu_link
JOIN ecu_units eu ON eu.id = ecu_link.ecu_unit_id
JOIN vehicle_configurations vc ON vc.id = ecu_link.configuration_id
JOIN source_records sr ON sr.id = vc.source_record_id
JOIN ecu_definitions d
  ON d.supplier = COALESCE(eu.supplier, '')
 AND d.model = eu.model;

-- Păstrează rolul declarat pentru fiecare aplicație.
INSERT INTO ecu_application_claims (
    configuration_id, ecu_definition_id, role_raw,
    identifier_raw, source_record_id
)
SELECT
    vc.id,
    d.id,
    eu.ecu_type,
    CASE
        WHEN eu.supplier IS NULL OR eu.supplier = ''
        THEN eu.model
        ELSE eu.supplier || '/' || eu.model
    END,
    vc.source_record_id
FROM ecu_configuration_units ecu_link
JOIN ecu_units eu ON eu.id = ecu_link.ecu_unit_id
JOIN vehicle_configurations vc ON vc.id = ecu_link.configuration_id
JOIN ecu_definitions d
  ON d.supplier = COALESCE(eu.supplier, '')
 AND d.model = eu.model;

-- Creează definiții candidate pentru motoare din valorile brute.
INSERT INTO engine_definitions (namespace, code)
SELECT DISTINCT
    CASE
        WHEN instr(engine_raw, '/') > 0
        THEN substr(engine_raw, 1, instr(engine_raw, '/') - 1)
        ELSE ''
    END,
    CASE
        WHEN instr(engine_raw, '/') > 0
        THEN substr(engine_raw, instr(engine_raw, '/') + 1)
        ELSE engine_raw
    END
FROM vehicle_configurations
WHERE engine_raw IS NOT NULL AND trim(engine_raw) <> '';

-- Păstrează valoarea originală și legătura cu configurația.
INSERT INTO engine_application_claims (
    configuration_id, engine_definition_id,
    engine_raw, source_record_id
)
SELECT
    vc.id,
    ed.id,
    vc.engine_raw,
    vc.source_record_id
FROM vehicle_configurations vc
JOIN engine_definitions ed
  ON ed.namespace = CASE
       WHEN instr(vc.engine_raw, '/') > 0
       THEN substr(vc.engine_raw, 1, instr(vc.engine_raw, '/') - 1)
       ELSE ''
     END
 AND ed.code = CASE
       WHEN instr(vc.engine_raw, '/') > 0
       THEN substr(vc.engine_raw, instr(vc.engine_raw, '/') + 1)
       ELSE vc.engine_raw
     END
WHERE vc.engine_raw IS NOT NULL AND trim(vc.engine_raw) <> '';

PRAGMA user_version = 2;
COMMIT;
