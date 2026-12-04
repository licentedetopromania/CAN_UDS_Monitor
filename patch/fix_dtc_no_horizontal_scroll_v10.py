from pathlib import Path
from datetime import datetime
import shutil
import py_compile
import sys

target = Path("gui/uds_diagnostics.py")
if not target.exists():
    sys.exit("ERROR: Fișierul nu există.")

source = target.read_text(encoding="utf-8")

# 1. Corectează prima configurare DTC.
start1 = source.find("dtc_header = self.dtc_table.horizontalHeader()")
end1 = source.find(
    "self.dtc_table.setHorizontalScrollBarPolicy(",
    start1
)

if start1 < 0 or end1 < 0:
    sys.exit("ERROR: Prima configurare DTC nu a fost găsită.")

line_start1 = source.rfind("\n", 0, start1) + 1
indent1 = source[line_start1:start1]

block1 = """dtc_header = self.dtc_table.horizontalHeader()
dtc_header.setMinimumSectionSize(28)
dtc_header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
dtc_header.setStretchLastSection(False)

"""

# 2. Corectează configurarea ulterioară care suprascrie prima.
marker = "# DTC_TABLE_LAYOUT_PATCH_V8"
marker_pos = source.find(marker)

if marker_pos < 0:
    sys.exit("ERROR: Nu există markerul V8. Fișierul nu a fost modificat.")

start2 = source.find(
    "header = self.dtc_table.horizontalHeader()",
    marker_pos
)
end2 = source.find(
    "self.dtc_table.verticalHeader().setSectionResizeMode(",
    start2
)

if start2 < 0 or end2 < 0:
    sys.exit("ERROR: A doua configurare DTC nu a fost găsită.")

line_start2 = source.rfind("\n", 0, start2) + 1
indent2 = source[line_start2:start2]

block2 = """header = self.dtc_table.horizontalHeader()
header.setFont(hex_font)
header.setMinimumSectionSize(28)
header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
header.setStretchLastSection(False)

"""

def indent_block(block, indent):
    return "".join(
        indent + line if line.strip() else line
        for line in block.splitlines(keepends=True)
    )

# Înlocuim de la începutul liniei pentru a păstra indentarea corectă.
updated = (
    source[:line_start1]
    + indent_block(block1, indent1)
    + source[end1:]
)

# Recalculăm pozițiile după prima înlocuire.
marker_pos = updated.find(marker)
start2 = updated.find(
    "header = self.dtc_table.horizontalHeader()",
    marker_pos
)
end2 = updated.find(
    "self.dtc_table.verticalHeader().setSectionResizeMode(",
    start2
)

line_start2 = updated.rfind("\n", 0, start2) + 1
indent2 = updated[line_start2:start2]

updated = (
    updated[:line_start2]
    + indent_block(block2, indent2)
    + updated[end2:]
)

# Bara orizontală trebuie dezactivată în ambele configurări.
updated = updated.replace(
    "Qt.ScrollBarPolicy.ScrollBarAsNeeded",
    "Qt.ScrollBarPolicy.ScrollBarAsNeeded"
)

# Verificare sintaxă înainte de salvarea fișierului.
check = Path("/tmp/uds_diagnostics_v10_check.py")
check.write_text(updated, encoding="utf-8")

try:
    py_compile.compile(str(check), doraise=True)
except py_compile.PyCompileError as exc:
    sys.exit(f"ERROR sintaxă: {exc}")

backup_dir = Path("backups")
backup_dir.mkdir(exist_ok=True)
backup = backup_dir / (
    f"uds_diagnostics_{datetime.now():%Y%m%d_%H%M%S}_v10.bak"
)

shutil.copy2(target, backup)
target.write_text(updated, encoding="utf-8")

print("SUCCESS: Patch V10 aplicat.")
print("Ambele configurări DTC folosesc ResizeMode.Stretch.")
print(f"Backup: {backup}")
print("Sintaxă Python: OK")
