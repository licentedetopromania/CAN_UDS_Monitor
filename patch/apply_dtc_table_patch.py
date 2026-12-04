from pathlib import Path
from datetime import datetime
import shutil
import sys

ROOT = Path.cwd()
TARGET = ROOT / "gui" / "uds_diagnostics.py"
PATCH_DIR = ROOT / "patch"
BACKUP_DIR = ROOT / "backups"

if not TARGET.is_file():
    sys.exit("ERROR: Run this script from the CAN_UDS_Monitor root folder.")

source = TARGET.read_text(encoding="utf-8")

if "DTC_TABLE_LAYOUT_PATCH_V1" in source:
    sys.exit("Patch already applied. No changes made.")

old_size = """        self.dtc_table.setMinimumHeight(160)
        self.dtc_table.setMaximumHeight(260)
"""

new_size = """        self.dtc_table.setMinimumHeight(190)
        self.dtc_table.setMaximumHeight(360)
        self.dtc_table.setMinimumWidth(1300)
"""

old_layout = """        # Tabel DTC: toate cele 8 coloane se adaptează la lățimea disponibilă.
        self.dtc_table.setFont(hex_font)
        self.dtc_table.setWordWrap(True)
        self.dtc_table.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.dtc_table.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.dtc_table.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        header = self.dtc_table.horizontalHeader()
        header.setFont(hex_font)
        header.setStretchLastSection(True)
        header.setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )

        self.dtc_table.verticalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
"""

new_layout = """        # DTC_TABLE_LAYOUT_PATCH_V1
        # Tabel DTC: coloane lizibile si scroll orizontal.
        self.dtc_table.setFont(hex_font)
        self.dtc_table.setWordWrap(True)
        self.dtc_table.setTextElideMode(Qt.TextElideMode.ElideNone)

        self.dtc_table.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self.dtc_table.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self.dtc_table.setHorizontalScrollMode(
            QTableWidget.ScrollMode.ScrollPerPixel
        )
        self.dtc_table.setVerticalScrollMode(
            QTableWidget.ScrollMode.ScrollPerPixel
        )

        header = self.dtc_table.horizontalHeader()
        header.setFont(hex_font)
        header.setStretchLastSection(False)
        header.setSectionResizeMode(
            QHeaderView.ResizeMode.Interactive
        )

        column_widths = (
            110, 80, 150, 230,
            300, 150, 170, 110
        )

        for column, width in enumerate(column_widths):
            header.resizeSection(column, width)

        self.dtc_table.verticalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
"""

if source.count(old_size) != 1:
    sys.exit("ERROR: Table size block not found exactly once.")

if source.count(old_layout) != 1:
    sys.exit("ERROR: Table layout block not found exactly once.")

# Prepare patched content before touching the original.
patched = source.replace(old_size, new_size, 1)
patched = patched.replace(old_layout, new_layout, 1)

# Validate Python syntax before writing.
try:
    compile(patched, str(TARGET), "exec")
except SyntaxError as error:
    sys.exit(f"ERROR: Patch syntax validation failed: {error}")

timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
backup = BACKUP_DIR / f"uds_diagnostics_{timestamp}.py.bak"

BACKUP_DIR.mkdir(parents=True, exist_ok=True)
PATCH_DIR.mkdir(parents=True, exist_ok=True)

shutil.copy2(TARGET, backup)

try:
    TARGET.write_text(patched, encoding="utf-8")
    compile(TARGET.read_text(encoding="utf-8"), str(TARGET), "exec")
except Exception as error:
    shutil.copy2(backup, TARGET)
    sys.exit(f"ERROR: Patch failed. Original restored. {error}")

print("\nSUCCESS: DTC table patch applied.")
print(f"Modified: {TARGET}")
print(f"Backup:   {backup}")
print("Python syntax: OK")
print("CAN/UDS logic: unchanged")
print("\nRestart the desktop application to see the changes.")
