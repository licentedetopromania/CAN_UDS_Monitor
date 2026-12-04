from pathlib import Path
from datetime import datetime
import shutil
import subprocess
import sys

target = Path("gui/uds_diagnostics.py")
source = target.read_text(encoding="utf-8")

anchor = '''        response = self.execute_request(
            request,
            "ROE Configure Event"
        )
'''

addition = '''        # ROE Configure necesită Extended Diagnostic Session (0x03).
        # Activăm sesiunea numai dacă nu este deja activă.
        if self.active_session != 0x03:
            self.log(
                "ROE Configure: activating Extended Diagnostic Session (0x03)."
            )

            session_response = self.execute_request(
                bytes([0x10, 0x03]),
                "Diagnostic Session Control (automatic for ROE Configure)"
            )

            if session_response is None:
                return

            if not session_response.get("positive", False):
                QMessageBox.warning(
                    self,
                    "ROE Configuration",
                    "Could not activate Extended Diagnostic Session. "
                    + session_response.get("description", "Unknown error")
                )
                return

            session_payload = session_response.get("payload", b"")

            if not session_payload or session_payload[0] != 0x03:
                self.log(
                    "ERROR: ECU returned an unexpected session response."
                )
                QMessageBox.warning(
                    self,
                    "ROE Configuration",
                    "ECU did not confirm Extended Diagnostic Session (0x03)."
                )
                return

            self.update_active_session(0x03)
            self.log("Extended Diagnostic Session activated for ROE Configure.")

        response = self.execute_request(
            request,
            "ROE Configure Event"
        )
'''

if not target.is_file():
    sys.exit(f"ERROR: Missing file: {target}")

if source.count(anchor) != 1:
    sys.exit("ERROR: Expected insertion point not found exactly once. No changes made.")

backup_dir = Path("backups")
backup_dir.mkdir(exist_ok=True)
backup = backup_dir / (
    "uds_diagnostics.py."
    + datetime.now().strftime("%Y%m%d_%H%M%S")
    + ".bak"
)

shutil.copy2(target, backup)
print(f"Backup created: {backup}")

try:
    target.write_text(source.replace(anchor, addition, 1), encoding="utf-8")
    subprocess.run([sys.executable, "-m", "py_compile", str(target)], check=True)
    subprocess.run(["git", "diff", "--check"], check=True)
    print("SUCCESS: Extended Session is now checked before ROE Configure.")
    print("Python syntax: OK")
    print("Git diff check: OK")
except Exception:
    shutil.copy2(backup, target)
    print("Validation failed. Original file restored from backup.")
    raise
