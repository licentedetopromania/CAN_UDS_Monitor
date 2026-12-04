from pathlib import Path
from datetime import datetime
import difflib
import py_compile
import shutil
import sys

target = Path("can_module/can_manager.py")
if not target.is_file():
    sys.exit("EROARE: can_module/can_manager.py nu există.")

source = target.read_text(encoding="utf-8")

start = source.find("    def disconnect(self, timeout=6.0):")
end = source.find("    def send_message(", start)

if start < 0 or end < 0:
    sys.exit("EROARE: Nu am identificat limitele metodei disconnect().")

old_method = source[start:end]

new_method = '''    def disconnect(self, timeout=6.0, receiver_timeout=3.0):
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

        if (
            isinstance(receiver_timeout, bool)
            or not isinstance(receiver_timeout, (int, float))
            or receiver_timeout < 0
        ):
            self._uds_transaction_lock.release()
            raise ValueError(
                "Receiver timeout must be a non-negative number."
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
                    stop_timeout = int(float(receiver_timeout) * 1000)
                    stopped = stop(timeout=stop_timeout)

                    if stopped is False:
                        raise RuntimeError(
                            "CAN receiver did not stop. "
                            "The CAN bus remains connected."
                        )

            bus = self.bus

            try:
                if bus is not None:
                    bus.shutdown()
            finally:
                # Resetăm starea chiar dacă shutdown() ridică o excepție.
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

updated = source[:start] + new_method + source[end:]

timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
backup_dir = Path("backups")
patch_dir = Path("patch")
backup_dir.mkdir(exist_ok=True)
patch_dir.mkdir(exist_ok=True)

backup = backup_dir / f"can_manager.py.{timestamp}.bak"
patch_file = patch_dir / f"disconnect_shutdown_{timestamp}.patch"

shutil.copy2(target, backup)

diff = difflib.unified_diff(
    source.splitlines(True),
    updated.splitlines(True),
    fromfile=str(target),
    tofile=str(target),
)
patch_file.write_text("".join(diff), encoding="utf-8")

target.write_text(updated, encoding="utf-8")

try:
    py_compile.compile(str(target), doraise=True)
except Exception:
    shutil.copy2(backup, target)
    sys.exit("EROARE la compilare. Fișierul original a fost restaurat.")

print("PATCH APLICAT CU SUCCES")
print(f"Backup: {backup}")
print(f"Patch:  {patch_file}")
print(f"Fișier modificat: {target}")
print("Compilare Python: OK")
