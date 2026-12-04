from pathlib import Path
from datetime import datetime
import shutil

source = Path("gui/uds_diagnostics.py")
old = 'f"ECU: {entry[\'manufacturer\'] or \'Not available\'}",'
new = 'f"ECU: {entry[\'manufacturer\'] or \'Not identified (AUTO)\'}",'

if not source.exists():
    raise SystemExit("ERROR: File not found.")

content = source.read_text(encoding="utf-8")

if new in content:
    raise SystemExit("V15 already applied.")

if content.count(old) != 1:
    raise SystemExit("ERROR: Expected line not found exactly once. No changes made.")

updated = content.replace(old, new, 1)
compile(updated, str(source), "exec")

backup = Path("backups") / (
    "uds_diagnostics.py.v15_" +
    datetime.now().strftime("%Y%m%d_%H%M%S") + ".bak"
)

shutil.copy2(source, backup)
source.write_text(updated, encoding="utf-8")

print("V15 APPLIED SUCCESSFULLY")
print(f"Backup: {backup}")
print("Python syntax: OK")
