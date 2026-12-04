from pathlib import Path
from datetime import datetime
import re
import shutil
import sys

target = Path("gui/uds_diagnostics.py")
if not target.is_file():
    sys.exit("ERROR: Run from CAN_UDS_Monitor root.")

source = target.read_text(encoding="utf-8")

if "DTC_CONTROLS_TWO_ROWS_V3" in source:
    sys.exit("V3 already applied.")

pattern = (
    r"(?ms)^        dtc_controls = QHBoxLayout\(\)\n"
    r".*?"
    r"^        dtc_card_layout\.addLayout\(dtc_controls\)"
)

replacement = '''        # DTC_CONTROLS_TWO_ROWS_V3
        # Row 1: DTC filtering and diagnostic actions.
        dtc_controls = QHBoxLayout()
        dtc_controls.setSpacing(8)

        dtc_controls.addWidget(QLabel("Status Filter:"))
        dtc_controls.addWidget(self.status_mask_combo)
        dtc_controls.addWidget(self.read_dtc_button)
        dtc_controls.addWidget(self.clear_dtc_button)
        dtc_controls.addWidget(self.dtc_history_button)
        dtc_controls.addWidget(self.export_dtc_report_button)
        dtc_controls.addStretch()

        # Row 2: Snapshot / Freeze Frame controls.
        freeze_frame_controls = QHBoxLayout()
        freeze_frame_controls.setSpacing(8)

        freeze_frame_controls.addWidget(QLabel("Snapshot Record:"))
        freeze_frame_controls.addWidget(self.freeze_frame_record_spin)
        freeze_frame_controls.addWidget(
            self.read_dtc_freeze_frame_button
        )
        freeze_frame_controls.addStretch()

        dtc_card_layout.addLayout(dtc_controls)
        dtc_card_layout.addLayout(freeze_frame_controls)'''

patched, count = re.subn(pattern, replacement, source)

if count != 1:
    sys.exit(
        f"ERROR: Expected one DTC controls block, found {count}. "
        "Original unchanged."
    )

try:
    compile(patched, str(target), "exec")
except SyntaxError as error:
    sys.exit(f"Syntax validation failed: {error}")

backup_dir = Path("backups")
patch_dir = Path("patch")
backup_dir.mkdir(exist_ok=True)
patch_dir.mkdir(exist_ok=True)

timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
backup = backup_dir / f"uds_diagnostics_{timestamp}_v3.bak"

shutil.copy2(target, backup)

try:
    target.write_text(patched, encoding="utf-8")
    compile(target.read_text(encoding="utf-8"), str(target), "exec")
except Exception as error:
    shutil.copy2(backup, target)
    sys.exit(f"ERROR: Original restored. {error}")

print("\nSUCCESS: DTC CONTROLS V3")
print(f"Modified: {target}")
print(f"Backup: {backup}")
print("Python syntax: OK")
print("DTC buttons: 2 rows")
print("UDS functionality: unchanged")
print("\nRestart CAN & UDS Monitor.")
