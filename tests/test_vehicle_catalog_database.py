import sqlite3

import pytest

from vehicle_catalog import CatalogDatabase


EXPECTED_TABLES = {
    "catalog_sources",
    "manufacturers",
    "vehicle_models",
    "vehicle_variants",
    "source_records",
    "vehicle_configurations",
    "ecu_units",
    "ecu_configuration_units",
    "source_evidence",
    "migration_history",
    "engine_definitions",
    "mcu_definitions",
    "ecu_definitions",
    "ecu_identifiers",
    "engine_application_claims",
    "ecu_application_claims",
    "ecu_mcu_claims",
    "catalog_claims",
}


def test_database_initialization(tmp_path):
    database = CatalogDatabase(tmp_path / "catalog.sqlite3")

    database.initialize()

    assert database.database_path.is_file()
    assert database.get_schema_version() == 2
    assert EXPECTED_TABLES.issubset(set(database.list_tables()))


def test_initialization_is_repeatable(tmp_path):
    database = CatalogDatabase(tmp_path / "catalog.sqlite3")

    database.initialize()
    database.initialize()

    assert EXPECTED_TABLES.issubset(set(database.list_tables()))


def test_foreign_keys_are_enabled(tmp_path):
    database = CatalogDatabase(tmp_path / "catalog.sqlite3")
    database.initialize()

    with database.connection() as connection:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO vehicle_models (manufacturer_id, name)
                VALUES (99999, 'Test Model')
                """
            )


def test_connection_rolls_back_failed_transaction(tmp_path):
    database = CatalogDatabase(tmp_path / "catalog.sqlite3")
    database.initialize()

    with pytest.raises(sqlite3.IntegrityError):
        with database.connection() as connection:
            connection.execute(
                "INSERT INTO manufacturers (name) VALUES (?)",
                ("TEST_MAKE",)
            )
            connection.execute(
                "INSERT INTO vehicle_models (manufacturer_id, name) "
                "VALUES (?, ?)",
                (99999, "Invalid Model")
            )

    with database.connection() as connection:
        result = connection.execute(
            "SELECT COUNT(*) FROM manufacturers WHERE name = ?",
            ("TEST_MAKE",)
        ).fetchone()

    assert result[0] == 0
