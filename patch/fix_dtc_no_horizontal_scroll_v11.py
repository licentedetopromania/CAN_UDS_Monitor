from pathlib import Path
from datetime import datetime
import shutil
import py_compile
import sys

target = Path("gui/uds_diagnostics.py")

if not target.exists():
    sys.exit("ERROR: Fișierul nu există.")

source = target.read_text(encoding="utf-8")

# Identificăm a doua configurare, cea care suprascrie coloanele.
first = source.find("dtc_header = self.dtc_table.horizontalHeader()")
start = source.find(
    "header = self.dtc_table.horizontalHeader()",
    first + 1
)

end = source.find(
    "self.dtc_table.verticalHeader().setSectionResizeMode(",
    start
)

if first < 0 or start < 0 or end < 0:
    sys.exit("ERROR: Nu am identificat ambele configurări DTC.")

line_start = source.rfind("\n", 0, start) + 1
indent = source[line_start:start]

replacement = """header = self.dtc_table.horizontalHeader()
header.setFont(hex_font)
header.setMinimumSectionSize(35)

# Toate coloanele se adapteaza la latimea disponibila.
header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
header.setStretchLastSection(False)

"""

replacement = "".join(
    indent + line if line.strip() else line
    for line in replacement.splitlines(keepends=True)
)

updated = source[:line_start] + replacement + source[end:]

# Dezactivăm scroll-ul orizontal în ambele configurări ale tabelului DTC.
old_policy = """self.dtc_table.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )"""

new_policy = """self.dtc_table.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )"""

if updated.count(old_policy) != 2:
    sys.exit(
        "ERROR: Nu am găsit exact două setări ale scroll-ului DTC. "
        "Fișierul nu a fost modificat."
    )

updated = updated.replace(old_policy, new_policy)

# Verificăm sintaxa înainte de backup și salvare.
check = Path("/tmp/uds_diagnostics_v11_check.py")
check.write_text(updated, encoding="utf-8")

try:
    py_compile.compile(str(check), doraise=True)
except py_compile.PyCompileError as exc:
    sys.exit(f"ERROR sintaxă: {exc}")

backup_dir = Path("backups")
backup_dir.mkdir(exist_ok=True)

backup = backup_dir / (
    f"uds_diagnostics_{datetime.now():%Y%m%d_%H%M%S}_v11.bak"
)

shutil.copy2(target, backup)
target.write_text(updated, encoding="utf-8")

print("SUCCESS: Patch V11 aplicat.")
print("A doua configurare nu mai suprascrie coloanele.")
print("Toate cele 8 coloane folosesc ResizeMode.Stretch.")
print("Scroll orizontal dezactivat în ambele configurări.")
print(f"Backup: {backup}")
print("Sintaxă Python: OK")
