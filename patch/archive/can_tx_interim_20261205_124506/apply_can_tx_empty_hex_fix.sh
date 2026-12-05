#!/bin/bash
set -euo pipefail

FILE="gui/can_transmit.py"
PATCH_DIR="patch"
BACKUP_DIR="backups"

if [[ ! -f "$FILE" ]]; then
    echo "[ERROR] Nu gasesc $FILE"
    exit 1
fi

mkdir -p "$PATCH_DIR" "$BACKUP_DIR"

python3 <<'PY'
from pathlib import Path
from datetime import datetime
import difflib
import sys

file = Path("gui/can_transmit.py")
patch_dir = Path("patch")
backup_dir = Path("backups")

original = file.read_text(encoding="utf-8")

old = '''            data_text = self.data_input.text().strip()

            if not data_text:
                data = bytes()
            else:
                data = bytes.fromhex(data_text)
'''

new = '''            data_text = self.data_input.text().strip()

            if not data_text:
                raise ValueError(
                    "Introdu datele HEX. Transmiterea unui cadru gol nu este permisa."
                )

            data = bytes.fromhex(data_text)
'''

if new in original:
    print("[INFO] Corectia este deja aplicata.")
    sys.exit(0)

if original.count(old) != 1:
    print("[ERROR] Nu am gasit exact blocul asteptat.")
    print("[INFO] Nu s-a modificat niciun fisier.")
    sys.exit(1)

updated = original.replace(old, new, 1)

# Backup
stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
backup = backup_dir / f"can_transmit.py_{stamp}.bak"
backup.write_text(original, encoding="utf-8")

# Patch
diff = difflib.unified_diff(
    original.splitlines(keepends=True),
    updated.splitlines(keepends=True),
    fromfile="a/gui/can_transmit.py",
    tofile="b/gui/can_transmit.py"
)

patch_file = patch_dir / "can_tx_block_empty_hex.patch"
patch_file.write_text("".join(diff), encoding="utf-8")

# Syntax check
compile(updated, str(file), "exec")

# Apply
file.write_text(updated, encoding="utf-8")

print("[BACKUP]", backup)
print("[PATCH]", patch_file)
print("[SUCCESS] HEX DATA gol este acum blocat.")
print("[CHECK] Python syntax OK.")
PY

