import hashlib
import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data" / "dtc"
DB_PATH = ROOT / "data" / "vehicle_ecu" / "catalog.sqlite3"

SKIP = {"demo_uds.json"}
GENERIC = {"standard_obd2", "standard_uds"}

def slug_from_file(path):
    return path.stem.lower().replace("-", "_")


ALIASES = {
    "alfa_romeo": "ALFA ROMEO",
    "aston_martin": "ASTON MARTIN",
    "land_rover": "LAND ROVER",
    "rolls_royce": "ROLLS-ROYCE",
    "standard_obd2": "STANDARD_OBD2",
    "standard_uds": "STANDARD_UDS",
    "ford_source": "FORD",
    "volkswagen_autodiag2": "VOLKSWAGEN",
}


def normalize_brand(path, metadata):
    slug = path.stem.lower()
    if slug in ALIASES:
        return ALIASES[slug]
    return slug.replace("_", " ").upper()

def normalize_code(value):
    return str(value).strip().upper()

def records_from_json(data):
    if isinstance(data, dict):
        # Format cu metadate la nivel superior și lista records.
        if isinstance(data.get("records"), list):
            for item in data["records"]:
                if isinstance(item, dict):
                    code = item.get("code") or item.get("dtc") or item.get("DTC")
                    if code:
                        yield code, item
            return

        # Formatul tradițional: codurile sunt cheile dicționarului.
        for code, item in data.items():
            if isinstance(item, dict):
                yield code, item
            elif isinstance(item, str):
                yield code, {"description": item}

    elif isinstance(data, list):
        for item in data:
            if isinstance(item, dict):
                code = item.get("code") or item.get("dtc") or item.get("DTC")
                if code:
                    yield code, item


def text_value(item, key):
    value = item.get(key)
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value).strip() or None

def main():
    if not DB_PATH.exists():
        raise SystemExit(f"Baza de date nu există: {DB_PATH}")

    files = sorted(
        p for p in DATA_DIR.glob("*.json")
        if p.name.lower() not in SKIP
        and not any(x in p.name.lower() for x in ("backup", "before_import"))
    )

    db = sqlite3.connect(DB_PATH)
    db.execute("PRAGMA foreign_keys = ON")

    db.executescript("""
        CREATE TABLE IF NOT EXISTS dtc_sources (
            id INTEGER PRIMARY KEY,
            source_key TEXT NOT NULL UNIQUE,
            file_path TEXT NOT NULL,
            sha256 TEXT NOT NULL,
            source_name TEXT,
            manufacturer_slug TEXT,
            record_count INTEGER NOT NULL DEFAULT 0,
            imported_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS dtc_definitions (
            id INTEGER PRIMARY KEY,
            source_id INTEGER NOT NULL,
            code TEXT NOT NULL,
            description TEXT,
            system TEXT,
            component TEXT,
            severity TEXT,
            recommendation TEXT,
            manufacturer TEXT,
            original_source TEXT,
            raw_json TEXT NOT NULL,
            FOREIGN KEY(source_id) REFERENCES dtc_sources(id)
                ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_dtc_code
            ON dtc_definitions(code);
        CREATE INDEX IF NOT EXISTS idx_dtc_manufacturer
            ON dtc_definitions(manufacturer);
        CREATE INDEX IF NOT EXISTS idx_dtc_system
            ON dtc_definitions(system);
    """)

    # Compatibilitate cu schema DTC deja existenta.
    columns = {
        row[1] for row in db.execute("PRAGMA table_info(dtc_definitions)")
    }
    if "source_id" not in columns:
        db.execute("ALTER TABLE dtc_definitions ADD COLUMN source_id INTEGER")


    total = 0
    imported_files = 0

    try:
        db.execute("BEGIN")
        for path in files:
            try:
                raw_bytes = path.read_bytes()
                data = json.loads(raw_bytes.decode("utf-8-sig"))
            except Exception as exc:
                print(f"IGNORAT {path.name}: {exc}")
                continue

            slug = slug_from_file(path)
            manufacturer_slug = None if slug in GENERIC else slug
            source_key = f"dtc:{slug}"
            digest = hashlib.sha256(raw_bytes).hexdigest()

            rows = []
            for code, item in records_from_json(data):
                code = normalize_code(code)
                if not re.fullmatch(r"[A-Z0-9]{3,8}", code):
                    continue

                rows.append((
                    code,
                    text_value(item, "description"),
                    text_value(item, "system"),
                    text_value(item, "component"),
                    text_value(item, "severity"),
                    text_value(item, "recommendation"),
                    text_value(item, "manufacturer"),
                    text_value(item, "source"),
                    json.dumps(item, ensure_ascii=False),
                ))

            relative_path = str(path.relative_to(ROOT))
            source_name = slug.replace("_", " ").title()

            db.execute("""
                INSERT INTO dtc_sources
                    (source_key, file_path, sha256, source_name,
                     manufacturer_slug, record_count, imported_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_key) DO UPDATE SET
                    file_path=excluded.file_path,
                    sha256=excluded.sha256,
                    source_name=excluded.source_name,
                    manufacturer_slug=excluded.manufacturer_slug,
                    record_count=excluded.record_count,
                    imported_at=excluded.imported_at
            """, (
                source_key, relative_path, digest, source_name,
                manufacturer_slug, len(rows), datetime.now().isoformat(timespec="seconds")
            ))

            source_id = db.execute(
                "SELECT id FROM dtc_sources WHERE source_key = ?",
                (source_key,)
            ).fetchone()[0]

            brand = normalize_brand(path, data)
            imported_at = datetime.now().isoformat(timespec="seconds")

            db.executemany("""
                INSERT INTO dtc_definitions
                    (source_id, brand, code, description, system, component,
                     severity, recommendation, manufacturer, source_name,
                     source_file, raw_json, imported_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(brand, code, source_file) DO UPDATE SET
                    source_id=COALESCE(dtc_definitions.source_id, excluded.source_id),
                    description=COALESCE(excluded.description, dtc_definitions.description),
                    system=COALESCE(excluded.system, dtc_definitions.system),
                    component=COALESCE(excluded.component, dtc_definitions.component),
                    severity=COALESCE(excluded.severity, dtc_definitions.severity),
                    recommendation=COALESCE(excluded.recommendation, dtc_definitions.recommendation),
                    manufacturer=COALESCE(excluded.manufacturer, dtc_definitions.manufacturer),
                    source_name=COALESCE(excluded.source_name, dtc_definitions.source_name),
                    raw_json=excluded.raw_json,
                    imported_at=excluded.imported_at
            """, [
                (
                    source_id,
                    brand,
                    row[0], row[1], row[2], row[3], row[4], row[5],
                    row[6], row[7], relative_path, row[8], imported_at
                )
                for row in rows
            ])

            total += len(rows)
            imported_files += 1
            print(f"OK {path.name}: {len(rows)} coduri")

        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    print("\nIMPORT DTC FINALIZAT")
    print(f"Fișiere importate: {imported_files}")
    print(f"Înregistrări DTC procesate: {total}")

if __name__ == "__main__":
    main()
