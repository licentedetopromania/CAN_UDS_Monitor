#!/bin/bash
set -euo pipefail

mkdir -p backups patch
STAMP="$(date +%Y%m%d_%H%M%S)"
BACKUP="backups/can_tx_refresh_${STAMP}"
mkdir -p "$BACKUP"

python - "$BACKUP" "$STAMP" <<'PY'
from pathlib import Path
import difflib
import sys

backup_dir, stamp = sys.argv[1:3]
path = Path("gui/main_window.py")

if not path.exists():
    raise SystemExit("EROARE: gui/main_window.py nu există.")

original = path.read_text(encoding="utf-8")

old = (
    '        self.can_monitor.set_connection_available(connected)\n'
    '        self.refresh_ecu_page()\n'
)

new = (
    '        self.can_monitor.set_connection_available(connected)\n'
    '        self.refresh_ecu_page()\n'
    '\n'
    '        # Actualizează preview-ul CAN Transmit la Connect/Disconnect.\n'
    '        if hasattr(self, "can_transmit"):\n'
    '            self.can_transmit._update_manual_preview()\n'
)

if original.count(old) != 1:
    raise SystemExit(
        "STOP: Nu am găsit exact blocul așteptat sau patch-ul există deja. "
        "Nu am modificat fișierul."
    )

modified = original.replace(old, new, 1)

(Path(backup_dir) / "main_window.py").write_text(
    original, encoding="utf-8"
)
path.write_text(modified, encoding="utf-8")

diff = difflib.unified_diff(
    original.splitlines(True),
    modified.splitlines(True),
    fromfile="a/gui/main_window.py",
    tofile="b/gui/main_window.py",
)

patch_path = Path("patch") / f"can_tx_refresh_{stamp}.patch"
patch_path.write_text("".join(diff), encoding="utf-8")

print("PATCH APLICAT CU SUCCES.")
print(f"Backup: {backup_dir}/main_window.py")
print(f"Patch:  {patch_path}")
PY

echo
echo "Verificare:"
grep -n -A5 -B5 "_update_manual_preview()" gui/main_window.py
