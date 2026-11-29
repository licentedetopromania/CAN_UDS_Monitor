"""Multi-brand DTC importer: dictionary, string values and records-list formats."""

import json
import sqlite3
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATABASE = PROJECT_ROOT / "data/vehicle_ecu/catalog.sqlite3"
DEFAULT_SOURCE_DIR = PROJECT_ROOT / "data/dtc"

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

def normalize_brand(filename, metadata=None):
    slug = Path(filename).stem.lower()
    if slug in ALIASES:
        return ALIASES[slug]
    return slug.replace("_", " ").upper()


def normalize_record(code, item, metadata):
    if isinstance(item, str):
        description = item.strip()
        record = {"description": description}
    elif isinstance(item, dict):
        record = item
        description = str(item.get("description") or "").strip()
    else:
        return None

    if not description:
        return None

    def text(value):
        if value is None:
            return None
        if isinstance(value, (list, dict)):
            return json.dumps(value, ensure_ascii=False)
        return str(value)

    recommendation = record.get("recommendation")
    if not recommendation:
        parts = []
        for field in ("causes", "repairs", "detection_condition"):
            value = record.get(field)
            if value:
                parts.append(f"{field}: {text(value)}")
        recommendation = "\n".join(parts) or None

    return {
        "code": str(code).strip().upper(),
        "description": description,
        "system": text(record.get("system") or record.get("subsystem")),
        "component": text(record.get("component") or record.get("category")),
        "severity": text(record.get("severity")),
        "recommendation": text(recommendation),
        "manufacturer": text(record.get("manufacturer") or metadata.get("manufacturer")),
        "source_name": text(record.get("source") or metadata.get("source")),
        "source_url": text(record.get("source_url") or record.get("reference")),
        "reference": text(record.get("reference")),
        "license": text(record.get("license") or metadata.get("license")),
        "notes": text(record.get("notes")),
        "raw_json": json.dumps(record, ensure_ascii=False),
    }


class DTCImporter:
    def __init__(self, database_path=DEFAULT_DATABASE, source_dir=DEFAULT_SOURCE_DIR):
        self.database_path = Path(database_path)
        self.source_dir = Path(source_dir)

    def import_all(self):
        if not self.database_path.is_file():
            raise FileNotFoundError(self.database_path)

        stats = {
            "processed": 0,
            "inserted_or_updated": 0,
            "empty": [],
            "skipped": [],
            "brands": {},
        }

        connection = sqlite3.connect(self.database_path)
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("BEGIN")

            for path in sorted(self.source_dir.glob("*.json")):
                filename = path.name.lower()

                if (
                    ".backup" in filename
                    or "before_import" in filename
                    or filename == "demo_uds.json"
                ):
                    continue

                try:
                    data = json.loads(path.read_text(encoding="utf-8-sig"))
                except Exception as exc:
                    stats["skipped"].append((path.name, str(exc)))
                    continue

                if not isinstance(data, dict):
                    stats["skipped"].append((path.name, "Root is not an object"))
                    continue

                metadata = data
                records = data.get("records")

                if isinstance(records, list):
                    entries = [
                        (item.get("code"), item)
                        for item in records
                        if isinstance(item, dict) and item.get("code")
                    ]
                else:
                    entries = [
                        (code, item)
                        for code, item in data.items()
                        if code not in {
                            "manufacturer", "source", "license",
                            "records", "metadata", "version"
                        }
                    ]

                if not entries:
                    stats["empty"].append(path.name)
                    continue

                brand = normalize_brand(path.name, metadata)
                source_file = path.resolve().relative_to(PROJECT_ROOT.resolve()).as_posix()
                file_count = 0

                for code, item in entries:
                    normalized = normalize_record(code, item, metadata)
                    if normalized is None:
                        continue

                    values = (
                        brand,
                        normalized["code"],
                        normalized["description"],
                        normalized["system"],
                        normalized["component"],
                        normalized["severity"],
                        normalized["recommendation"],
                        normalized["manufacturer"],
                        normalized["source_name"],
                        source_file,
                        normalized["source_url"],
                        normalized["reference"],
                        normalized["license"],
                        normalized["notes"],
                        normalized["raw_json"],
                    )

                    connection.execute("""
                        INSERT INTO dtc_definitions (
                            brand, code, description, system, component,
                            severity, recommendation, manufacturer,
                            source_name, source_file, source_url,
                            reference, license, notes, raw_json
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(brand, code, source_file)
                        DO UPDATE SET
                            description=COALESCE(excluded.description, dtc_definitions.description),
                            system=COALESCE(excluded.system, dtc_definitions.system),
                            component=COALESCE(excluded.component, dtc_definitions.component),
                            severity=COALESCE(excluded.severity, dtc_definitions.severity),
                            recommendation=COALESCE(excluded.recommendation, dtc_definitions.recommendation),
                            manufacturer=COALESCE(excluded.manufacturer, dtc_definitions.manufacturer),
                            source_name=COALESCE(excluded.source_name, dtc_definitions.source_name),
                            source_url=COALESCE(excluded.source_url, dtc_definitions.source_url),
                            reference=COALESCE(excluded.reference, dtc_definitions.reference),
                            license=COALESCE(excluded.license, dtc_definitions.license),
                            notes=COALESCE(excluded.notes, dtc_definitions.notes),
                            raw_json=excluded.raw_json,
                            imported_at=CURRENT_TIMESTAMP
                    """, values)

                    file_count += 1
                    stats["processed"] += 1

                if file_count:
                    stats["brands"][brand] = (
                        stats["brands"].get(brand, 0) + file_count
                    )

            connection.commit()
            stats["inserted_or_updated"] = connection.execute(
                "SELECT COUNT(*) FROM dtc_definitions"
            ).fetchone()[0]

        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

        return stats


if __name__ == "__main__":
    result = DTCImporter().import_all()

    print("TOTAL DTC IN DATABASE:", result["inserted_or_updated"])
    print("RECORDS PROCESSED:", result["processed"])
    print("BRANDS WITH DATA:", len(result["brands"]))

    for brand, count in sorted(result["brands"].items()):
        print(f"  {brand}: {count}")

    print("\nEMPTY SOURCES:", len(result["empty"]))
    for filename in result["empty"]:
        print("  ", filename)

    print("\nSKIPPED SOURCES:", len(result["skipped"]))
    for filename, reason in result["skipped"]:
        print(f"  {filename}: {reason}")
