from pathlib import Path
from datetime import datetime
import shutil
import subprocess
import sys

target = Path("gui/uds_diagnostics.py")

needle = '''        """Execută comenzile Start, Stop, Report și Clear."""

        try:
'''

replacement = '''        """Execută comenzile Start, Stop, Report și Clear."""

        # ROE Start necesită Extended Diagnostic Session (0x03).
        # Activăm sesiunea numai dacă nu este deja activă.
        if subfunction == 0x05 and self.active_session != 0x03:
            self.log(
                "ROE Start: activating Extended Diagnostic Session (0x03)."
            )

            session_response = self.execute_request(
                bytes([0x10, 0x03]),
                "Diagnostic Session Control (automatic for ROE Start)"
            )

            if session_response is None:
                return

            if not session_response.get("positive", False):
                QMessageBox.warning(
                    self,
                    "ROE Start",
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
                    "ROE Start",
                    "ECU did not confirm Extended Diagnostic Session (0x03)."
                )
                return

            self.update_active_session(0x03)
            self.log("Extended Diagnostic Session activated for ROE Start.")

        try:
'''

if not target.is_file():
    sys.exit(f"ERROR: File not found: {target}")

source = target.read_text(encoding="utf-8")

if source.count(needle) != 1:
    sys.exit(
        "ERROR: Expected code location was not found exactly once. "
        "No project file was modified."
    )

backup_dir = Path("backups")
backup_dir.mkdir(exist_ok=True)

timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
backup = backup_dir / f"uds_diagnostics.py.{timestamp}.bak"

shutil.copy2(target, backup)
print(f"Backup created: {backup}")

try:
    target.write_text(source.replace(needle, replacement, 1), encoding="utf-8")

    subprocess.run(
        [sys.executable, "-m", "py_compile", str(target)],
        check=True
    )
    subprocess.run(
        ["git", "diff", "--check", "--", str(target)],
        check=True
    )

    print("SUCCESS: ROE Extended Session patch applied.")
    print("Python syntax check: OK")
    print("Git diff check for modified file: OK")

except Exception:
    shutil.copy2(backup, target)
    print("ERROR: Validation failed. Original file restored from backup.")
    raise
