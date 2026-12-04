from pathlib import Path
from datetime import datetime
import py_compile
import shutil
import sys

target = Path("gui/uds_diagnostics.py")

if not target.exists():
    print("ERROR: Nu găsesc gui/uds_diagnostics.py")
    sys.exit(1)

source = target.read_text(encoding="utf-8")

old = '''        dtc_header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        dtc_header.setStretchLastSection(False)

        # Lățimi compacte, aproximativ 893 px în total.
        dtc_column_widths = (92, 66, 110, 160, 90, 95, 110, 80)
        for column, width in enumerate(dtc_column_widths):
            dtc_header.resizeSection(column, width)
'''

new = '''        dtc_header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        dtc_header.setMinimumSectionSize(42)

        # Coloane compacte; ultima se adaptează automat la spațiul disponibil.
        dtc_column_widths = (70, 50, 72, 82, 72, 62, 72, 58)
        for column, width in enumerate(dtc_column_widths):
            dtc_header.resizeSection(column, width)

        dtc_header.setStretchLastSection(True)
'''

if source.count(old) != 1:
    print("ERROR: Blocul așteptat nu a fost găsit exact o singură dată.")
    print("Fișierul nu a fost modificat.")
    sys.exit(1)

updated = source.replace(old, new, 1)

# Verifică sintaxa înainte de a modifica fișierul original.
check_file = Path("/tmp/uds_diagnostics_v7_check.py")
check_file.write_text(updated, encoding="utf-8")

try:
    py_compile.compile(str(check_file), doraise=True)
except py_compile.PyCompileError as exc:
    print(f"ERROR: Verificarea sintaxei a eșuat: {exc}")
    sys.exit(1)

backup = Path("backups") / (
    f"uds_diagnostics_{datetime.now():%Y%m%d_%H%M%S}_v7.bak"
)
shutil.copy2(target, backup)

target.write_text(updated, encoding="utf-8")

print("SUCCESS: Patch V7 aplicat.")
print("Coloane compacte; Severity se extinde automat.")
print(f"Backup: {backup}")
print("Sintaxă Python: OK")
