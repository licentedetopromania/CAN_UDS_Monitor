import json

from vehicle_catalog import CatalogDatabase, CatalogImporter


def make_source(path):
    document = {
        "manufacturer": "TEST_MAKE",
        "source": "TestSource",
        "license": "Test License",
        "records": [
            {
                "manufacturer": "TEST_MAKE",
                "model": "Test Model",
                "version_file": "ENGINE_ECU.yml",
                "source_file": "vehicle/Test/ENGINE_ECU.yml",
                "source": "TestSource",
                "license": "Test License",
                "configuration": {
                    "version": "GEN1",
                    "year": "2015-2020",
                    "created": "2020-01-01",
                    "updated": "2020-02-01",
                    "evidence": [
                        "https://example.com/evidence"
                    ],
                    "config": [
                        {
                            "config1": {
                                "engine": "TEST/ENG01",
                                "power_kw": 100.0,
                                "ecu": {
                                    "ECM": {
                                        "model": "Bosch/ECU-A"
                                    }
                                }
                            }
                        },
                        {
                            "config2": {
                                "engine": "TEST/ENG02",
                                "power_kw": 120.0,
                                "ecu": {
                                    "TCM": {
                                        "model": "ZF/TCU-B"
                                    }
                                }
                            }
                        }
                    ]
                }
            }
        ]
    }

    path.write_text(
        json.dumps(document, ensure_ascii=False),
        encoding="utf-8"
    )
    return path


def test_import_creates_records_configurations_and_ecus(tmp_path):
    source = make_source(tmp_path / "source.json")
    database = CatalogDatabase(tmp_path / "catalog.sqlite3")

    result = CatalogImporter(database).import_json(source)

    assert result["source_records"] == 1
    assert result["configurations"] == 2
    assert result["ecu_links"] == 2
    assert result["new_ecu_units"] == 2
    assert result["evidence_links"] == 1

    with database.connection() as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM source_records"
        ).fetchone()[0] == 1

        assert connection.execute(
            "SELECT COUNT(*) FROM vehicle_configurations"
        ).fetchone()[0] == 2

        assert connection.execute(
            "SELECT COUNT(*) FROM ecu_units"
        ).fetchone()[0] == 2


def test_reimport_does_not_duplicate_data(tmp_path):
    source = make_source(tmp_path / "source.json")
    database = CatalogDatabase(tmp_path / "catalog.sqlite3")
    importer = CatalogImporter(database)

    importer.import_json(source)
    result = importer.import_json(source)

    assert result["source_records"] == 0
    assert result["skipped_records"] == 1
    assert result["configurations"] == 0

    with database.connection() as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM source_records"
        ).fetchone()[0] == 1

        assert connection.execute(
            "SELECT COUNT(*) FROM vehicle_variants"
        ).fetchone()[0] == 1

        assert connection.execute(
            "SELECT COUNT(*) FROM vehicle_configurations"
        ).fetchone()[0] == 2


def test_import_preserves_original_record_json(tmp_path):
    source = make_source(tmp_path / "source.json")
    database = CatalogDatabase(tmp_path / "catalog.sqlite3")

    CatalogImporter(database).import_json(source)

    with database.connection() as connection:
        row = connection.execute(
            "SELECT raw_json FROM source_records"
        ).fetchone()

    original = json.loads(row["raw_json"])
    assert original["source_file"] == "vehicle/Test/ENGINE_ECU.yml"
    assert original["configuration"]["config"][0]["config1"]["engine"] == (
        "TEST/ENG01"
    )


def test_invalid_record_rolls_back_import(tmp_path):
    source = make_source(tmp_path / "source.json")
    document = json.loads(source.read_text(encoding="utf-8"))
    document["records"].append({"model": "Incomplete"})
    source.write_text(json.dumps(document), encoding="utf-8")

    database = CatalogDatabase(tmp_path / "catalog.sqlite3")

    try:
        CatalogImporter(database).import_json(source)
        assert False, "Expected ValueError"
    except ValueError:
        pass

    with database.connection() as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM source_records"
        ).fetchone()[0] == 0

        assert connection.execute(
            "SELECT COUNT(*) FROM catalog_sources"
        ).fetchone()[0] == 0
