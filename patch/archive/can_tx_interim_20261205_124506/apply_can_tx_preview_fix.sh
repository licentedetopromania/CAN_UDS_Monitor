#!/bin/bash
set -euo pipefail

ROOT="$(pwd)"
if [[ ! -f "$ROOT/gui/main_window.py" || ! -f "$ROOT/gui/can_transmit.py" ]]; then
    echo "EROARE: Rulează scriptul din rădăcina CAN_UDS_Monitor."
    exit 1
fi

mkdir -p backups patch
STAMP="$(date +%Y%m%d_%H%M%S)"
BACKUP="backups/can_tx_preview_${STAMP}"
mkdir -p "$BACKUP"

python - "$STAMP" "$BACKUP" <<'PY'
from pathlib import Path
from datetime import datetime
import difflib
import sys

stamp, backup_dir = sys.argv[1:3]

files = {
    Path("gui/can_transmit.py"): [
        (
            '            data = bytes.fromhex(data_text) if data_text else bytes()\n'
            '            if self.can_manager is None:',
            '            if not data_text:\n'
            '                raise ValueError("Introdu date HEX pentru transmitere.")\n'
            '            data = bytes.fromhex(data_text)\n'
            '            if self.can_manager is None:'
        ),
        (
            '            self.status_label.setText("INVALID  |  Introdu date HEX pentru transmitere.")\n'
            '            return False',
            '            self.status_label.setText("INVALID  |  Introdu date HEX pentru transmitere.")\n'
            '            self.status_label.setStyleSheet("color: #DC2626;")\n'
            '            return False'
        ),
    ],
    Path("gui/main_window.py"): [
        (
            '        self.update_connection_ui(True)\n',
            '        self.update_connection_ui(True)\n'
            '        if hasattr(self, "can_transmit"):\n'
            '            self.can_transmit._update_manual_preview()\n'
        ),
        (
            '            self.can_manager.disconnect()\n'
            '\n'
            '            self.update_connection_ui(False)',
            '            self.can_manager.disconnect()\n'
            '\n'
            '            self.update_connection_ui(False)\n'
            '            if hasattr(self, "can_transmit"):\n'
            '                self.can_transmit._update_manual_preview()'
        ),
    ],
}

updated = {}
diffs = []

for path, replacements in files.items():
    original = path.read_text(encoding="utf-8")
    modified = original

    for old, new in replacements:
        count = modified.count(old)
        if count != 1:
            raise SystemExit(
                f"STOP: În {path}, fragmentul de patch a fost găsit de "
                f"{count} ori (era așteptată o singură apariție). "
                "Nu s-a modificat niciun fișier."
            )
        modified = modified.replace(old, new, 1)

    updated[path] = (original, modified)
    diffs.extend(difflib.unified_diff(
        original.splitlines(True),
        modified.splitlines(True),
        fromfile=f"a/{path}",
        tofile=f"b/{path}",
    ))

# Creează backup și patch numai după validarea tuturor fragmentelor.
for path, (original, modified) in updated.items():
    backup_path = Path(backup_dir) / path.name
    backup_path.write_text(original, encoding="utf-8")
    path.write_text(modified, encoding="utf-8")

patch_path = Path("patch") / f"can_tx_preview_fix_{stamp}.patch"
patch_path.write_text("".join(diffs), encoding="utf-8")

print("PATCH APLICAT.")
print(f"Backup: {backup_dir}/")
print(f"Patch:  {patch_path}")
for path in updated:
    print(f"Modificat: {path}")
PY

echo
echo "Verifică modificările:"
git diff -- gui/can_transmit.py gui/main_window.py || true
