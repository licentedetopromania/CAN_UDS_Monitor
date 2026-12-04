#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

python3 <<'PYTHON'
from pathlib import Path
from datetime import datetime
import difflib
import os
import sys

target = Path("can_module/can_manager.py")
backup_dir = Path("backups")
patch_dir = Path("patch")

if not target.is_file():
    sys.exit("EROARE: can_manager.py nu există.")

original = target.read_text(encoding="utf-8")

start = original.find("    def disconnect(self):")
end = original.find("    def send_message(", start)

if start < 0 or end < 0:
    sys.exit("STOP: Nu am identificat metoda disconnect() exact.")

old_method = original[start:end]

if original.count("    def disconnect(self):") != 1:
    sys.exit("STOP: Metoda disconnect() nu este unică.")

new_method = '''    def disconnect(self, timeout=6.0):
        """Close CAN safely after the active UDS transaction finishes."""

        if timeout is not None:
            if (
                isinstance(timeout, bool)
                or not isinstance(timeout, (int, float))
                or timeout < 0
            ):
                raise ValueError(
                    "Disconnect timeout must be a non-negative number."
                )

            acquired = self._uds_transaction_lock.acquire(
                timeout=float(timeout)
            )
        else:
            self._uds_transaction_lock.acquire()
            acquired = True

        if not acquired:
            raise RuntimeError(
                "Cannot disconnect while a UDS transaction is active. "
                "Wait for the request to finish and try again."
            )

        try:
            self._uds_transaction_active = False
            receiver = self.receiver

            if receiver is not None:
                setter = getattr(
                    receiver,
                    "set_uds_transaction_active",
                    None,
                )
                if callable(setter):
                    setter(False)

                stop = getattr(receiver, "stop", None)
                if callable(stop):
                    stop_timeout = (
                        3000 if timeout is None
                        else max(0, int(float(timeout) * 1000))
                    )
                    stopped = stop(timeout=stop_timeout)

                    if stopped is False:
                        raise RuntimeError(
                            "CAN receiver did not stop. "
                            "The CAN bus remains connected."
                        )

            bus = self.bus

            if bus is not None:
                bus.shutdown()

            self.receiver = None
            self.bus = None
            self.connected = False
            self.interface = None
            self.channel = None
            self.bitrate = None
            self.can_fd_enabled = False
            self._connection_config = None

        finally:
            self._uds_transaction_lock.release()

'''

updated = original[:start] + new_method + original[end:]

stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
backup_dir.mkdir(exist_ok=True)
patch_dir.mkdir(exist_ok=True)

backup = backup_dir / f"can_manager.py.{stamp}.bak"
patch_file = patch_dir / f"uds_stability_{stamp}.patch"

mode = target.stat().st_mode

# Backup exact al fișierului local, inclusiv modificările existente.
backup.write_text(original, encoding="utf-8")
os.chmod(backup, mode)

diff = difflib.unified_diff(
    original.splitlines(keepends=True),
    updated.splitlines(keepends=True),
    fromfile="a/can_module/can_manager.py",
    tofile="b/can_module/can_manager.py",
)

patch_file.write_text("".join(diff), encoding="utf-8")

try:
    compile(updated, str(target), "exec")

    temp = target.with_suffix(".py.patch_tmp")
    temp.write_text(updated, encoding="utf-8")
    os.chmod(temp, mode)
    temp.replace(target)

    # Verificare după scriere.
    compile(target.read_text(encoding="utf-8"), str(target), "exec")

except Exception as error:
    target.write_text(original, encoding="utf-8")
    os.chmod(target, mode)
    sys.exit(f"EROARE: Backup restaurat automat. Detalii: {error}")

print("PATCH APLICAT CU SUCCES")
print(f"Backup: {backup}")
print(f"Patch:  {patch_file}")
print(f"Fișier modificat: {target}")
PYTHON

