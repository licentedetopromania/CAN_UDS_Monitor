from pathlib import Path
from datetime import datetime
import py_compile
import subprocess
import sys

target = Path("gui/uds_diagnostics.py")

if not target.is_file():
    print("EROARE: gui/uds_diagnostics.py nu există.")
    sys.exit(1)

source = target.read_text(encoding="utf-8")

marker = "# LIVE_DATA_SAFE_ASYNC_CLOSE"
if marker in source:
    print("Corecția este deja aplicată. Nu modific nimic.")
    sys.exit(0)

old = '''    def closeEvent(self, event):
        """Oprește timer-ele când fereastra este închisă."""
        self.stop_live_data()
        self.tester_present_timer.stop()
        self.monitor_timer.stop()
        self.roe_monitor_timer.stop()

        self.security_seed = None
        self.security_unlocked = False
        self.set_security_status(False)

        super().closeEvent(event)
'''

new = '''    def closeEvent(self, event):
        """Închide fereastra numai după oprirea worker-ului Live Data."""
        # LIVE_DATA_SAFE_ASYNC_CLOSE
        worker = self._live_data_worker

        if worker is not None and worker.isRunning():
            worker.requestInterruption()
            self._set_live_data_status(
                "Live Data: Waiting for worker to stop", "waiting"
            )
            event.ignore()

            if not getattr(self, "_close_pending", False):
                self._close_pending = True
                worker.finished.connect(self.close)

            # Acoperă cazul în care worker-ul se termină chiar
            # în momentul conectării semnalului.
            if not worker.isRunning():
                self.close()

            return

        self._close_pending = False
        self.stop_live_data()

        self.tester_present_timer.stop()
        self.monitor_timer.stop()
        self.roe_monitor_timer.stop()

        self.security_seed = None
        self.security_unlocked = False
        self.set_security_status(False)

        super().closeEvent(event)
'''

if source.count(old) != 1:
    print(
        "EROARE: Metoda closeEvent nu corespunde exact versiunii "
        "așteptate. Fișierul nu a fost modificat."
    )
    sys.exit(1)

backup_dir = Path("backups")
patch_dir = Path("patch")
backup_dir.mkdir(exist_ok=True)
patch_dir.mkdir(exist_ok=True)

timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
backup = backup_dir / f"uds_diagnostics_before_safe_close_{timestamp}.py"

backup.write_text(source, encoding="utf-8")
print(f"Backup creat: {backup}")

target.write_text(source.replace(old, new, 1), encoding="utf-8")

try:
    py_compile.compile(str(target), doraise=True)
    print("OK: python3 -m py_compile gui/uds_diagnostics.py")

    subprocess.run(["git", "diff", "--check"], check=True)
    print("OK: git diff --check")

except Exception as error:
    print(f"EROARE la verificare: {error}")
    print(f"Backup original: {backup}")
    sys.exit(1)

print("Corecție aplicată cu succes.")
print("Închiderea ferestrei va aștepta terminarea worker-ului Live Data.")
print("Celelalte funcționalități nu au fost modificate.")
