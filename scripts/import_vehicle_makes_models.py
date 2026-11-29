#!/usr/bin/env python3
import argparse
import hashlib
import json
import sqlite3
import sys
from pathlib import Path
from datetime import datetime

ROOT = Path(__file__).resolve().parent.parent
SRC_DB = Path("/tmp/vehicle-makes-models/data/vehicles.sqlite")
DST_DB = ROOT / "data/vehicle_ecu/catalog.sqlite3"

SOURCE_NAME = "Vehicle Makes & Models"
VERSION = "ad1d97654d7ac50b393bfeafad3b8b21f5f15657"
SOURCE_URL = "https://github.com/gor3a/vehicle-makes-models"
LICENSE = "ODbL-1.0; attribution: vehicle-makes-models and Autoevolution"
HP_TO_KW = 0.7456998715822702


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    if not SRC_DB.exists() or not DST_DB.exists():
        sys.exit("EROARE: Nu găsesc baza sursă sau catalogul principal.")

    src = sqlite3.connect(SRC_DB)
    dst = sqlite3.connect(DST_DB)
    src.row_factory = sqlite3.Row
    dst.row_factory = sqlite3.Row
    dst.execute("PRAGMA foreign_keys=ON")

    try:
        if src.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            sys.exit("EROARE: Integritate invalidă în baza sursă.")
        if dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            sys.exit("EROARE: Integritate invalidă în catalog.")

        source_hash = digest(SRC_DB)

        source = dst.execute(
            "SELECT id FROM catalog_sources WHERE name=? AND version=?",
            (SOURCE_NAME, VERSION)
        ).fetchone()
        source_id = source["id"] if source else None

        makes = src.execute(
            'SELECT id, name, country, "group" FROM makes ORDER BY id'
        ).fetchall()
        models = src.execute(
            "SELECT id, make_id, name, year_start, year_end FROM models ORDER BY id"
        ).fetchall()
        generations = src.execute("""
            SELECT g.id, g.model_id, g.name, g.year_start, g.year_end,
                   g.body_type, m.make_id, m.name AS model_name,
                   mk.name AS make_name, mk.country, mk."group" AS make_group
            FROM generations g
            JOIN models m ON m.id=g.model_id
            JOIN makes mk ON mk.id=m.make_id
            ORDER BY g.id
        """).fetchall()
        engines = src.execute("""
            SELECT id, generation_id, label, fuel_type, cylinders,
                   displacement_cc, power_hp, torque_nm, transmission,
                   drivetrain, zero_to_100_s, top_speed_kmh,
                   fuel_economy_combined_l100, length_mm, width_mm,
                   height_mm, wheelbase_mm, curb_weight_kg
            FROM engines ORDER BY id
        """).fetchall()

        # Aliasuri explicite: nu unim automat marci diferite.
        MAKE_ALIASES = {
            "citroën": "citroen",
            "škoda": "skoda",
        }

        def make_key(name):
            key = name.casefold()
            return MAKE_ALIASES.get(key, key)

        def model_display_name(make_name, model_name):
            name = model_name.strip()
            prefix = {
                "citroën": "citroen",
                "škoda": "skoda",
            }.get(make_name.casefold())

            if prefix and name.casefold().startswith(prefix + " "):
                name = name[len(prefix):].strip()

            return name

        def model_key(make_name, model_name):
            return model_display_name(make_name, model_name).casefold()

        make_map = {
            make_key(r["name"]): r["id"]
            for r in dst.execute("SELECT id,name FROM manufacturers")
        }
        model_map = {}
        for r in dst.execute(
            "SELECT id,manufacturer_id,name FROM vehicle_models"
        ):
            model_map[(r["manufacturer_id"], r["name"].casefold())] = r["id"]

        source_records = set()
        if source_id is not None:
            source_records = {
                r["source_file"] for r in dst.execute(
                    "SELECT source_file FROM source_records WHERE source_id=?",
                    (source_id,)
                )
            }

        source_make_names = {r["id"]: r["name"] for r in makes}
        missing_makes = [
            r["name"] for r in makes
            if make_key(r["name"]) not in make_map
        ]

        missing_models = set()
        for m in models:
            make_name = source_make_names[m["make_id"]]
            existing_make_id = make_map.get(make_key(make_name))
            if existing_make_id is None or (
                existing_make_id, model_key(make_name, m["name"])
            ) not in model_map:
                missing_models.add((
                    make_name,
                    model_display_name(make_name, m["name"])
                ))

        engine_counts = {}
        for e in engines:
            engine_counts[e["generation_id"]] = (
                engine_counts.get(e["generation_id"], 0) + 1
            )

        new_generations = [
            g for g in generations
            if f"vehicle-makes-models://generation/{g['id']}"
            not in source_records
        ]
        new_engine_count = sum(
            engine_counts.get(g["id"], 0) for g in new_generations
        )

        print("\nSIMULARE IMPORT VEHICLE MAKES & MODELS")
        print("--------------------------------------")
        print("Commit:", VERSION)
        print("SHA-256:", source_hash)
        print("Producători sursă:", len(makes))
        print("Producători noi:", len(missing_makes))
        print("Modele sursă:", len(models))
        print("Modele noi estimate:", len(missing_models))
        print("Generații sursă:", len(generations))
        print("Generații deja importate:", len(generations)-len(new_generations))
        print("Generații noi estimate:", len(new_generations))
        print("Motoare sursă:", len(engines))
        print("Motoare estimate pentru import:", new_engine_count)

        if missing_makes:
            print("\nPRODUCĂTORI NOI:")
            for name in missing_makes:
                print(" -", name)

        if not args.apply:
            print("\nDRY-RUN: catalogul nu a fost modificat.")
            return

        backup = DST_DB.with_name(
            f"catalog_backup_{datetime.now():%Y%m%d_%H%M%S}.sqlite3"
        )
        backup_conn = sqlite3.connect(backup)
        dst.backup(backup_conn)
        backup_conn.close()
        print("\nBackup:", backup)

        dst.execute("BEGIN")

        if source_id is None:
            cur = dst.execute("""
                INSERT INTO catalog_sources
                (name,version,license,source_url,source_hash,imported_at)
                VALUES (?,?,?,?,?,?)
            """, (
                SOURCE_NAME, VERSION, LICENSE, SOURCE_URL,
                source_hash, datetime.now().isoformat()
            ))
            source_id = cur.lastrowid

        make_ids = {}
        for m in makes:
            key = make_key(m["name"])
            mid = make_map.get(key)
            if mid is None:
                cur = dst.execute(
                    "INSERT INTO manufacturers(name) VALUES (?)",
                    (m["name"],)
                )
                mid = cur.lastrowid
                make_map[key] = mid
            make_ids[m["id"]] = mid

        model_ids = {}
        for m in models:
            mid = make_ids[m["make_id"]]
            make_name = source_make_names[m["make_id"]]
            display_name = model_display_name(make_name, m["name"])
            key = (mid, display_name.casefold())
            model_id = model_map.get(key)
            if model_id is None:
                cur = dst.execute("""
                    INSERT INTO vehicle_models(manufacturer_id,name)
                    VALUES (?,?)
                """, (mid, display_name))
                model_id = cur.lastrowid
                model_map[key] = model_id
            model_ids[m["id"]] = model_id

        imported_generations = 0
        imported_engines = 0

        engine_cursor = src.execute("""
            SELECT id, generation_id, label, fuel_type, cylinders,
                   displacement_cc, power_hp, torque_nm, transmission,
                   drivetrain, zero_to_100_s, top_speed_kmh,
                   fuel_economy_combined_l100, length_mm, width_mm,
                   height_mm, wheelbase_mm, curb_weight_kg
            FROM engines ORDER BY generation_id,id
        """)
        spec_cursor = src.execute("""
            SELECT engine_id, "key", value FROM engine_specs
            ORDER BY engine_id,id
        """)
        specs_by_engine = {}
        for s in spec_cursor:
            specs_by_engine.setdefault(s["engine_id"], []).append({
                "key": s["key"], "value": s["value"]
            })

        engines_by_generation = {}
        for e in engine_cursor:
            engines_by_generation.setdefault(
                e["generation_id"], []
            ).append(e)

        for g in generations:
            source_file = f"vehicle-makes-models://generation/{g['id']}"
            if source_file in source_records:
                continue

            start, end = g["year_start"], g["year_end"]
            year_range = (
                f"{start}-{end}" if start and end else
                str(start) if start else str(end) if end else None
            )

            cur = dst.execute("""
                INSERT INTO vehicle_variants
                (vehicle_model_id,version,year_range_raw)
                VALUES (?,?,?)
            """, (
                model_ids[g["model_id"]],
                g["name"],
                year_range
            ))
            variant_id = cur.lastrowid

            generation_raw = {
                "source": SOURCE_NAME,
                "source_generation_id": g["id"],
                "source_model_id": g["model_id"],
                "source_make_id": g["make_id"],
                "make_name": g["make_name"],
                "model_name": g["model_name"],
                "generation_name": g["name"],
                "year_start": start,
                "year_end": end,
                "body_type": g["body_type"],
                "country": g["country"],
                "group": g["make_group"],
                "source_url": SOURCE_URL,
                "license": LICENSE
            }

            cur = dst.execute("""
                INSERT INTO source_records
                (source_id,manufacturer_id,vehicle_model_id,
                 vehicle_variant_id,source_file,version_file,raw_json)
                VALUES (?,?,?,?,?,?,?)
            """, (
                source_id, make_ids[g["make_id"]],
                model_ids[g["model_id"]], variant_id,
                source_file, VERSION,
                json.dumps(generation_raw, ensure_ascii=False)
            ))
            record_id = cur.lastrowid

            for e in engines_by_generation.get(g["id"], []):
                raw = dict(e)
                raw["source_engine_id"] = e["id"]
                raw["specifications"] = specs_by_engine.get(e["id"], [])
                raw["source"] = SOURCE_NAME
                raw["source_url"] = SOURCE_URL
                raw["license"] = LICENSE

                power_kw = (
                    float(e["power_hp"]) * HP_TO_KW
                    if e["power_hp"] is not None else None
                )

                dst.execute("""
                    INSERT INTO vehicle_configurations
                    (source_record_id,config_key,engine_raw,power_kw,raw_json)
                    VALUES (?,?,?,?,?)
                """, (
                    record_id, f"engine:{e['id']}",
                    e["label"], power_kw,
                    json.dumps(raw, ensure_ascii=False)
                ))
                imported_engines += 1

            imported_generations += 1

        dst.commit()
        print("\nIMPORT APLICAT")
        print("Generații:", imported_generations)
        print("Motoare:", imported_engines)
        print("Integrity check:", dst.execute(
            "PRAGMA integrity_check"
        ).fetchone()[0])

    except Exception:
        dst.rollback()
        raise
    finally:
        src.close()
        dst.close()


if __name__ == "__main__":
    main()
