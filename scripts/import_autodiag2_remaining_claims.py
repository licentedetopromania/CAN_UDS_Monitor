import argparse
import json
import sqlite3
from pathlib import Path

SOURCE = "/tmp/autodiag2-ad_database.sqlite"
TARGET = "data/vehicle_ecu/catalog.sqlite3"

parser = argparse.ArgumentParser()
group = parser.add_mutually_exclusive_group(required=True)
group.add_argument("--dry-run", action="store_true")
group.add_argument("--apply", action="store_true")
args = parser.parse_args()

src = sqlite3.connect(f"file:{SOURCE}?mode=ro", uri=True)
src.row_factory = sqlite3.Row
dst = sqlite3.connect(TARGET)
dst.row_factory = sqlite3.Row

try:
    source_row = dst.execute(
        "SELECT id FROM catalog_sources WHERE name='Autodiag2' LIMIT 1"
    ).fetchone()
    if not source_row:
        raise RuntimeError("Sursa Autodiag2 nu există în catalog_sources.")
    source_id = source_row["id"]

    # Mapare versiuni: ID-ul upstream este păstrat în source_file.
    version_map = {
        int(r["source_file"].rsplit("/", 1)[-1]): r["vehicle_variant_id"]
        for r in dst.execute("""
            SELECT source_file, vehicle_variant_id
            FROM source_records
            WHERE source_file LIKE 'autodiag2://vehicle-version/%'
        """)
    }

    # Mapare motoare: marcă + cod motor.
    engine_map = {
        (str(r["namespace"] or "").casefold(),
         str(r["code"] or "").casefold()): r["id"]
        for r in dst.execute("""
            SELECT id, namespace, code FROM engine_definitions
        """)
    }

    manufacturers = {
        r["id"]: r["name"]
        for r in src.execute("SELECT id, name FROM ad_manufacturer")
    }

    conflicts = src.execute("""
        SELECT
            c.id AS conflict_id,
            c.entity_type,
            c.entity_id,
            c.field,
            v.id AS value_id,
            v.value_text,
            cve.evidence_id,
            ev.text AS evidence_text
        FROM ad_conflict c
        JOIN ad_conflict_value v ON v.conflict_id = c.id
        LEFT JOIN ad_conflict_value_evidence cve
            ON cve.conflict_value_id = v.id
        LEFT JOIN ad_evidence ev ON ev.id = cve.evidence_id
        WHERE
            (c.entity_type='vehicle_version'
             AND c.field IN ('year', 'version'))
            OR
            (c.entity_type='engine' AND c.field='fuel')
        ORDER BY c.id, v.id, cve.evidence_id
    """).fetchall()

    engine_rows = {
        r["id"]: r
        for r in src.execute("""
            SELECT id, manufacturer_id, code
            FROM ad_engine
        """)
    }

    conflict_status = {
        r["id"]: (
            "conflicting" if r["value_count"] > 1 else "source_reported"
        )
        for r in src.execute("""
            SELECT c.id, COUNT(DISTINCT v.value_text) AS value_count
            FROM ad_conflict c
            JOIN ad_conflict_value v ON v.conflict_id = c.id
            WHERE
                (c.entity_type='vehicle_version'
                 AND c.field IN ('year', 'version'))
                OR
                (c.entity_type='engine' AND c.field='fuel')
            GROUP BY c.id
        """)
    }

    prepared = []
    unmapped = []

    for r in conflicts:
        if r["entity_type"] == "vehicle_version":
            subject_type = "vehicle_variant"
            subject_id = version_map.get(int(r["entity_id"]))
        else:
            subject_type = "engine"
            engine = engine_rows.get(r["entity_id"])
            subject_id = None
            if engine:
                manufacturer = manufacturers.get(engine["manufacturer_id"], "")
                key = (
                    str(manufacturer).casefold(),
                    str(engine["code"] or "").casefold()
                )
                subject_id = engine_map.get(key)

        if subject_id is None:
            unmapped.append((r["entity_type"], r["entity_id"], r["field"]))
            continue

        evidence_id = r["evidence_id"]
        suffix = f"evidence/{evidence_id}" if evidence_id is not None else "no-evidence"
        source_file = (
            f"autodiag2://conflict/{r['conflict_id']}/"
            f"value/{r['value_id']}/{suffix}"
        )

        raw = {
            "source": "Autodiag2",
            "upstream_conflict_id": r["conflict_id"],
            "upstream_entity_type": r["entity_type"],
            "upstream_entity_id": r["entity_id"],
            "upstream_value_id": r["value_id"],
            "upstream_evidence_id": evidence_id,
            "upstream_field": r["field"],
            "evidence_text": r["evidence_text"],
            "license": "ODbL-1.0 / DbCL-1.0"
        }

        prepared.append((
            subject_type,
            subject_id,
            r["field"],
            r["value_text"],
            source_id,
            source_file,
            r["evidence_text"],
            conflict_status[r["conflict_id"]],
            json.dumps(raw, ensure_ascii=False)
        ))

    if unmapped:
        print(f"EROARE: {len(unmapped)} referințe fără mapare.")
        for item in unmapped[:20]:
            print("  ", item)
        raise RuntimeError("Import oprit; nu s-au aplicat modificări.")

    existing = {
        r["source_file"]
        for r in dst.execute("""
            SELECT source_file FROM catalog_claims
            WHERE source_id=?
              AND source_file LIKE 'autodiag2://conflict/%'
        """, (source_id,))
    }

    new_rows = [r for r in prepared if r[5] not in existing]

    print("SIMULARE IMPORT CLAIMS AUTODIAG2")
    print(f"Afirmații găsite: {len(prepared)}")
    print(f"Deja existente: {len(prepared) - len(new_rows)}")
    print(f"Noi: {len(new_rows)}")
    print(f"Mapări lipsă: {len(unmapped)}")

    for field in ("year", "version", "fuel"):
        count = sum(1 for r in new_rows if r[2] == field)
        print(f"{field}: {count}")

    if args.dry_run:
        dst.rollback()
        print("SIMULARE — modificările au fost anulate.")
    else:
        dst.executemany("""
            INSERT INTO catalog_claims (
                subject_type, subject_id, property, value_raw,
                source_id, source_file, evidence_url, status, raw_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, new_rows)
        dst.commit()
        print("IMPORT CONFIRMAT.")

except Exception:
    dst.rollback()
    raise
finally:
    src.close()
    dst.close()
