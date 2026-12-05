"""Shared decoder for UDS Data Identifiers."""


def decode_did_value(did, definition, data):
    """Decode a DID using its definition and known vehicle-specific rules."""
    try:
        data = bytes(data)
    except (TypeError, ValueError):
        return None

    if definition is not None:
        try:
            expected_length = int(definition.get("length", 0))
        except (TypeError, ValueError):
            return None

        if len(data) != expected_length:
            return None

    data_format = str(
        (definition or {}).get("format", "HEX")
    ).upper()

    # Known standard DIDs with application-specific scaling.
    if did == 0xF190:
        return data.decode("ascii", errors="replace").rstrip("\x00")

    if did == 0xF40C and len(data) == 2:
        return f"{int.from_bytes(data, 'big') / 4:.0f} RPM"

    if did == 0xF405 and len(data) == 1:
        return f"{data[0] - 40} °C"

    if did == 0xF40D and len(data) == 1:
        return f"{data[0]} km/h"

    if data_format == "ASCII":
        return data.decode("ascii", errors="replace").rstrip("\x00")

    if data_format == "HEX":
        return data.hex(" ").upper()

    expected_lengths = {
        "UINT8": 1,
        "UINT16": 2,
        "UINT32": 4,
    }

    if data_format in expected_lengths:
        if len(data) != expected_lengths[data_format]:
            return None
        return str(int.from_bytes(data, "big"))

    return data.hex(" ").upper()
