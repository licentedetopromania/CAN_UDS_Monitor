from pathlib import Path
from datetime import datetime
import re
import shutil
import sys

target = Path("gui/uds_diagnostics.py")
backup_dir = Path("backups")
patch_dir = Path("patch")

if not target.is_file():
    sys.exit("ERROR: Run from CAN_UDS_Monitor root.")

source = target.read_text(encoding="utf-8")

if "DTC_TABLE_LAYOUT_PATCH_V2" in source:
    sys.exit("Patch V2 already applied.")

pattern = (
    r"(?ms)^        # Tabel DTC:.*?"
    r"^        self\.dtc_table\.verticalHeader\(\)"
    r"\.setSectionResizeMode\(\n"
    r"            QHeaderView\.ResizeMode\.ResizeToContents\n"
    r"        \)"
)

replacement = '''        # DTC_TABLE_LAYOUT_PATCH_V2
        # Tabel DTC: coloane lizibile si scroll orizontal.
        self.dtc_table.setFont(hex_font)
        self.dtc_table.setWordWrap(True)
        self.dtc_table.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.dtc_table.setMinimumWidth(1200)
        self.dtc_table.setMinimumHeight(190)
        self.dtc_table.setMaximumHeight(360)

        self.dtc_table.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self.dtc_table.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self.dtc_table.setHorizontalScrollMode(
            QAbstractItemView.ScrollMode.ScrollPerPixel
        )

        header = self.dtc_table.horizontalHeader()
        header.setFont(hex_font)
        header.setStretchLastSection(False)
        header.setSectionResizeMode(
            QHeaderView.ResizeMode.Interactive
        )

        column_widths = (
            110, 90, 150, 230,
            300, 150, 170, 110
        )
        for column, width in enumerate(column_widths):
            header.resizeSection(column, width)

        self.dtc_table.verticalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )'''

patched, count = re.subn(pattern, replacement, source)

if count != 1:
    sys.exit(
        f"ERROR: Expected one DTC styling block, found {count}. "
        "Original unchanged."
    )

timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
backup_dir.mkdir(exist_ok=True)
patch_dir.mkdir(exist_ok=True)

backup = backup_dir / f"uds_diagnostics_{timestamp}.py.bak"

try:
    compile(patched, str(target), "exec")
except SyntaxError as error:
    sys.exit(f"Syntax error. Original unchanged: {error}")

shutil.copy2(target, backup)

try:
    target.write_text(patched, encoding="utf-8")
    compile(target.read_text(encoding="utf-8"), str(target), "exec")
except Exception as error:
    shutil.copy2(backup, target)
    sys.exit(f"Patch failed. Backup restored: {error}")

print("\nSUCCESS - DTC TABLE PATCH V2")
print(f"File:   {target}")
print(f"Backup: {backup}")
print("Syntax: OK")
print("CAN/UDS logic: unchanged")
print("\nRestart the application.")
