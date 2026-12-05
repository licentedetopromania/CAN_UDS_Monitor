from pathlib import Path
import difflib
import sys

ROOT = Path.cwd()

decoder = '''"""Shared decoder for UDS Data Identifiers."""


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
        return data.decode("ascii", errors="replace").rstrip("\\x00")

    if did == 0xF40C and len(data) == 2:
        return f"{int.from_bytes(data, 'big') / 4:.0f} RPM"

    if did == 0xF405 and len(data) == 1:
        return f"{data[0] - 40} °C"

    if did == 0xF40D and len(data) == 1:
        return f"{data[0]} km/h"

    if data_format == "ASCII":
        return data.decode("ascii", errors="replace").rstrip("\\x00")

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
'''

test_file = '''import pytest

from uds.did_decoder import decode_did_value


@pytest.mark.parametrize(
    ("did", "definition", "data", "expected"),
    [
        (0xF190, {"length": 17, "format": "ASCII"},
         b"VIN12345678901234", "VIN12345678901234"),
        (0xF190, {"length": 4, "format": "ASCII"},
         b"AB\\x00\\x00", "AB"),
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
        b"\\x01",
    ) is None


@pytest.mark.parametrize(
    ("data_format", "data"),
    [
        ("UINT8", b"\\x01\\x02"),
        ("UINT16", b"\\x01"),
        ("UINT32", b"\\x01\\x02"),
    ],
)
def test_decode_rejects_invalid_integer_length(data_format, data):
    assert decode_did_value(
        0x1234,
        {"length": len(data), "format": data_format},
        data,
    ) is None


def test_decode_without_definition_defaults_to_hex():
    assert decode_did_value(0x1234, None, b"\\x12\\xAB") == "12 AB"
'''

def unified(path, old, new):
    old_lines = old.splitlines(keepends=True)
    new_lines = new.splitlines(keepends=True)
    diff = list(difflib.unified_diff(
        old_lines,
        new_lines,
        fromfile=f"a/{path}",
        tofile=f"b/{path}",
        n=3,
    ))
    if not diff:
        return ""
    return f"diff --git a/{path} b/{path}\n" + "".join(diff)


def replace_once(source, old, new, description):
    count = source.count(old)
    if count != 1:
        raise RuntimeError(
            f"{description}: expected exactly one matching block, found {count}"
        )
    return source.replace(old, new, 1)


try:
    gui_path = ROOT / "gui/uds_diagnostics.py"
    original = gui_path.read_text(encoding="utf-8")
    updated = original

    updated = replace_once(
        updated,
        "from uds.did_database import DIDDatabase\n",
        "from uds.did_database import DIDDatabase\n"
        "from uds.did_decoder import decode_did_value\n",
        "DID decoder import",
    )

    old_worker_decoder = '''    @staticmethod
    def _decode_value(did, definition, data):
        data_format = str(definition.get("format", "HEX")).upper()
        length = int(definition.get("length", 0))

        if len(data) != length:
            return None

        if did == 0xF40C and len(data) == 2:
            return f"{int.from_bytes(data, 'big') / 4:.0f} RPM"

        if did == 0xF405 and len(data) == 1:
            return f"{data[0] - 40} °C"

        if did == 0xF40D and len(data) == 1:
            return f"{data[0]} km/h"

        if data_format == "ASCII":
            return data.decode("ascii", errors="replace").rstrip("\\x00")

        if data_format == "HEX":
            return data.hex(" ").upper()

        if data_format in ("UINT8", "UINT16", "UINT32"):
            expected = {"UINT8": 1, "UINT16": 2, "UINT32": 4}[data_format]
            if len(data) != expected:
                return None
            return str(int.from_bytes(data, "big"))

        return data.hex(" ").upper()
'''

    new_worker_decoder = '''    @staticmethod
    def _decode_value(did, definition, data):
        return decode_did_value(did, definition, data)
'''

    updated = replace_once(
        updated,
        old_worker_decoder,
        new_worker_decoder,
        "Live Data decoder",
    )

    old_read_decoder = '''        if did == 0xF190:
            value = data.decode("ascii", errors="replace")
        elif did == 0xF40C and len(data) == 2:
            value = f"{int.from_bytes(data, 'big') / 4:.0f} RPM"
        elif did == 0xF405 and len(data) == 1:
            value = f"{data[0] - 40} °C"
        elif did == 0xF40D and len(data) == 1:
            value = f"{data[0]} km/h"
        elif definition and definition["format"] == "ASCII":
            value = data.decode("ascii", errors="replace")
        elif definition and definition["format"] in ("UINT8", "UINT16", "UINT32"):
            value = str(int.from_bytes(data, "big"))
        else:
            value = data.hex(" ").upper()
'''

    new_read_decoder = '''        value = decode_did_value(did, definition, data)
        if value is None:
            self.log(f"ERROR: Unable to decode DID 0x{did:04X}.")
            return
'''

    updated = replace_once(
        updated,
        old_read_decoder,
        new_read_decoder,
        "Read DID decoder",
    )

    patch_parts = [
        unified("gui/uds_diagnostics.py", original, updated),
        (
            "diff --git a/uds/did_decoder.py b/uds/did_decoder.py\n"
            "new file mode 100644\n"
            + "".join(difflib.unified_diff(
                [], decoder.splitlines(keepends=True),
                fromfile="/dev/null", tofile="b/uds/did_decoder.py", n=3
            ))
        ),
        (
            "diff --git a/tests/test_did_decoder.py b/tests/test_did_decoder.py\n"
            "new file mode 100644\n"
            + "".join(difflib.unified_diff(
                [], test_file.splitlines(keepends=True),
                fromfile="/dev/null", tofile="b/tests/test_did_decoder.py", n=3
            ))
        ),
    ]

    patch_path = ROOT / "patch/uds_did_decoder.patch"
    patch_path.write_text("".join(patch_parts), encoding="utf-8")
    print(f"Patch generated: {patch_path}")
    print("Original project files were not modified.")

except Exception as error:
    print(f"PATCH GENERATION FAILED: {error}", file=sys.stderr)
    sys.exit(1)
