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
        """        self.tester_present_timer.timeout.connect(
            self.send_automatic_tester_present
        )
""",
        """        self.tester_present_timer.timeout.connect(
            self.send_automatic_tester_present
        )
        self._tester_present_consecutive_failures = 0
        self.TESTER_PRESENT_MAX_FAILURES = 3
""",
    ),
    (
        """        self.tester_present_timer.start()

        try:
""",
        """        self._tester_present_consecutive_failures = 0
        self.tester_present_timer.start()

        try:
""",
    ),
    (
        """        was_active = self.tester_present_timer.isActive()
        self.tester_present_timer.stop()
""",
        """        was_active = self.tester_present_timer.isActive()
        self.tester_present_timer.stop()
        self._tester_present_consecutive_failures = 0
""",
    ),
    (
        """        if response is None:
            self._set_status_label(self.ecu_communication_label, 
                "No ECU response"
            )
            self.stop_automatic_tester_present(log_event=True)
            self.log(
                "Automatic Tester Present stopped: "
                "no valid ECU response."
            )
            return
""",
        """        if response is None:
            self._tester_present_consecutive_failures += 1
            failures = self._tester_present_consecutive_failures
            maximum = self.TESTER_PRESENT_MAX_FAILURES

            self.log(
                f"Automatic Tester Present: no response "
                f"({failures}/{maximum} consecutive failures)."
            )

            if failures >= maximum:
                self._set_status_label(
                    self.ecu_communication_label,
                    "No ECU response"
                )
                self.stop_automatic_tester_present(log_event=True)
                self.log(
                    "Automatic Tester Present stopped after "
                    f"{maximum} consecutive failures."
                )
            return

        self._tester_present_consecutive_failures = 0
""",
    ),
]

for old, new in changes:
    if source.count(old) != 1:
        sys.exit(
            "ERROR: A target code section was not found exactly once. "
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

    print("SUCCESS: Automatic Tester Present improved.")
    print("Maximum consecutive failures: 3")
    print("Interval unchanged: 2 seconds")
    print("Python syntax: OK")
    print("Git diff check: OK")

except Exception:
    shutil.copy2(backup, target)
    print("ERROR: Validation failed. Original file restored.")
    raise
