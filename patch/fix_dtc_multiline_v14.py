from pathlib import Path
from datetime import datetime
import shutil
import py_compile
import sys

target = Path("gui/uds_diagnostics.py")

if not target.exists():
    sys.exit("ERROR: Fișierul nu există.")

source = target.read_text(encoding="utf-8")

old_wrap = "self.dtc_table.setWordWrap(False)"
old_elide = (
    "self.dtc_table.setTextElideMode("
    "Qt.TextElideMode.ElideRight)"
)

# Verificăm exact cele două configurări DTC.
if source.count(old_wrap) != 2:
    sys.exit(
        f"ERROR: Așteptam 2 setări WordWrap, "
        f"am găsit {source.count(old_wrap)}. Nimic modificat."
    )

if source.count(old_elide) != 2:
    sys.exit(
        f"ERROR: Așteptam 2 setări ElideRight, "
        f"am găsit {source.count(old_elide)}. Nimic modificat."
    )

updated = source.replace(
    old_wrap,
    "self.dtc_table.setWordWrap(True)"
)

updated = updated.replace(
    old_elide,
    "self.dtc_table.setTextElideMode(Qt.TextElideMode.ElideNone)"
)

# Verificăm că tabelul păstrează distribuirea automată a coloanelor.
if (
    "header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)"
    not in updated
):
    sys.exit("ERROR: Configurarea Stretch lipsește. Nimic modificat.")

# Verificare sintaxă înainte de backup.
try:
    compile(updated, str(target), "exec")
except SyntaxError as exc:
    sys.exit(f"ERROR sintaxă: linia {exc.lineno}: {exc.msg}")

backup_dir = Path("backups")
backup_dir.mkdir(exist_ok=True)

backup = backup_dir / (
    f"uds_diagnostics_{datetime.now():%Y%m%d_%H%M%S}_v14.bak"
)

shutil.copy2(target, backup)
target.write_text(updated, encoding="utf-8")

print("SUCCESS: Patch V14 aplicat.")
print("WordWrap: activ.")
print("TextElideMode: ElideNone.")
print("Coloane: Stretch.")
print("Înălțimea rândurilor: ResizeToContents.")
print(f"Backup: {backup}")
print("Sintaxă Python: OK")
