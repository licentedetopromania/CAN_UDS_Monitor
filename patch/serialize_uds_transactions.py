from pathlib import Path
from datetime import datetime
import shutil
import subprocess
import sys

target = Path("uds/uds_manager.py")
source = target.read_text(encoding="utf-8")

changes = [
    (
        "from transport.isotp_handler import ISOTPHandler\n",
        "from threading import Lock\n"
        "from transport.isotp_handler import ISOTPHandler\n",
    ),
    (
        "        self.can_manager = can_manager\n\n"
        "        self.transport = ISOTPHandler(\n",
        "        self.can_manager = can_manager\n"
        "        self._transaction_lock = Lock()\n\n"
        "        self.transport = ISOTPHandler(\n",
    ),
    (
        '''        self.transport.send(payload)

        if payload[0] == 0x10 and len(payload) >= 2:
            response = self.transport.receive(
                expected_service_id=payload[0],
                expected_subfunction=payload[1] & 0x7F,
            )
        else:
            response = self.transport.receive(
                expected_service_id=payload[0]
            )

        return self.responses.parse_response(response)
''',
        '''        # O singură tranzacție UDS poate folosi transportul la un moment dat.
        with self._transaction_lock:
            self.transport.send(payload)

            if payload[0] == 0x10 and len(payload) >= 2:
                response = self.transport.receive(
                    expected_service_id=payload[0],
                    expected_subfunction=payload[1] & 0x7F,
                )
            else:
                response = self.transport.receive(
                    expected_service_id=payload[0]
                )

            return self.responses.parse_response(response)
''',
    ),
]

if not target.is_file():
    sys.exit(f"ERROR: Missing file: {target}")

for old, new in changes:
    if source.count(old) != 1:
        sys.exit(
            "ERROR: Expected code section not found exactly once. "
            "No project file was modified."
        )
    source = source.replace(old, new, 1)

backup_dir = Path("backups")
backup_dir.mkdir(exist_ok=True)
backup = backup_dir / (
    "uds_manager.py."
    + datetime.now().strftime("%Y%m%d_%H%M%S")
    + ".bak"
)

shutil.copy2(target, backup)
print(f"Backup created: {backup}")

try:
    target.write_text(source, encoding="utf-8")

    subprocess.run(
        [sys.executable, "-m", "py_compile", str(target)],
        check=True
    )
    subprocess.run(
        ["git", "diff", "--check", "--", str(target)],
        check=True
    )

    print("SUCCESS: UDS transactions are now serialized.")
    print("Python syntax: OK")
    print("Git diff check for uds_manager.py: OK")

except Exception:
    shutil.copy2(backup, target)
    print("ERROR: Validation failed. Original file restored.")
    raise
