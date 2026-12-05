#!/usr/bin/env bash
set -euo pipefail

FILE="gui/can_transmit.py"
PATCH_DIR="patch"
BACKUP_DIR="backups"

if [[ ! -f "$FILE" ]]; then
    echo "[ERROR] Ruleaza scriptul din folderul CAN_UDS_Monitor."
    exit 1
fi

mkdir -p "$PATCH_DIR" "$BACKUP_DIR"

STAMP=$(date +%Y%m%d_%H%M%S)
BACKUP="$BACKUP_DIR/can_transmit.py_${STAMP}.bak"
PATCH_FILE="$PATCH_DIR/can_transmit_empty_payload.patch"

# Backup original
cp -p "$FILE" "$BACKUP"
echo "[BACKUP] $BACKUP"

# Generate patch
cat > "$PATCH_FILE" <<'PATCH'
--- a/gui/can_transmit.py
+++ b/gui/can_transmit.py
@@
     def _validate_payload_length(self, data, is_fd):
         length = len(data)
+        if length == 0:
+            raise ValueError(
+                "Cadrul CAN trebuie sa contina cel putin 1 byte."
+            )
         if is_fd:
             valid_lengths = {
-                0, 1, 2, 3, 4, 5, 6, 7, 8,
+                1, 2, 3, 4, 5, 6, 7, 8,
                 12, 16, 20, 24, 32, 48, 64
             }
PATCH

echo "[PATCH] $PATCH_FILE"

# Verify patch before applying
if ! patch --dry-run -p1 < "$PATCH_FILE"; then
    echo "[ERROR] Patch-ul nu se potriveste cu sursa."
    echo "[INFO] Backup-ul original este pastrat."
    exit 1
fi

# Apply
patch -p1 < "$PATCH_FILE"

# Syntax validation
python3 -c "compile(open('$FILE', encoding='utf-8').read(), '$FILE', 'exec')"

echo ""
echo "[SUCCESS] CAN Transmit patch applied."
echo "[BACKUP] $BACKUP"
echo "[PATCH] $PATCH_FILE"
echo "[CHECK] Python syntax OK."
