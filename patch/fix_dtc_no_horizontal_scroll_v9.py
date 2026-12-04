from pathlib import Path
from datetime import datetime
import shutil
import py_compile
import sys

target = Path("gui/uds_diagnostics.py")

if not target.exists():
    sys.exit("ERROR: Nu găsesc gui/uds_diagnostics.py")

source = target.read_text(encoding="utf-8")


def replace_block(text, start_marker, end_marker, replacement, offset=0):
    start = text.find(start_marker, offset)
    if start < 0:
        raise RuntimeError(f"Marker negăsit: {start_marker}")

    end = text.find(end_marker, start)
    if end < 0:
        raise RuntimeError(f"Marker final negăsit: {end_marker}")

    return text[:start] + replacement + text[end:]


# Prima configurare a tabelului.
first_block = """          dtc_header = self.dtc_table.horizontalHeader()
          dtc_header.setMinimumSectionSize(28)
          dtc_header.setSectionResizeMode(
              QHeaderView.ResizeMode.Stretch
          )
          dtc_header.setStretchLastSection(False)

"""

source = replace_block(
    source,
    "          dtc_header = self.dtc_table.horizontalHeader()",
    "          self.dtc_table.setHorizontalScrollBarPolicy(",
    first_block,
)

# Dezactivează bara orizontală în prima configurare.
source = source.replace(
    """          self.dtc_table.setHorizontalScrollBarPolicy(
              Qt.ScrollBarPolicy.ScrollBarAsNeeded
          )""",
    """          self.dtc_table.setHorizontalScrollBarPolicy(
              Qt.ScrollBarPolicy.ScrollBarAlwaysOff
          )""",
    1,
)

# A doua configurare, aplicată ulterior în configurarea fontului.
marker = "# DTC_TABLE_LAYOUT_PATCH_V8"
marker_pos = source.find(marker)

if marker_pos < 0:
    sys.exit("ERROR: Markerul V8 nu există. Fișierul nu a fost modificat.")

second_block = """          header = self.dtc_table.horizontalHeader()
          header.setFont(hex_font)
          header.setMinimumSectionSize(28)
          header.setSectionResizeMode(
              QHeaderView.ResizeMode.Stretch
          )
          header.setStretchLastSection(False)

"""

source = replace_block(
    source,
    "          header = self.dtc_table.horizontalHeader()",
    "          self.dtc_table.verticalHeader().setSectionResizeMode(",
    second_block,
    marker_pos,
)

# Verificare sintaxă înainte de salvare.
check = Path("/tmp/uds_diagnostics_v9_check.py")
check.write_text(source, encoding="utf-8")

try:
    py_compile.compile(str(check), doraise=True)
except py_compile.PyCompileError as exc:
    sys.exit(f"ERROR sintaxă: {exc}")

# Backup și salvare.
backup_dir = Path("backups")
backup_dir.mkdir(exist_ok=True)

backup = backup_dir / (
    f"uds_diagnostics_{datetime.now():%Y%m%d_%H%M%S}_v9.bak"
)

shutil.copy2(target, backup)
target.write_text(source, encoding="utf-8")

print("SUCCESS: Patch V9 aplicat.")
print("Toate cele 8 coloane folosesc ResizeMode.Stretch.")
print("Scroll orizontal dezactivat.")
print(f"Backup: {backup}")
print("Sintaxă Python: OK")
