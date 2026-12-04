from pathlib import Path
from datetime import datetime
import shutil
import sys

target = Path("gui/uds_diagnostics.py")
source = target.read_text(encoding="utf-8")
original = source

# 1. Mută butoanele History și Export înapoi pe primul rând.
start = source.find("# DTC_CONTROLS_TWO_ROWS_V5")
end_marker = "dtc_card_layout.addLayout(freeze_frame_controls)"

if start < 0 or end_marker not in source[start:]:
    sys.exit("ERROR: Nu am găsit layout-ul DTC V5. Fișierul nu a fost modificat.")

end = source.index(end_marker, start) + len(end_marker)

new_controls = '''# DTC_CONTROLS_TWO_ROWS_V6

# ROW 1: DTC filtering, history and report actions.
dtc_controls.setSpacing(8)
dtc_controls.addWidget(QLabel("Status Filter:"))
dtc_controls.addWidget(self.status_mask_combo)
dtc_controls.addWidget(self.read_dtc_button)
dtc_controls.addWidget(self.clear_dtc_button)
dtc_controls.addWidget(self.dtc_history_button)
dtc_controls.addWidget(self.export_dtc_report_button)
dtc_controls.addStretch()

# ROW 2: Snapshot / Freeze Frame.
freeze_frame_controls = QHBoxLayout()
freeze_frame_controls.setSpacing(8)
freeze_frame_controls.addWidget(QLabel("Snapshot Record:"))
freeze_frame_controls.addWidget(self.freeze_frame_record_spin)
freeze_frame_controls.addWidget(self.read_dtc_freeze_frame_button)
freeze_frame_controls.addStretch()

dtc_card_layout.addLayout(dtc_controls)
dtc_card_layout.addLayout(freeze_frame_controls)'''

# Păstrează indentarea blocului original.
line_start = source.rfind("\n", 0, start) + 1
indent = source[line_start:start]
new_controls = "\n".join(
    indent + line if line else ""
    for line in new_controls.splitlines()
)
source = source[:start] + new_controls + source[end:]

# 2. Description este coloana 4: 180 px -> 90 px.
old_widths = "dtc_column_widths = (92, 66, 110, 160, 180, 95, 110, 80)"
new_widths = "dtc_column_widths = (92, 66, 110, 160, 90, 95, 110, 80)"

if old_widths not in source:
    sys.exit("ERROR: Nu am găsit exact lățimile V5 ale coloanelor. Fișierul nu a fost modificat.")

source = source.replace(old_widths, new_widths, 1)

if source == original:
    sys.exit("INFO: Nu s-a detectat nicio modificare.")

try:
    compile(source, str(target), "exec")
except SyntaxError as error:
    sys.exit(f"ERROR de sintaxă la linia {error.lineno}: {error.msg}. Fișierul original este neatins.")

backup_dir = Path("backups")
backup_dir.mkdir(exist_ok=True)
timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
backup = backup_dir / f"uds_diagnostics_{timestamp}_v6.bak"

shutil.copy2(target, backup)
target.write_text(source, encoding="utf-8")

print("SUCCESS: DTC layout V6 aplicat.")
print("Description: 90 px (jumătate din 180 px).")
print("DTC History și Export Report: primul rând.")
print("Celelalte coloane: nemodificate.")
print(f"Backup: {backup}")
print("Sintaxă Python: OK")
