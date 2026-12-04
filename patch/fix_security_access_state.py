from pathlib import Path
from datetime import datetime
import shutil
import subprocess
import sys

target = Path("gui/uds_diagnostics.py")
if not target.is_file():
    sys.exit(f"ERROR: Missing file: {target}")

source = target.read_text(encoding="utf-8")

changes = [
    (
        """        if not enabled:
            self.stop_automatic_tester_present(log_event=True)

            self.active_session = None
""",
        """        if not enabled:
            self.stop_automatic_tester_present(log_event=True)

            self.security_seed = None
            self.security_unlocked = False
            self.set_security_status(False)

            self.active_session = None
""",
    ),
    (
        """        self.tester_present_timer.stop()
        self.monitor_timer.stop()
        self.roe_monitor_timer.stop()

        super().closeEvent(event)
""",
        """        self.tester_present_timer.stop()
        self.monitor_timer.stop()
        self.roe_monitor_timer.stop()

        self.security_seed = None
        self.security_unlocked = False
        self.set_security_status(False)

        super().closeEvent(event)
""",
    ),
]

for old, new in changes:
    if source.count(old) != 1:
        sys.exit(
            "ERROR: Expected code section not found exactly once. "
            "No project file was modified."
        )
    source = source.replace(old, new, 1)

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
    target.write_text(source, encoding="utf-8")

    subprocess.run(
        [sys.executable, "-m", "py_compile", str(target)],
        check=True
    )
    subprocess.run(
        ["git", "diff", "--check", "--", str(target)],
        check=True
    )

    print("SUCCESS: Security Access state reset improved.")
    print("Seed cleared on CAN disconnect and window close.")
    print("Security state returns to Locked.")
except Exception:
    shutil.copy2(backup, target)
    print("ERROR: Validation failed. Original file restored.")
    raise
