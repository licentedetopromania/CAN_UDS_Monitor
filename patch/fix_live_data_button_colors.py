from pathlib import Path
from datetime import datetime
import subprocess
import sys
import py_compile

target = Path("gui/uds_diagnostics.py")
source = target.read_text(encoding="utf-8")

marker = "# LIVE_DATA_INDIVIDUAL_BUTTON_STYLES"
if marker in source:
    print("Patch-ul pentru culori este deja aplicat. Nu modific nimic.")
    sys.exit(0)

anchor = (
    '        self.live_data_start_button = QPushButton("Start Live Data")\n'
    '        self.live_data_stop_button = QPushButton("Stop Live Data")\n'
    '        self.live_data_stop_button.setEnabled(False)\n'
)

if source.count(anchor) != 1:
    print("EROARE: Nu am găsit exact zona așteptată. Fișierul nu a fost modificat.")
    sys.exit(1)

backup_dir = Path("backups")
backup_dir.mkdir(exist_ok=True)
timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
backup = backup_dir / f"uds_diagnostics_before_button_colors_{timestamp}.py"
backup.write_text(source, encoding="utf-8")
print(f"Backup creat: {backup}")

styles = '''
        # LIVE_DATA_INDIVIDUAL_BUTTON_STYLES
        # Stiluri locale: afectează exclusiv aceste două butoane.
        self.live_data_start_button.setStyleSheet("""
            QPushButton {
                background-color: #16A34A;
                color: white;
                font-weight: 700;
                border: 1px solid #15803D;
                border-radius: 6px;
                padding: 8px 14px;
            }
            QPushButton:hover {
                background-color: #15803D;
            }
            QPushButton:pressed {
                background-color: #166534;
            }
            QPushButton:disabled {
                background-color: #166534;
                color: #E5E7EB;
                border: 1px solid #14532D;
            }
        """)

        self.live_data_stop_button.setStyleSheet("""
            QPushButton {
                background-color: #DC2626;
                color: white;
                font-weight: 700;
                border: 1px solid #B91C1C;
                border-radius: 6px;
                padding: 8px 14px;
            }
            QPushButton:hover {
                background-color: #B91C1C;
            }
            QPushButton:pressed {
                background-color: #991B1B;
            }
            QPushButton:disabled {
                background-color: #991B1B;
                color: #E5E7EB;
                border: 1px solid #7F1D1D;
            }
        """)
'''

updated = source.replace(anchor, anchor + styles, 1)
target.write_text(updated, encoding="utf-8")

try:
    py_compile.compile(str(target), doraise=True)
    print("OK: python3 -m py_compile gui/uds_diagnostics.py")

    subprocess.run(["git", "diff", "--check"], check=True)
    print("OK: git diff --check")
except Exception as exc:
    print(f"EROARE la verificare: {exc}")
    print(f"Backup-ul original este păstrat în: {backup}")
    sys.exit(1)

print("Patch aplicat. Au fost stilizate exclusiv butoanele Start Live Data și Stop Live Data.")
