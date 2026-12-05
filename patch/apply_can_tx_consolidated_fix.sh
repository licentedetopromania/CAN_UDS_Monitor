#!/bin/bash
set -euo pipefail

ROOT="$(pwd)"
[[ -f "$ROOT/gui/can_transmit.py" && -f "$ROOT/gui/main_window.py" ]] || {
    echo "[STOP] Rulează scriptul din rădăcina proiectului."
    exit 1
}

python3 <<'PY'
from pathlib import Path
from datetime import datetime
import difflib
import shutil
import sys

main_file = Path("gui/main_window.py")
tx_file = Path("gui/can_transmit.py")

main_original = main_file.read_text(encoding="utf-8")
tx_original = tx_file.read_text(encoding="utf-8")

main_updated = main_original
tx_updated = tx_original

# 1. Refresh preview la Connect și Disconnect.
old_refresh = (
    '        self.can_monitor.set_connection_available(connected)\n'
    '        self.refresh_ecu_page()\n'
)
new_refresh = old_refresh + (
    '\n'
    '        # Refresh CAN Transmit preview after connection changes.\n'
    '        if hasattr(self, "can_transmit"):\n'
    '            self.can_transmit._update_manual_preview()\n'
)

if new_refresh not in main_updated:
    if main_updated.count(old_refresh) != 1:
        sys.exit("[STOP] Blocul update_connection_ui nu corespunde. "
                 "Nicio modificare aplicată.")
    main_updated = main_updated.replace(old_refresh, new_refresh, 1)
else:
    print("[INFO] Refresh-ul conexiunii există deja.")

# 2. HEX gol trebuie să fie INVALID în preview.
old_preview = (
    '            data = bytes.fromhex(data_text) if data_text else bytes()\n'
)
new_preview = (
    '            if not data_text:\n'
    '                raise ValueError("Introdu date HEX pentru transmitere.")\n'
    '            data = bytes.fromhex(data_text)\n'
)

if new_preview not in tx_updated:
    if tx_updated.count(old_preview) != 1:
        sys.exit("[STOP] Linia de parsare HEX din preview nu corespunde. "
                 "Nicio modificare aplicată.")
    tx_updated = tx_updated.replace(old_preview, new_preview, 1)
else:
    print("[INFO] Validarea HEX din preview există deja.")

# 3. Status INVALID pentru HEX gol trebuie să fie roșu.
old_status = (
    '                self.status_label.setText(\n'
    '                    "INVALID  |  Introdu date HEX pentru transmitere."\n'
    '                )\n'
    '                return False\n'
)
new_status = (
    '                self.status_label.setText(\n'
    '                    "INVALID  |  Introdu date HEX pentru transmitere."\n'
    '                )\n'
    '                self.status_label.setStyleSheet(\n'
    '                    "font-family: Menlo, monospace; font-size: 14px; "\n'
    '                    "color: #DC2626; padding: 4px 8px; "\n'
    '                    "font-weight: 600;"\n'
    '                )\n'
    '                return False\n'
)

if new_status not in tx_updated:
    if tx_updated.count(old_status) != 1:
        sys.exit("[STOP] Blocul INVALID pentru HEX gol nu corespunde. "
                 "Nicio modificare aplicată.")
    tx_updated = tx_updated.replace(old_status, new_status, 1)
else:
    print("[INFO] Stilul roșu INVALID există deja.")

# 4. Verifică sintaxa înainte de orice scriere.
try:
    compile(main_updated, str(main_file), "exec")
    compile(tx_updated, str(tx_file), "exec")
except SyntaxError as error:
    sys.exit(f"[STOP] Eroare de sintaxă: {error}")

stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
backup_dir = Path("backups") / f"can_tx_consolidated_{stamp}"
archive_dir = Path("patch") / "archive" / f"can_tx_interim_{stamp}"
patch_file = Path("patch") / f"can_tx_consolidated_{stamp}.patch"

backup_dir.mkdir(parents=True, exist_ok=False)

# Backup pentru starea exactă de dinaintea aplicării.
shutil.copy2(main_file, backup_dir / "main_window.py")
shutil.copy2(tx_file, backup_dir / "can_transmit.py")

# Patch unificat.
diff = []
for path, before, after in (
    (main_file, main_original, main_updated),
    (tx_file, tx_original, tx_updated),
):
    diff.extend(difflib.unified_diff(
        before.splitlines(keepends=True),
        after.splitlines(keepends=True),
        fromfile=f"a/{path}",
        tofile=f"b/{path}",
    ))

patch_file.write_text("".join(diff), encoding="utf-8")

# Aplică modificările.
main_file.write_text(main_updated, encoding="utf-8")
tx_file.write_text(tx_updated, encoding="utf-8")

# Verificare după scriere.
try:
    compile(main_file.read_text(encoding="utf-8"), str(main_file), "exec")
    compile(tx_file.read_text(encoding="utf-8"), str(tx_file), "exec")
except SyntaxError as error:
    shutil.copy2(backup_dir / "main_window.py", main_file)
    shutil.copy2(backup_dir / "can_transmit.py", tx_file)
    sys.exit(f"[ROLLBACK] Sintaxă invalidă; fișiere restaurate: {error}")

# Arhivează doar scripturile de aplicare intermediare.
interim_scripts = [
    "apply_can_transmit_patch.py",
    "apply_can_tx_empty_hex_fix.sh",
    "apply_can_tx_fix.sh",
    "apply_can_tx_preview_fix.sh",
    "apply_can_tx_refresh_fix.sh",
    "apply_can_tx_ui_fix.sh",
]

to_archive = [
    Path("patch") / name
    for name in interim_scripts
    if (Path("patch") / name).is_file()
    and name != "apply_can_tx_consolidated_fix.sh"
]

if to_archive:
    archive_dir.mkdir(parents=True, exist_ok=True)
    for source in to_archive:
        shutil.move(str(source), str(archive_dir / source.name))

print("\n[SUCCES] Patch consolidat aplicat.")
print(f"[BACKUP] {backup_dir}")
print(f"[PATCH]  {patch_file}")
print(f"[ARHIVĂ] {archive_dir if to_archive else 'Nu existau scripturi de arhivat.'}")
print("[CHECK] Sintaxa ambelor fișiere este validă.")
PY

echo
echo "========== GIT DIFF =========="
git diff -- gui/can_transmit.py gui/main_window.py

echo
echo "========== STATUS =========="
git status --short

echo
echo "========== COMPILARE =========="
python3 -m py_compile gui/can_transmit.py gui/main_window.py
