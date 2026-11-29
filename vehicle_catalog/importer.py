"""Import vehicle and ECU data from source JSON files."""

import hashlib
import json
from pathlib import Path


class CatalogImporter:
    """Imports source JSON records into the SQLite vehicle catalog."""

    def __init__(self, database):
        self.database = database

    @staticmethod
    def _get_or_create(connection, table, lookup, values):
        """Find a row by its lookup fields or create it."""
        conditions = " AND ".join(
            f"{column} IS ?" for column in lookup
        )
        parameters = tuple(lookup.values())

        row = connection.execute(
            f"SELECT id FROM {table} WHERE {conditions}",
            parameters
        ).fetchone()

        if row:
            return row["id"], False

        columns = ", ".join(values.keys())
        placeholders = ", ".join("?" for _ in values)

        cursor = connection.execute(
            f"INSERT INTO {table} ({columns}) "
            f"VALUES ({placeholders})",
            tuple(values.values())
        )
        return cursor.lastrowid, True

    @staticmethod
    def _split_ecu_model(value):
        """Split supplier/model strings without losing the raw value."""
        if not isinstance(value, str) or not value.strip():
            return None, None

        value = value.strip()

        if "/" not in value:
            return None, value

        supplier, model = value.split("/", 1)
        return supplier.strip() or None, model.strip() or value

    @staticmethod
    def _power_value(value):
        if isinstance(value, bool):
            return None

        if isinstance(value, (int, float)):
            return float(value)

        return None

    def import_json(self, json_path):
        """Import a JSON catalog file.

        Re-importing the same unchanged source file does not create
        duplicate source records, configurations, variants or ECU units.
        """
        json_path = Path(json_path)
        if not json_path.is_file():
            raise FileNotFoundError(json_path)

        raw_bytes = json_path.read_bytes()
        source_hash = hashlib.sha256(raw_bytes).hexdigest()

        try:
            document = json.loads(raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(
                f"Invalid catalog JSON: {json_path}"
            ) from exc

        if not isinstance(document, dict):
            raise ValueError("Catalog root must be a JSON object")

        records = document.get("records")
        if not isinstance(records, list):
            raise ValueError("Catalog must contain a records list")

        source_name = document.get("source") or json_path.stem
        source_license = document.get("license")
        default_manufacturer = document.get("manufacturer")

        summary = {
            "source_records": 0,
            "skipped_records": 0,
            "configurations": 0,
            "ecu_links": 0,
            "evidence_links": 0,
            "new_ecu_units": 0,
        }

        self.database.initialize()

        with self.database.connection() as connection:
            source_id, _ = self._get_or_create(
                connection,
                "catalog_sources",
                {
                    "name": source_name,
                    "source_hash": source_hash,
                },
                {
                    "name": source_name,
                    "version": None,
                    "license": source_license,
                    "source_url": None,
                    "source_hash": source_hash,
                }
            )

            for index, record in enumerate(records):
                if not isinstance(record, dict):
                    raise ValueError(
                        f"Record {index} must be a JSON object"
                    )

                manufacturer = (
                    record.get("manufacturer")
                    or default_manufacturer
                )
                model = record.get("model")
                source_file = record.get("source_file")

                if not manufacturer or not model or not source_file:
                    raise ValueError(
                        f"Record {index} is missing manufacturer, "
                        "model or source_file"
                    )

                existing = connection.execute(
                    """
                    SELECT id
                    FROM source_records
                    WHERE source_id = ? AND source_file = ?
                    """,
                    (source_id, source_file)
                ).fetchone()

                if existing:
                    summary["skipped_records"] += 1
                    continue

                manufacturer = str(manufacturer).strip().upper()
                model = str(model).strip()

                manufacturer_id, _ = self._get_or_create(
                    connection,
                    "manufacturers",
                    {"name": manufacturer},
                    {"name": manufacturer}
                )

                model_id, _ = self._get_or_create(
                    connection,
                    "vehicle_models",
                    {
                        "manufacturer_id": manufacturer_id,
                        "name": model,
                    },
                    {
                        "manufacturer_id": manufacturer_id,
                        "name": model,
                    }
                )

                configuration = record.get("configuration") or {}
                if not isinstance(configuration, dict):
                    raise ValueError(
                        f"Invalid configuration in record {index}"
                    )

                version = configuration.get("version")
                year_range = configuration.get("year")

                variant_cursor = connection.execute(
                    """
                    INSERT INTO vehicle_variants (
                        vehicle_model_id,
                        version,
                        year_range_raw,
                        created_at_source,
                        updated_at_source
                    )
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        model_id,
                        version,
                        year_range,
                        configuration.get("created"),
                        configuration.get("updated"),
                    )
                )
                variant_id = variant_cursor.lastrowid

                record_json = json.dumps(
                    record,
                    ensure_ascii=False,
                    sort_keys=True
                )

                record_cursor = connection.execute(
                    """
                    INSERT INTO source_records (
                        source_id,
                        manufacturer_id,
                        vehicle_model_id,
                        vehicle_variant_id,
                        source_file,
                        version_file,
                        raw_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        source_id,
                        manufacturer_id,
                        model_id,
                        variant_id,
                        source_file,
                        record.get("version_file"),
                        record_json,
                    )
                )
                source_record_id = record_cursor.lastrowid
                summary["source_records"] += 1

                evidence = configuration.get("evidence") or []
                if isinstance(evidence, list):
                    for url in evidence:
                        if not isinstance(url, str) or not url.strip():
                            continue

                        connection.execute(
                            """
                            INSERT OR IGNORE INTO source_evidence (
                                source_record_id, url
                            )
                            VALUES (?, ?)
                            """,
                            (source_record_id, url.strip())
                        )
                        summary["evidence_links"] += 1

                nested_configs = configuration.get("config") or []
                if not isinstance(nested_configs, list):
                    raise ValueError(
                        f"Invalid config list in record {index}"
                    )

                for config_item in nested_configs:
                    if not isinstance(config_item, dict):
                        raise ValueError(
                            f"Invalid nested config in record {index}"
                        )

                    for config_key, details in config_item.items():
                        if not isinstance(details, dict):
                            raise ValueError(
                                f"Invalid details in {config_key}"
                            )

                        config_cursor = connection.execute(
                            """
                            INSERT INTO vehicle_configurations (
                                source_record_id,
                                config_key,
                                engine_raw,
                                power_kw,
                                raw_json
                            )
                            VALUES (?, ?, ?, ?, ?)
                            """,
                            (
                                source_record_id,
                                str(config_key),
                                details.get("engine"),
                                self._power_value(
                                    details.get("power_kw")
                                ),
                                json.dumps(
                                    details,
                                    ensure_ascii=False,
                                    sort_keys=True
                                ),
                            )
                        )
                        configuration_id = config_cursor.lastrowid
                        summary["configurations"] += 1

                        ecu_data = details.get("ecu") or {}
                        if not isinstance(ecu_data, dict):
                            raise ValueError(
                                f"Invalid ECU data in {config_key}"
                            )

                        for ecu_type, ecu_details in ecu_data.items():
                            if not isinstance(ecu_details, dict):
                                continue

                            raw_model = ecu_details.get("model")
                            if not raw_model:
                                continue

                            supplier, ecu_model = self._split_ecu_model(
                                raw_model
                            )

                            ecu_id, created = self._get_or_create(
                                connection,
                                "ecu_units",
                                {
                                    "ecu_type": str(ecu_type),
                                    "supplier": supplier,
                                    "model": ecu_model,
                                },
                                {
                                    "ecu_type": str(ecu_type),
                                    "supplier": supplier,
                                    "model": ecu_model,
                                }
                            )

                            if created:
                                summary["new_ecu_units"] += 1

                            connection.execute(
                                """
                                INSERT OR IGNORE INTO
                                    ecu_configuration_units (
                                        configuration_id,
                                        ecu_unit_id
                                    )
                                VALUES (?, ?)
                                """,
                                (configuration_id, ecu_id)
                            )
                            summary["ecu_links"] += 1

        return summary
