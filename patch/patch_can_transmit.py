from pathlib import Path
from datetime import datetime
import shutil
import py_compile
import sys

target = Path("gui/can_transmit.py")
backup_dir = Path("backups")

if not target.is_file():
    sys.exit("EROARE: Ruleaza scriptul din directorul repository-ului.")

source = target.read_text(encoding="utf-8")

old_timestamp = '''        timestamp = datetime.now().strftime(
            "%H:%M:%S.%f"
        )[:-3]'''

new_timestamp = '''        timestamp = datetime.now().strftime(
            "%Y-%m-%d %H:%M:%S.%f"
        )[:-3]'''

if new_timestamp in source:
    sys.exit("Modificarea timestamp exista deja. Nimic de schimbat.")

if old_timestamp not in source:
    sys.exit("EROARE: Nu am identificat blocul timestamp asteptat. "
             "Fisierul nu a fost modificat.")

# Backup inainte de orice modificare
backup_dir.mkdir(parents=True, exist_ok=True)
stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
backup = backup_dir / f"can_transmit_{stamp}.py"
shutil.copy2(target, backup)

# Modificare limitata la TX History
updated = source.replace(old_timestamp, new_timestamp, 1)

# Scriere atomica
temp = target.with_suffix(".py.tmp")
temp.write_text(updated, encoding="utf-8")
temp.replace(target)

try:
    py_compile.compile(str(target), doraise=True)
except Exception as error:
    shutil.copy2(backup, target)
    sys.exit(f"EROARE sintaxa. Backup restaurat: {error}")

print("======================================")
print(" CAN TRANSMIT - PATCH APLICAT")
print("======================================")
print(f"Fisier modificat: {target}")
print(f"Backup: {backup}")
print("TX History foloseste acum timestamp complet.")
print("Verificare sintaxa Python: OK")
