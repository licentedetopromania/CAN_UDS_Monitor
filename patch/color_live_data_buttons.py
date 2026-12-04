from pathlib import Path
from datetime import datetime
import shutil
import subprocess
import sys

target = Path("gui/uds_diagnostics.py")
source = target.read_text(encoding="utf-8")

anchor = '''        self.live_data_stop_button.setEnabled(False)
'''
if source.count(anchor) != 1:
    sys.exit("Nu am găsit poziția exactă pentru stilizarea butoanelor.")

if "LIVE_DATA_BUTTON_COLORS" in source:
    sys.exit("Culorile butoanelor par deja aplicate.")

backup_dir = Path("backups")
backup_dir.mkdir(exist_ok=True)
backup = backup_dir / (
    "uds_diagnostics_before_live_button_colors_"
    + datetime.now().strftime("%Y%m%d_%H%M%S") + ".py"
)
shutil.copy2(target, backup)

replacement = anchor + '''
        # LIVE_DATA_BUTTON_COLORS
        self.live_data_start_button.setStyleSheet("""
            QPushButton {
                background-color: #16A34A;
                color: white;
                font-weight: 700;
                border: none;
                border-radius: 6px;
                padding: 8px 14px;
            }
            QPushButton:hover {
                background-color: #15803D;
            }
            QPushButton:disabled {
                background-color: #9CA3AF;
                color: #E5E7EB;
            }
        """)

        self.live_data_stop_button.setStyleSheet("""
            QPushButton {
                background-color: #DC2626;
                color: white;
                font-weight: 700;
                border: none;
                border-radius: 6px;
                padding: 8px 14px;
            }
            QPushButton:hover {
                background-color: #B91C1C;
            }
            QPushButton:disabled {
                background-color: #9CA3AF;
                color: #E5E7EB;
            }
        """)
'''

try:
    source = source.replace(anchor, replacement, 1)
    target.write_text(source, encoding="utf-8")

    for command in (
        [sys.executable, "-m", "py_compile", str(target)],
        ["git", "diff", "--check"],
    ):
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)

    print("SUCCESS: butoanele Start verde și Stop roșu.")
    print("Backup:", backup)
    print("py_compile: OK")
    print("git diff --check: OK")

except Exception as error:
    shutil.copy2(backup, target)
    print("EROARE:", error)
    print("Fișierul a fost restaurat.")
    sys.exit(1)
