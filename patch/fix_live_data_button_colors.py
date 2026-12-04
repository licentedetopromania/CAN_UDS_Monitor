from pathlib import Path
from datetime import datetime
import shutil
import sys

target = Path("gui/uds_diagnostics.py")
if not target.is_file():
    sys.exit(f"Fișierul nu există: {target}")

source = target.read_text(encoding="utf-8")
marker = "# LIVE_DATA_BUTTON_COLORS_V2"

if marker in source:
    sys.exit("Stilurile V2 sunt deja prezente. Nu s-a modificat nimic.")

anchor = '        self.live_data_stop_button.setEnabled(False)\n'
if source.count(anchor) != 1:
    sys.exit("Nu am găsit exact ancora necesară. Nu s-a modificat nimic.")

backup_dir = Path("backups")
backup_dir.mkdir(exist_ok=True)
stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
backup = backup_dir / f"uds_diagnostics_before_button_colors_{stamp}.py"
shutil.copy2(target, backup)

styles = '''
        # LIVE_DATA_BUTTON_COLORS_V2
        self.live_data_start_button.setObjectName("liveDataStartButton")
        self.live_data_stop_button.setObjectName("liveDataStopButton")

        self.live_data_start_button.setStyleSheet("""
            QPushButton#liveDataStartButton {
                background-color: #16A34A;
                color: #FFFFFF;
                font-weight: 700;
                border: 1px solid #15803D;
                border-radius: 6px;
                padding: 8px 14px;
            }
            QPushButton#liveDataStartButton:hover {
                background-color: #15803D;
            }
            QPushButton#liveDataStartButton:pressed {
                background-color: #166534;
            }
            QPushButton#liveDataStartButton:disabled {
                background-color: #14532D;
                color: #D1FAE5;
                border: 1px solid #166534;
            }
        """)

        self.live_data_stop_button.setStyleSheet("""
            QPushButton#liveDataStopButton {
                background-color: #DC2626;
                color: #FFFFFF;
                font-weight: 700;
                border: 1px solid #B91C1C;
                border-radius: 6px;
                padding: 8px 14px;
            }
            QPushButton#liveDataStopButton:hover {
                background-color: #B91C1C;
            }
            QPushButton#liveDataStopButton:pressed {
                background-color: #991B1B;
            }
            QPushButton#liveDataStopButton:disabled {
                background-color: #7F1D1D;
                color: #FEE2E2;
                border: 1px solid #991B1B;
            }
        """)
'''

updated = source.replace(anchor, anchor + styles, 1)
target.write_text(updated, encoding="utf-8")
print(f"Modificare aplicată. Backup: {backup}")
