from pathlib import Path
from datetime import datetime
import shutil
import py_compile
import sys

target = Path("gui/uds_diagnostics.py")

if not target.exists():
    sys.exit("ERROR: Fișierul nu există.")

source = target.read_text(encoding="utf-8")

first = source.find(
    "dtc_header = self.dtc_table.horizontalHeader()"
)

second = source.find(
    "header = self.dtc_table.horizontalHeader()",
    first + 1
)

end = source.find(
    "self.dtc_table.verticalHeader().setSectionResizeMode(",
    second
)

if first < 0 or second < 0 or end < 0:
    sys.exit("ERROR: Configurările DTC nu au fost identificate.")

# Înlocuim întregul bloc secundar, inclusiv lățimile vechi.
line_start = source.rfind("\n", 0, second) + 1
end_line = source.rfind("\n", 0, end) + 1
indent = source[line_start:second]

block = """header = self.dtc_table.horizontalHeader()
header.setFont(hex_font)

# Toate cele 8 coloane se adapteaza la latimea tabelului.
header.setMinimumSectionSize(28)
header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
header.setStretchLastSection(False)

# Nu afisam scroll orizontal.
self.dtc_table.setHorizontalScrollBarPolicy(
    Qt.ScrollBarPolicy.ScrollBarAlwaysOff
)
self.dtc_table.setWordWrap(False)
self.dtc_table.setTextElideMode(Qt.TextElideMode.ElideRight)

"""

replacement = "".join(
    indent + line if line.strip() else line
    for line in block.splitlines(keepends=True)
)

updated = source[:line_start] + replacement + source[end_line:]

# Verificăm că vechile lățimi fixe au dispărut din blocul secundar.
check_start = updated.find(
    "header = self.dtc_table.horizontalHeader()",
    first
)
check_end = updated.find(
    "self.dtc_table.verticalHeader().setSectionResizeMode(",
    check_start
)
new_section = updated[check_start:check_end]

if "column_widths" in new_section or "resizeSection(" in new_section:
    sys.exit("ERROR: Au rămas setări vechi de lățime.")

# Verificare sintaxă înainte de backup și salvare.
check_file = Path("/tmp/uds_diagnostics_v12_check.py")
check_file.write_text(updated, encoding="utf-8")

try:
    py_compile.compile(str(check_file), doraise=True)
except py_compile.PyCompileError as exc:
    sys.exit(f"ERROR sintaxă: {exc}")

backup_dir = Path("backups")
backup_dir.mkdir(exist_ok=True)

backup = backup_dir / (
    f"uds_diagnostics_{datetime.now():%Y%m%d_%H%M%S}_v12.bak"
)

shutil.copy2(target, backup)
target.write_text(updated, encoding="utf-8")

print("SUCCESS: Patch V12 aplicat.")
print("Configurarea duplicata a fost corectata.")
print("Toate cele 8 coloane folosesc ResizeMode.Stretch.")
print("Scroll orizontal dezactivat.")
print(f"Backup: {backup}")
print("Sintaxa Python: OK")
