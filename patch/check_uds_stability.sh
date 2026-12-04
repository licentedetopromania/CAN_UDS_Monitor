#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

mkdir -p backups

echo "=== UDS / CAN STABILITY CHECK ==="

for file in \
    can_module/can_manager.py \
    can_module/can_receiver.py \
    uds/uds_manager.py \
    transport/isotp_handler.py \
    gui/uds_diagnostics.py \
    gui/main_window.py
do
    if [[ -f "$file" ]]; then
        echo "OK: $file"
    else
        echo "LIPSESTE: $file"
    fi
done

STAMP="$(date '+%Y%m%d_%H%M%S')"

cp -p can_module/can_manager.py \
    "backups/can_manager.py.$STAMP.bak"

echo
echo "=== FUNCTII DE VERIFICAT ==="

grep -nE \
'def disconnect|def end_uds_transaction|_uds_transaction_lock|def stop|def run' \
can_module/can_manager.py \
can_module/can_receiver.py || true

echo
echo "=== VERIFICARE SINTAXA ==="

python3 -m py_compile \
    can_module/can_manager.py \
    can_module/can_receiver.py \
    uds/uds_manager.py \
    transport/isotp_handler.py

echo
echo "Verificare terminata."
echo "Codul sursa nu a fost modificat."
