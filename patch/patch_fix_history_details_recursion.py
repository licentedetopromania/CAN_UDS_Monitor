from pathlib import Path
from datetime import datetime
import ast
import shutil
import sys

target = Path("gui/can_transmit.py")
if not target.exists():
    sys.exit("ERROR: gui/can_transmit.py not found")

source = target.read_text(encoding="utf-8")
lines = source.splitlines(keepends=True)

start = next(
    (i for i, line in enumerate(lines)
     if line.startswith("    def _style_history_details(")),
    None
)
if start is None:
    sys.exit("ERROR: Method not found")

end = next(
    (i for i in range(start + 1, len(lines))
     if lines[i].startswith("    def ")),
    len(lines)
)

method = lines[start:end]
recursive = [
    i for i, line in enumerate(method)
    if line.strip() == "self._style_history_details()"
]
if not recursive:
    sys.exit("No recursive call found; no changes made")

for i in reversed(recursive):
    del method[i]

lines[start:end] = method
updated = "".join(lines)

try:
    ast.parse(updated)
except SyntaxError as exc:
    sys.exit(f"Syntax error; no changes made: {exc}")

backup = Path("backups") / (
    f"can_transmit_before_recursion_fix_"
    f"{datetime.now().strftime('%Y%m%d_%H%M%S')}.py"
)
backup.parent.mkdir(exist_ok=True)
shutil.copy2(target, backup)
target.write_text(updated, encoding="utf-8")

print(f"Removed {len(recursive)} recursive call(s).")
print(f"Backup: {backup}")
print("Syntax: OK")
