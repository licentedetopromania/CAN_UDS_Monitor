#!/bin/bash
set -euo pipefail

FILE="gui/can_transmit.py"
PATCH_DIR="patch"
BACKUP_DIR="backups"

mkdir -p "$PATCH_DIR" "$BACKUP_DIR"

python3 <<'PY'
from pathlib import Path
from datetime import datetime
import difflib
import sys

file = Path("gui/can_transmit.py")
original = file.read_text(encoding="utf-8")
updated = original

# --------------------------------------------------
# 1. HEX DATA gol: fara popup, doar status inline
# --------------------------------------------------

old_hex = '''            if not data_text:
                raise ValueError(
                    "Introdu datele HEX. Transmiterea unui cadru gol nu este permisa."
                )

            data = bytes.fromhex(data_text)
'''

new_hex = '''            if not data_text:
                self.status_label.setText(
                    "INVALID  |  Introdu date HEX pentru transmitere."
                )
                return False

            data = bytes.fromhex(data_text)
'''

if updated.count(old_hex) != 1:
    print("[ERROR] Nu am identificat blocul HEX asteptat.")
    print("[INFO] Nicio modificare efectuata.")
    sys.exit(1)

updated = updated.replace(old_hex, new_hex, 1)

# --------------------------------------------------
# 2. Iconita: aceeasi culoare in toate starile Qt
# --------------------------------------------------

old_icon = '''            self.transmit_button.setIcon(QIcon(pixmap))
'''

new_icon = '''            # Impiedica Qt sa estompeze automat iconita
            # in starea Disabled. Toate modurile folosesc
            # aceeasi culoare ca textul butonului.
            button_icon = QIcon()

            for mode in (
                QIcon.Mode.Normal,
                QIcon.Mode.Disabled,
                QIcon.Mode.Active,
                QIcon.Mode.Selected,
            ):
                button_icon.addPixmap(
                    pixmap,
                    mode,
                    QIcon.State.Off
                )
                button_icon.addPixmap(
                    pixmap,
                    mode,
                    QIcon.State.On
                )

            self.transmit_button.setIcon(button_icon)
'''

if updated.count(old_icon) != 1:
    print("[ERROR] Nu am identificat setarea iconitei.")
    print("[INFO] Nicio modificare efectuata.")
    sys.exit(1)

updated = updated.replace(old_icon, new_icon, 1)

# --------------------------------------------------
# 3. Verificare sintaxa inainte de scriere
# --------------------------------------------------

try:
    compile(updated, str(file), "exec")
except SyntaxError as error:
    print("[ERROR] Syntax check:", error)
    sys.exit(1)

# --------------------------------------------------
# 4. Backup + patch + aplicare
# --------------------------------------------------

stamp = datetime.now().strftime("%Y%m%d_%H%M%S")

backup = Path("backups") / f"can_transmit.py_{stamp}.bak"
patch_file = Path("patch") / "can_tx_ui_no_popup_icon_color.patch"

diff = difflib.unified_diff(
    original.splitlines(keepends=True),
    updated.splitlines(keepends=True),
    fromfile="a/gui/can_transmit.py",
    tofile="b/gui/can_transmit.py"
)

patch_file.write_text("".join(diff), encoding="utf-8")
backup.write_text(original, encoding="utf-8")
file.write_text(updated, encoding="utf-8")

print()
print("[BACKUP]", backup)
print("[PATCH]", patch_file)
print("[SUCCESS] Popup HEX gol eliminat.")
print("[SUCCESS] Iconita sincronizata cu textul in toate starile.")
print("[CHECK] Python syntax OK.")
PY

