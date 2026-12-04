from pathlib import Path
from datetime import datetime
import shutil

p = Path("gui/uds_diagnostics.py")
s = p.read_text(encoding="utf-8")

anchor = '        self.dtc_table.setObjectName("udsDtcTable")\n'
addition = (
    '        self.dtc_table.setVerticalHeaderHidden(True)\n'
    '        self.dtc_table.horizontalHeader().setDefaultAlignment(\n'
    '            Qt.AlignmentFlag.AlignCenter\n'
    '        )\n'
)

if addition in s:
    raise SystemExit("V16 already applied.")

if s.count(anchor) != 1:
    raise SystemExit("Anchor not found exactly once. No changes made.")

updated = s.replace(anchor, anchor + addition, 1)
compile(updated, str(p), "exec")

backup = Path("backups") / (
    "uds_diagnostics.py.v16_" +
    datetime.now().strftime("%Y%m%d_%H%M%S") + ".bak"
)

shutil.copy2(p, backup)
p.write_text(updated, encoding="utf-8")

print("V16 APPLIED SUCCESSFULLY")
print(f"Backup: {backup}")
print("Python syntax: OK")
