import pytest

from uds.did_decoder import decode_did_value


@pytest.mark.parametrize(
    ("did", "definition", "data", "expected"),
    [
        (0xF190, {"length": 17, "format": "ASCII"},
         b"VIN12345678901234", "VIN12345678901234"),
        (0xF190, {"length": 4, "format": "ASCII"},
         b"AB\x00\x00", "AB"),
        (0xF40C, {"length": 2, "format": "UINT16"},
         bytes.fromhex("1F40"), "2000 RPM"),
        (0xF405, {"length": 1, "format": "UINT8"},
         bytes([90]), "50 °C"),
        (0xF40D, {"length": 1, "format": "UINT8"},
         bytes([80]), "80 km/h"),
        (0x1234, {"length": 2, "format": "UINT16"},
         bytes.fromhex("1234"), "4660"),
        (0x1234, {"length": 2, "format": "HEX"},
         bytes.fromhex("12 AB"), "12 AB"),
        (0x1234, {"length": 3, "format": "ASCII"},
         b"ABC", "ABC"),
    ],
)
def test_decode_did_value(did, definition, data, expected):
    assert decode_did_value(did, definition, data) == expected


def test_decode_rejects_definition_length_mismatch():
    assert decode_did_value(
        0x1234,
        {"length": 2, "format": "HEX"},
        b"\x01",
    ) is None


@pytest.mark.parametrize(
    ("data_format", "data"),
    [
        ("UINT8", b"\x01\x02"),
        ("UINT16", b"\x01"),
        ("UINT32", b"\x01\x02"),
    ],
)
def test_decode_rejects_invalid_integer_length(data_format, data):
    assert decode_did_value(
        0x1234,
        {"length": len(data), "format": data_format},
        data,
    ) is None


def test_decode_without_definition_defaults_to_hex():
    assert decode_did_value(0x1234, None, b"\x12\xAB") == "12 AB"
