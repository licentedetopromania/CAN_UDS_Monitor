from pathlib import Path
from datetime import datetime
import shutil
import ast
import sys

target = Path("gui/can_transmit.py")
source = target.read_text(encoding="utf-8")

old = '''    def clear_history(self):
        self.history_table.setRowCount(0)
'''

new = '''    def clear_history(self):
        if self.history_table.rowCount() == 0:
            return

        reply = QMessageBox.question(
            self,
            "Clear TX History",
            "Are you sure you want to delete all TX history entries?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No
        )

        if reply == QMessageBox.Yes:
            self.history_table.setRowCount(0)
'''

if source.count(old) != 1:
    sys.exit("PATCH ANULAT: metoda clear_history nu corespunde exact. Fisierul nu a fost modificat.")

updated = source.replace(old, new, 1)

try:
    ast.parse(updated)
except SyntaxError as exc:
    sys.exit(f"PATCH ANULAT: eroare de sintaxa: {exc}")

backup_dir = Path("backups")
backup_dir.mkdir(exist_ok=True)
backup = backup_dir / f"can_transmit_before_clear_history_{datetime.now():%Y%m%d_%H%M%S}.py"

shutil.copy2(target, backup)
target.write_text(updated, encoding="utf-8")

print("======================================")
print(" CAN TRANSMIT - CLEAR TX HISTORY")
print("======================================")
print(f"Backup: {backup}")
print("Confirmare Yes / No: OK")
print("Statisticile TX nu sunt modificate: OK")
print("Metoda existenta actualizata: OK")
print("Sintaxa Python: OK")
