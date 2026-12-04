from pathlib import Path
from datetime import datetime
import py_compile
import subprocess
import sys

target = Path("gui/main_window.py")
source = target.read_text(encoding="utf-8")

marker = "# SAFE_LIVE_DATA_BEFORE_CAN_DISCONNECT"
if marker in source:
    print("Corecția este deja aplicată. Nu modific nimic.")
    sys.exit(0)

anchor = '''        try:
            if self.ecu_adapter is not None:
'''

replacement = '''        try:
            # SAFE_LIVE_DATA_BEFORE_CAN_DISCONNECT
            # Oprește Live Data înainte de închiderea magistralei CAN.
            self.uds_diagnostics.stop_live_data()

            worker = self.uds_diagnostics._live_data_worker
            if worker is not None and worker.isRunning():
                QMessageBox.warning(
                    self,
                    "CAN Disconnection",
                    "Live Data worker is still running. "
                    "CAN disconnection was cancelled. "
                    "Please wait and try again."
                )
                return

            # Dezactivează controalele și oprește Tester Present
            # înainte de deconectarea fizică.
            self.uds_diagnostics.set_controls_enabled(False)

            if self.ecu_adapter is not None:
'''

if source.count(anchor) != 1:
    print("EROARE: Zona de inserare nu corespunde. Fișierul nu a fost modificat.")
    sys.exit(1)

backup_dir = Path("backups")
backup_dir.mkdir(exist_ok=True)

timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
backup = backup_dir / f"main_window_before_can_disconnect_fix_{timestamp}.py"
backup.write_text(source, encoding="utf-8")
print(f"Backup creat: {backup}")

target.write_text(source.replace(anchor, replacement, 1), encoding="utf-8")

try:
    py_compile.compile(str(target), doraise=True)
    print("OK: python3 -m py_compile gui/main_window.py")

    subprocess.run(["git", "diff", "--check"], check=True)
    print("OK: git diff --check")

except Exception as error:
    print(f"EROARE la verificare: {error}")
    print(f"Backup disponibil: {backup}")
    sys.exit(1)

print("Corecție aplicată cu succes.")
print("CAN nu va fi deconectat cât timp worker-ul Live Data rulează.")
