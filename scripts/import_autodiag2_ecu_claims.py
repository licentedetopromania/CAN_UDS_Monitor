#!/usr/bin/env python3
import argparse
import hashlib
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "data/vehicle_ecu/catalog.sqlite3"
SOURCE = Path("/tmp/autodiag2-ad_database.sqlite")


def js(value):
    return json.dumps(value, ensure_ascii=False, default=str)


def main():
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--dry-run", action="store_true")
    group.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    src = sqlite3.connect(f"file:{SOURCE}?mode=ro", uri=True)
    src.row_factory = sqlite3.Row
    dst = sqlite3.connect(TARGET)
    dst.row_factory = sqlite3.Row
    dst.execute("PRAGMA foreign_keys=ON")

    counts = {
        "ecu_identifiers_added": 0,
        "conflict_claims_added": 0,
        "conflicts_without_mapping": 0,
    }

    try:
        dst.execute("BEGIN IMMEDIATE")

        source = dst.execute(
            "SELECT id FROM catalog_sources WHERE name='Autodiag2' LIMIT 1"
        ).fetchone()
        if not source:
            raise RuntimeError("Sursa Autodiag2 lipsește din catalog_sources.")
        source_id = source["id"]

        manufacturer_map = {
            r["id"]: r["name"]
            for r in src.execute("SELECT id, name FROM ad_manufacturer")
        }

        ecu_map = {}
        for r in src.execute("""
            SELECT e.id, e.manufacturer_id, e.model, e.type, e.mcu_id
            FROM ad_ecu e ORDER BY e.id
        """):
            supplier = manufacturer_map.get(r["manufacturer_id"], "Unknown")
            local = dst.execute("""
                SELECT id FROM ecu_definitions
                WHERE supplier=? AND model=?
            """, (supplier, r["model"])).fetchone()

            if not local:
                continue

            ecu_map[r["id"]] = local["id"]

            exists = dst.execute("""
                SELECT 1 FROM ecu_identifiers
                WHERE ecu_definition_id=? AND source_id=?
                  AND identifier_raw=? AND source_file=?
            """, (
                local["id"], source_id, r["model"],
                f"autodiag2://ecu-model/{r['id']}"
            )).fetchone()

            if not exists:
                dst.execute("""
                    INSERT INTO ecu_identifiers
                    (ecu_definition_id, source_id, identifier_raw,
                     supplier_raw, model_raw, source_file)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (
                    local["id"], source_id, r["model"], supplier,
                    r["model"], f"autodiag2://ecu-model/{r['id']}"
                ))
                counts["ecu_identifiers_added"] += 1

        mcu_map = {}
        for r in src.execute("""
            SELECT id, manufacturer_id, model FROM ad_mcu ORDER BY id
        """):
            manufacturer = manufacturer_map.get(
                r["manufacturer_id"], "Unknown"
            )
            local = dst.execute("""
                SELECT id FROM mcu_definitions
                WHERE manufacturer=? AND model=?
            """, (manufacturer, r["model"])).fetchone()
            if local:
                mcu_map[r["id"]] = local["id"]

        conflicts = src.execute("""
            SELECT id, entity_type, entity_id, field
            FROM ad_conflict ORDER BY id
        """).fetchall()

        for conflict in conflicts:
            entity_type = conflict["entity_type"]
            external_id = conflict["entity_id"]
            field = conflict["field"]

            if entity_type == "ecu":
                local_id = ecu_map.get(external_id)
                subject = "ecu"
            elif entity_type == "mcu":
                local_id = mcu_map.get(external_id)
                subject = "mcu"
            else:
                local_id = None
                subject = entity_type

            if local_id is None:
                counts["conflicts_without_mapping"] += 1
                continue

            values = src.execute("""
                SELECT cv.id, cv.value_text, cv.ref_entity_type,
                       cv.ref_entity_id, ev.text
                FROM ad_conflict_value cv
                LEFT JOIN ad_conflict_value_evidence cve
                    ON cve.conflict_value_id=cv.id
                LEFT JOIN ad_evidence ev ON ev.id=cve.evidence_id
                WHERE cv.conflict_id=?
                ORDER BY cv.id
            """, (conflict["id"],)).fetchall()

            distinct_values = set()
            for v in values:
                if v["value_text"] is not None:
                    value = v["value_text"]
                else:
                    value = (
                        f"ref:{v['ref_entity_type']}:{v['ref_entity_id']}"
                    )
                distinct_values.add(value)

            status = "conflicting" if len(distinct_values) > 1 else "source_reported"

            for v in values:
                if v["value_text"] is not None:
                    value_raw = v["value_text"]
                elif v["ref_entity_type"] == "mcu":
                    value_raw = f"ref:mcu:{v['ref_entity_id']}"
                else:
                    value_raw = (
                        f"ref:{v['ref_entity_type']}:{v['ref_entity_id']}"
                    )

                evidence_url = v["text"]
                source_file = (
                    f"autodiag2://conflict/{conflict['id']}"
                    f"/value/{v['id']}"
                )

                exists = dst.execute("""
                    SELECT 1 FROM catalog_claims
                    WHERE subject_type=? AND subject_id=?
                      AND property=? AND source_id=? AND source_file=?
                """, (
                    subject, local_id, field, source_id, source_file
                )).fetchone()

                if exists:
                    continue

                raw = {
                    "autodiag2_conflict_id": conflict["id"],
                    "autodiag2_conflict_value_id": v["id"],
                    "external_entity_id": external_id,
                    "value_text": v["value_text"],
                    "ref_entity_type": v["ref_entity_type"],
                    "ref_entity_id": v["ref_entity_id"],
                    "evidence": evidence_url,
                }

                dst.execute("""
                    INSERT INTO catalog_claims
                    (subject_type, subject_id, property, value_raw,
                     source_id, source_file, evidence_url, status, raw_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    subject, local_id, field, value_raw,
                    source_id, source_file, evidence_url,
                    status, js(raw)
                ))
                counts["conflict_claims_added"] += 1

        if args.dry_run:
            dst.rollback()
            print("SIMULARE — modificările au fost anulate.")
        else:
            dst.commit()
            print("IMPORT CONFIRMAT.")

        for key, value in counts.items():
            print(f"{key}: {value}")

    except Exception:
        dst.rollback()
        raise
    finally:
        src.close()
        dst.close()


if __name__ == "__main__":
    main()
