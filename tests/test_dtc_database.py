
from ecu.dtc_database import DTCDatabase


def test_load_databases():
    database = DTCDatabase()
    obd2 = database.databases["standard_obd2"]

    assert len(obd2) >= 42
    assert "P0101" in obd2
    assert "P0135" in obd2


def test_obd2_lookup():
    database = DTCDatabase()
    result = database.lookup("P0300")

    assert result["found"] is True
    assert result["code"] == "P0300"
    assert result["system"] == "Engine"
    assert "Misfire" in result["description"]


def test_vin_manufacturer_identification():
    assert (
        DTCDatabase.identify_manufacturer("WVWZZZ1JZXW000001")
        == "VOLKSWAGEN"
    )


def test_bmw_vin_identification():
    assert (
        DTCDatabase.identify_manufacturer("WBA12345678901234")
        == "BMW"
    )


def test_unknown_uds_code():
    database = DTCDatabase()
    result = database.lookup(0x123456)

    assert result["found"] is False
    assert result["code"] == "123456"
    assert result["description"] == "Unknown / No description available"


def test_invalid_code():
    database = DTCDatabase()
    result = database.lookup("INVALID")

    assert result["found"] is False


def test_manufacturer_selection_from_vin():
    database = DTCDatabase()
    result = database.lookup(
        "P0300",
        vin="WVWZZZ1JZXW000001"
    )

    assert result["found"] is True
    assert result["manufacturer"] == "VOLKSWAGEN"

def test_alphanumeric_obd2_normalization():
    assert DTCDatabase.normalize_code("P018A") == "P018A"
    assert DTCDatabase.normalize_code("p018a") == "P018A"


def test_alphanumeric_obd2_lookup():
    database = DTCDatabase()
    result = database.lookup("P018A")

    assert result["found"] is True
    assert result["code"] == "P018A"
    assert result["database"] == "standard_obd2"
    assert result["description"] == "Fuel Pressure Sensor B Circuit"
    assert result["source"] == "Autodiag2/database v6 - generic dataset"


def test_standard_uds_normalization_unchanged():
    assert DTCDatabase.normalize_code("123456") == "123456"
    assert DTCDatabase.normalize_code(0x123456) == "123456"

def test_build_result_preserves_variant_metadata():
    entry = {
        "description": "Opel engine management fault",
        "system": "Engine Management",
        "component": "Engine ECU",
        "severity": "Unknown",
        "recommendation": "Check manufacturer documentation",
        "source": "Opel reference",
        "source_file": "opel_reference",
        "variants": [
            {"description": "Variant A", "applicability": "ECU A"},
            {"description": "Variant B", "applicability": "ECU B"},
        ],
        "applicability": "Depends on engine and ECU",
    }

    result = DTCDatabase._build_result(
        "P1170", "OPEL", "OPEL", entry
    )

    assert result["variants"] == entry["variants"]
    assert result["applicability"] == entry["applicability"]
    assert result["source_file"] == "opel_reference"
    assert result["source"] == "Opel reference"

