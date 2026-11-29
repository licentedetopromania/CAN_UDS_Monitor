#!/usr/bin/env python3
"""Import Autodiag2 normalized SQLite data into the project's V2 catalog."""

import argparse
import hashlib
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "data/vehicle_ecu/catalog.sqlite3"
SOURCE = Path("/tmp/autodiag2-ad_database.sqlite")
SOURCE_URL = "https://github.com/autodiag2/database"
LICENSE = "ODbL-1.0 / DbCL-1.0"


def rows(db, sql, params=()):
    return db.execute(sql, params).fetchall()


def json_text(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def evidence_for(db, table, id_column, entity_id):
    return [
        row[0] for row in rows(
            db,
            f"""SELECT ev.text
                FROM {table} link
                JOIN ad_evidence ev ON ev.id=link.evidence_id
                WHERE link.{id_column}=?
                ORDER BY ev.id""",
            (entity_id,),
        )
    ]


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    if not TARGET.exists() or not SOURCE.exists():
        raise SystemExit("Lipsește baza proiectului sau baza Autodiag2.")

    digest = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    src = sqlite3.connect(f"file:{SOURCE}?mode=ro", uri=True)
    dst = sqlite3.connect(TARGET)
    dst.row_factory = sqlite3.Row
    dst.execute("PRAGMA foreign_keys=ON")

    counts = {
        "manufacturers": 0,
        "vehicle_models": 0,
        "vehicle_variants": 0,
        "source_records": 0,
        "configurations": 0,
        "engines": 0,
        "engine_claims": 0,
        "ecus": 0,
        "ecu_claims": 0,
        "mcus": 0,
        "ecu_mcu_claims": 0,
        "evidence": 0,
    }

    try:
        dst.execute("BEGIN IMMEDIATE")

        source_row = dst.execute(
            "SELECT id FROM catalog_sources WHERE name='Autodiag2' "
            "ORDER BY id LIMIT 1"
        ).fetchone()

        if source_row:
            source_id = source_row["id"]
            dst.execute(
                """UPDATE catalog_sources
                   SET license=?, source_url=?, source_hash=?
                   WHERE id=?""",
                (LICENSE, SOURCE_URL, digest, source_id),
            )
        else:
            cur = dst.execute(
                """INSERT INTO catalog_sources
                   (name, version, license, source_url, source_hash)
                   VALUES (?, ?, ?, ?, ?)""",
                ("Autodiag2", "official-sqlite", LICENSE, SOURCE_URL, digest),
            )
            source_id = cur.lastrowid

        manufacturer_ids = {}
        for mid, name in rows(
            src, "SELECT id, name FROM ad_manufacturer ORDER BY id"
        ):
            found = dst.execute(
                "SELECT id FROM manufacturers WHERE name=? COLLATE NOCASE",
                (name,),
            ).fetchone()
            if found:
                local_id = found[0]
            else:
                cur = dst.execute(
                    "INSERT INTO manufacturers(name) VALUES (?)", (name,)
                )
                local_id = cur.lastrowid
            manufacturer_ids[mid] = local_id
            counts["manufacturers"] += 1

        model_ids = {}
        for vid, manufacturer_id, model, vehicle_type in rows(
            src,
            """SELECT id, manufacturer_id, model, type
               FROM ad_vehicle ORDER BY id"""
        ):
            local_manufacturer = manufacturer_ids.get(manufacturer_id)
            if local_manufacturer is None:
                continue

            found = dst.execute(
                """SELECT id FROM vehicle_models
                   WHERE manufacturer_id=? AND name=? COLLATE NOCASE""",
                (local_manufacturer, model),
            ).fetchone()
            if found:
                local_model = found[0]
            else:
                cur = dst.execute(
                    """INSERT INTO vehicle_models
                       (manufacturer_id, name) VALUES (?, ?)""",
                    (local_manufacturer, model),
                )
                local_model = cur.lastrowid
            model_ids[vid] = (local_model, vehicle_type)
            counts["vehicle_models"] += 1

        engine_ids = {}
        for eid, manufacturer_id, code, fuel, created, updated in rows(
            src,
            """SELECT id, manufacturer_id, code, fuel, created, updated
               FROM ad_engine ORDER BY id"""
        ):
            namespace = next(
                (
                    r[0] for r in rows(
                        src,
                        "SELECT name FROM ad_manufacturer WHERE id=?",
                        (manufacturer_id,),
                    )
                ),
                "Unknown",
            )
            names = [
                r[0] for r in rows(
                    src,
                    "SELECT name FROM ad_engine_name WHERE engine_id=? ORDER BY name",
                    (eid,),
                )
            ]
            raw = {
                "autodiag2_id": eid,
                "manufacturer_id": manufacturer_id,
                "created": created,
                "updated": updated,
                "names": names,
                "evidence": evidence_for(
                    src, "ad_engine_evidence", "engine_id", eid
                ),
            }
            dst.execute(
                """INSERT OR IGNORE INTO engine_definitions
                   (namespace, code, name, fuel_type, raw_json)
                   VALUES (?, ?, ?, ?, ?)""",
                (namespace, code, " / ".join(names) or None, fuel, json_text(raw)),
            )
            local_id = dst.execute(
                """SELECT id FROM engine_definitions
                   WHERE namespace=? AND code=?""",
                (namespace, code),
            ).fetchone()[0]
            engine_ids[eid] = local_id
            counts["engines"] += 1

        mcu_ids = {}
        for mid, manufacturer_id, model, created, updated in rows(
            src,
            """SELECT id, manufacturer_id, model, created, updated
               FROM ad_mcu ORDER BY id"""
        ):
            manufacturer = next(
                (
                    r[0] for r in rows(
                        src,
                        "SELECT name FROM ad_manufacturer WHERE id=?",
                        (manufacturer_id,),
                    )
                ),
                "Unknown",
            )
            raw = {
                "autodiag2_id": mid,
                "created": created,
                "updated": updated,
                "evidence": evidence_for(
                    src, "ad_mcu_evidence", "mcu_id", mid
                ),
            }
            dst.execute(
                """INSERT OR IGNORE INTO mcu_definitions
                   (manufacturer, model, raw_json) VALUES (?, ?, ?)""",
                (manufacturer, model, json_text(raw)),
            )
            local_id = dst.execute(
                """SELECT id FROM mcu_definitions
                   WHERE manufacturer=? AND model=?""",
                (manufacturer, model),
            ).fetchone()[0]
            mcu_ids[mid] = local_id
            counts["mcus"] += 1

        ecu_ids = {}
        ecu_mcu_links = []
        for eid, manufacturer_id, mcu_id, model, ecu_type, created, updated in rows(
            src,
            """SELECT id, manufacturer_id, mcu_id, model, type, created, updated
               FROM ad_ecu ORDER BY id"""
        ):
            supplier = next(
                (
                    r[0] for r in rows(
                        src,
                        "SELECT name FROM ad_manufacturer WHERE id=?",
                        (manufacturer_id,),
                    )
                ),
                "Unknown",
            )
            raw = {
                "autodiag2_id": eid,
                "type": ecu_type,
                "created": created,
                "updated": updated,
                "evidence": evidence_for(
                    src, "ad_ecu_evidence", "ecu_id", eid
                ),
            }
            dst.execute(
                """INSERT OR IGNORE INTO ecu_definitions
                   (supplier, model, raw_json) VALUES (?, ?, ?)""",
                (supplier, model, json_text(raw)),
            )
            local_id = dst.execute(
                """SELECT id FROM ecu_definitions
                   WHERE supplier=? AND model=?""",
                (supplier, model),
            ).fetchone()[0]
            ecu_ids[eid] = local_id
            counts["ecus"] += 1
            if mcu_id in mcu_ids:
                ecu_mcu_links.append((local_id, mcu_ids[mcu_id], eid))

        for ecu_id, mcu_id, external_ecu_id in ecu_mcu_links:
            raw = {"autodiag2_ecu_id": external_ecu_id}
            exists = dst.execute(
                """SELECT 1 FROM ecu_mcu_claims
                   WHERE ecu_definition_id=? AND mcu_definition_id=?
                     AND source_id=? AND source_file=?""",
                (ecu_id, mcu_id, source_id, f"autodiag2://ecu/{external_ecu_id}"),
            ).fetchone()
            if not exists:
                dst.execute(
                    """INSERT INTO ecu_mcu_claims
                       (ecu_definition_id, mcu_definition_id, source_id,
                        source_file, raw_json)
                       VALUES (?, ?, ?, ?, ?)""",
                    (
                        ecu_id, mcu_id, source_id,
                        f"autodiag2://ecu/{external_ecu_id}", json_text(raw),
                    ),
                )
            counts["ecu_mcu_claims"] += 1

        version_rows = rows(
            src,
            """SELECT id, vehicle_id, version, year, engine_id,
                      power_kw, created, updated
               FROM ad_vehicle_version ORDER BY id"""
        )

        for (
            version_id, vehicle_id, version, year, default_engine_id,
            power_kw, created, updated
        ) in version_rows:
            if vehicle_id not in model_ids:
                continue

            local_model, vehicle_type = model_ids[vehicle_id]
            source_file = f"autodiag2://vehicle-version/{version_id}"

            existing = dst.execute(
                """SELECT id, vehicle_variant_id FROM source_records
                   WHERE source_id=? AND source_file=?""",
                (source_id, source_file),
            ).fetchone()

            raw = {
                "source": "Autodiag2",
                "license": LICENSE,
                "autodiag2_vehicle_id": vehicle_id,
                "autodiag2_version_id": version_id,
                "vehicle_type": vehicle_type,
                "version": version,
                "year": year,
                "power_kw": power_kw,
                "created": created,
                "updated": updated,
            }

            if existing:
                record_id = existing["id"]
                variant_id = existing["vehicle_variant_id"]
                dst.execute(
                    "UPDATE source_records SET raw_json=? WHERE id=?",
                    (json_text(raw), record_id),
                )
            else:
                cur = dst.execute(
                    """INSERT INTO vehicle_variants
                       (vehicle_model_id, version, year_range_raw,
                        created_at_source, updated_at_source)
                       VALUES (?, ?, ?, ?, ?)""",
                    (local_model, version, year, created, updated),
                )
                variant_id = cur.lastrowid
                cur = dst.execute(
                    """INSERT INTO source_records
                       (source_id, manufacturer_id, vehicle_model_id,
                        vehicle_variant_id, source_file, version_file, raw_json)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (
                        source_id,
                        dst.execute(
                            "SELECT manufacturer_id FROM vehicle_models WHERE id=?",
                            (local_model,),
                        ).fetchone()[0],
                        local_model,
                        variant_id,
                        source_file,
                        f"ad_vehicle_version:{version_id}",
                        json_text(raw),
                    ),
                )
                record_id = cur.lastrowid
            counts["vehicle_variants"] += 1
            counts["source_records"] += 1

            vehicle_evidence = evidence_for(
                src, "ad_vehicle_evidence", "vehicle_id", vehicle_id
            )
            version_evidence = evidence_for(
                src, "ad_vehicle_version_evidence",
                "vehicle_version_id", version_id
            )
            for url in dict.fromkeys(vehicle_evidence + version_evidence):
                dst.execute(
                    """INSERT OR IGNORE INTO source_evidence
                       (source_record_id, url) VALUES (?, ?)""",
                    (record_id, url),
                )
                counts["evidence"] += 1

            configs = rows(
                src,
                """SELECT id, engine_id, power_kw
                   FROM ad_vehicle_version_config
                   WHERE vehicle_version_id=? ORDER BY id""",
                (version_id,),
            )

            for config_id, config_engine_id, config_power in configs:
                config_key = f"autodiag2-config-{config_id}"
                engine_external = config_engine_id or default_engine_id
                engine_raw = None
                local_engine = engine_ids.get(engine_external)
                if engine_external:
                    engine_row = src.execute(
                        """SELECT e.code, m.name
                           FROM ad_engine e
                           LEFT JOIN ad_manufacturer m
                             ON m.id=e.manufacturer_id
                           WHERE e.id=?""",
                        (engine_external,),
                    ).fetchone()
                    if engine_row:
                        engine_raw = f"{engine_row[1] or 'Unknown'}/{engine_row[0]}"

                ecu_rows = rows(
                    src,
                    """SELECT ce.ecu_id, e.type, e.model
                       FROM ad_vehicle_version_config_ecu ce
                       JOIN ad_ecu e ON e.id=ce.ecu_id
                       WHERE ce.config_id=? ORDER BY ce.id""",
                    (config_id,),
                )
                protocol_rows = rows(
                    src,
                    """SELECT p.protocol, prm.name, prm.value_text,
                              prm.value_integer, prm.value_real
                       FROM ad_vehicle_version_config_ecu ce
                       JOIN ad_vehicle_version_config_ecu_protocol p
                         ON p.vehicle_version_config_ecu_id=ce.id
                       LEFT JOIN ad_vehicle_version_config_ecu_protocol_param prm
                         ON prm.protocol_id=p.id
                       WHERE ce.config_id=? ORDER BY ce.id, p.id, prm.name""",
                    (config_id,),
                )
                config_raw = {
                    "autodiag2_config_id": config_id,
                    "autodiag2_version_id": version_id,
                    "engine_id": engine_external,
                    "ecu_ids": [r[0] for r in ecu_rows],
                    "ecu_protocols": protocol_rows,
                    "engine_evidence": (
                        evidence_for(src, "ad_engine_evidence", "engine_id",
                                     engine_external)
                        if engine_external else []
                    ),
                }
                dst.execute(
                    """INSERT OR IGNORE INTO vehicle_configurations
                       (source_record_id, config_key, engine_raw, power_kw, raw_json)
                       VALUES (?, ?, ?, ?, ?)""",
                    (
                        record_id, config_key, engine_raw,
                        config_power if config_power is not None else power_kw,
                        json_text(config_raw),
                    ),
                )
                local_config = dst.execute(
                    """SELECT id FROM vehicle_configurations
                       WHERE source_record_id=? AND config_key=?""",
                    (record_id, config_key),
                ).fetchone()[0]
                counts["configurations"] += 1

                if engine_raw:
                    exists = dst.execute(
                        """SELECT 1 FROM engine_application_claims
                           WHERE configuration_id=? AND source_record_id=?
                             AND engine_raw=?""",
                        (local_config, record_id, engine_raw),
                    ).fetchone()
                    if not exists:
                        dst.execute(
                            """INSERT INTO engine_application_claims
                               (configuration_id, engine_definition_id,
                                engine_raw, source_record_id)
                               VALUES (?, ?, ?, ?)""",
                            (local_config, local_engine, engine_raw, record_id),
                        )
                    counts["engine_claims"] += 1

                for ecu_external, ecu_type, ecu_model in ecu_rows:
                    local_ecu = ecu_ids.get(ecu_external)
                    if local_ecu is None:
                        continue
                    role = ecu_type or "ECU"
                    exists = dst.execute(
                        """SELECT 1 FROM ecu_application_claims
                           WHERE configuration_id=? AND ecu_definition_id=?
                             AND role_raw=? AND source_record_id=?""",
                        (local_config, local_ecu, role, record_id),
                    ).fetchone()
                    if not exists:
                        dst.execute(
                            """INSERT INTO ecu_application_claims
                               (configuration_id, ecu_definition_id, role_raw,
                                identifier_raw, source_record_id, raw_json)
                               VALUES (?, ?, ?, ?, ?, ?)""",
                            (
                                local_config, local_ecu, role, ecu_model,
                                record_id,
                                json_text({"autodiag2_ecu_id": ecu_external}),
                            ),
                        )
                    counts["ecu_claims"] += 1

        if args.dry_run:
            dst.rollback()
            print("\nSIMULARE — nicio modificare salvată.")
        else:
            dst.commit()
            print("\nIMPORT CONFIRMAT.")

        print(f"Sursa Autodiag2: ID {source_id}")
        print("\n=== RAPORT ===")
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
