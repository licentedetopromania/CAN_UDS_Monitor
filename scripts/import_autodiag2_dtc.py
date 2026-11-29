#!/usr/bin/env python3
import argparse
import hashlib
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "data/vehicle_ecu/catalog.sqlite3"
SOURCE = ROOT / "data/external_sources/autodiag2.sqlite"
SOURCE_URL = "https://github.com/autodiag2/database"
LICENSE = "ODbL-1.0 / DbCL-1.0"


def dump(value):
    return json.dumps(value, ensure_ascii=False, default=str)


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    if not TARGET.exists() or not SOURCE.exists():
        raise SystemExit("Nu găsesc una dintre bazele SQLite.")

    digest = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    src = sqlite3.connect(f"file:{SOURCE}?mode=ro", uri=True)
    dst = sqlite3.connect(TARGET)
    dst.row_factory = sqlite3.Row
    dst.execute("PRAGMA foreign_keys=ON")

    try:
        dst.execute("BEGIN IMMEDIATE")

        source_key = f"autodiag2:official-sqlite:{digest}"

        dst.execute(
            """INSERT OR IGNORE INTO dtc_sources
               (source_key, file_path, sha256, source_name,
                manufacturer_slug, record_count, imported_at)
               VALUES (?, ?, ?, 'Autodiag2', NULL, 0, CURRENT_TIMESTAMP)""",
            (source_key, str(SOURCE), digest),
        )

        source_row = dst.execute(
            "SELECT id FROM dtc_sources WHERE source_key=?",
            (source_key,),
        ).fetchone()

        if source_row is None:
            raise RuntimeError(
                f"Nu s-a putut identifica sursa Autodiag2: {source_key}"
            )

        source_id = source_row["id"]
        print(f"Autodiag2 source_id: {source_id}")

        dtcs = src.execute("""
            SELECT d.id, d.ecu_id, d.code, d.definition, d.description,
                   d.mil, d.created, d.updated, d.detection_condition,
                   d.causes, d.repairs, e.model, em.name, e.type
            FROM ad_dtc d
            LEFT JOIN ad_ecu e ON e.id=d.ecu_id
            LEFT JOIN ad_manufacturer em ON em.id=e.manufacturer_id
            ORDER BY d.id
        """).fetchall()

        inserted = 0
        updated_count = 0
        skipped = 0

        existing_by_source_file = {
            item[1]: item[0]
            for item in dst.execute(
                "SELECT id, source_file FROM dtc_definitions WHERE source_id=?",
                (source_id,),
            )
        }

        evidence_by_dtc = {}
        for item in src.execute("""
            SELECT de.dtc_id, ev.text
            FROM ad_dtc_evidence de
            JOIN ad_evidence ev ON ev.id=de.evidence_id
            ORDER BY ev.id
        """):
            evidence_by_dtc.setdefault(item[0], []).append(item[1])

        protocols_by_dtc = {}
        for item in src.execute("""
            SELECT l.dtc_id, p.name
            FROM ad_dtc_protocol_link l
            JOIN ad_diag_protocol p ON p.id=l.protocol_id
        """):
            protocols_by_dtc.setdefault(item[0], []).append(item[1])

        standards_by_dtc = {}
        for item in src.execute("""
            SELECT l.dtc_id, st.name
            FROM ad_dtc_standard_link l
            JOIN ad_dtc_standard st ON st.id=l.standard_id
        """):
            standards_by_dtc.setdefault(item[0], []).append(item[1])

        for row in dtcs:
            (
                dtc_id, ecu_id, code, definition, description,
                mil, created, updated, detection, causes, repairs,
                ecu_model, ecu_supplier, ecu_type
            ) = row

            if not code:
                skipped += 1
                continue

            text = (definition or description or "").strip()
            if not text:
                text = f"DTC {code} — definiție indisponibilă"

            evidence = evidence_by_dtc.get(dtc_id, [])
            protocols = protocols_by_dtc.get(dtc_id, [])
            standards = standards_by_dtc.get(dtc_id, [])

            raw = {
                "autodiag2_dtc_id": dtc_id,
                "autodiag2_ecu_id": ecu_id,
                "ecu_supplier": ecu_supplier,
                "ecu_model": ecu_model,
                "ecu_type": ecu_type,
                "definition": definition,
                "description": description,
                "mil": mil,
                "detection_condition": detection,
                "causes": causes,
                "repairs": repairs,
                "protocols": protocols,
                "standards": standards,
                "created": created,
                "updated": updated,
                "evidence": evidence,
            }

            source_file = f"autodiag2.sqlite#dtc_id={dtc_id}"

            vehicle_brands = {
                "acura", "audi", "bmw", "cadillac", "chevrolet",
                "chrysler", "dodge", "fiat", "ford", "gmc", "honda",
                "hyundai", "infiniti", "isuzu", "jaguar", "jeep",
                "kia", "landrover", "lexus", "mazda", "mercedes-benz",
                "mini", "mitsubishi", "nissan", "ram", "saab",
                "subaru", "toyota", "volkswagen",
            }

            supplier_key = (ecu_supplier or "").strip().casefold()
            model_key = (ecu_model or "").strip().casefold()

            if supplier_key == "generic" and model_key in vehicle_brands:
                brand = model_key.upper()
            else:
                brand = "Autodiag2"

            recommendation = (
                repairs if isinstance(repairs, str) else dump(repairs)
            )
            source_url = evidence[0] if evidence else SOURCE_URL
            notes = (
                f"ECU: {ecu_model or 'necunoscut'}; "
                f"tip: {ecu_type or 'nespecificat'}; "
                f"protocol: {', '.join(protocols) or 'nespecificat'}"
            )
            raw_json = dump(raw)

            existing_id = existing_by_source_file.get(source_file)

            if existing_id is not None:
                dst.execute("""
                    UPDATE dtc_definitions
                    SET brand=?,
                        code=?,
                        description=?,
                        recommendation=?,
                        manufacturer=?,
                        source_name=?,
                        source_url=?,
                        license=?,
                        notes=?,
                        raw_json=?
                    WHERE id=?
                """, (
                    brand, code, text, recommendation, ecu_supplier,
                    "Autodiag2", source_url, LICENSE, notes, raw_json,
                    existing_id,
                ))
                updated_count += 1
            else:
                dst.execute("""
                    INSERT INTO dtc_definitions
                    (brand, code, description, recommendation, manufacturer,
                     source_name, source_file, source_url, license, notes,
                     raw_json, source_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    brand, code, text, recommendation, ecu_supplier,
                    "Autodiag2", source_file, source_url, LICENSE, notes,
                    raw_json, source_id,
                ))
                inserted += 1

        dst.execute("""
            UPDATE dtc_sources
            SET record_count=(
                SELECT COUNT(*)
                FROM dtc_definitions
                WHERE source_id=?
            ),
            imported_at=CURRENT_TIMESTAMP
            WHERE id=?
        """, (source_id, source_id))

        if args.dry_run:
            dst.rollback()
            print("\nSIMULARE — nicio modificare salvată.")
        else:
            dst.commit()
            print("\nIMPORT CONFIRMAT.")

        print(f"DTC-uri în sursa Autodiag2: {len(dtcs)}")
        print(f"Înregistrări noi: {inserted}")
        print(f"Înregistrări actualizate: {updated_count}")
        print(f"Înregistrări fără cod: {skipped}")
        print(f"Dovezi asociate disponibile: {sum(1 for r in dtcs)}")

    except Exception:
        dst.rollback()
        raise
    finally:
        src.close()
        dst.close()


if __name__ == "__main__":
    main()
