from pathlib import Path
from datetime import datetime
import difflib
import py_compile

FILES = [
    Path("transport/isotp_handler.py"),
    Path("uds/uds_manager.py"),
    Path("gui/uds_diagnostics.py"),
]

changes = {}

def replace_once(path, old, new, description):
    content = changes.get(path, path.read_text())
    count = content.count(old)
    if count != 1:
        raise RuntimeError(
            f"{description}: fragment găsit de {count} ori în {path}. "
            "Nu s-a modificat niciun fișier."
        )
    changes[path] = content.replace(old, new, 1)


# 1. ISOTPHandler: parametru opțional pentru durata totală.
p = FILES[0]

replace_once(
    p,
    "        p2_timeout=None,\n    ):",
    "        p2_timeout=None,\n        max_response_time=None,\n    ):",
    "Parametru ISOTPHandler",
)

replace_once(
    p,
    "        self.p2_star_timeout = p2_star_timeout\n",
    """        self.p2_star_timeout = p2_star_timeout

        if max_response_time is not None and (
            isinstance(max_response_time, bool)
            or not isinstance(max_response_time, (int, float))
            or not math.isfinite(max_response_time)
            or max_response_time <= 0
        ):
            raise ValueError(
                "Limita totală de răspuns trebuie să fie pozitivă."
            )

        self.max_response_time = max_response_time
""",
    "Validare max_response_time",
)

replace_once(
    p,
    """        deadline = time.monotonic() + self.p2_timeout

        while time.monotonic() < deadline:
            remaining_time = deadline - time.monotonic()
""",
    """        start_time = time.monotonic()
        overall_deadline = (
            start_time + self.max_response_time
            if self.max_response_time is not None
            else None
        )
        deadline = start_time + self.p2_timeout

        while True:
            now = time.monotonic()

            if now >= deadline:
                break

            if overall_deadline is not None and now >= overall_deadline:
                break

            remaining_time = deadline - now
            if overall_deadline is not None:
                remaining_time = min(
                    remaining_time,
                    overall_deadline - now,
                )
""",
    "Limită totală în recepția UDS",
)

# Corectăm apelul multi-frame pentru a respecta aceeași limită.
replace_once(
    p,
    "                response = self._receive_multi_frame(data)\n",
    "                response = self._receive_multi_frame(\n"
    "                    data, overall_deadline=overall_deadline\n"
    "                )\n",
    "Transmitere deadline către multi-frame",
)

replace_once(
    p,
    "    def _receive_multi_frame(self, first_frame):\n",
    "    def _receive_multi_frame(self, first_frame, overall_deadline=None):\n",
    "Semnătură recepție multi-frame",
)

replace_once(
    p,
    """            deadline = time.monotonic() + self.n_cr_timeout
            message = None
""",
    """            deadline = time.monotonic() + self.n_cr_timeout
            if overall_deadline is not None:
                deadline = min(deadline, overall_deadline)

            message = None
""",
    "Limită N_Cr multi-frame",
)


# 2. UDSManager: transmite parametrul către transport.
p = FILES[1]

replace_once(
    p,
    "    def __init__(self, can_manager, tx_id=0x7E0, rx_id=0x7E8, p2_timeout=None):",
    "    def __init__(self, can_manager, tx_id=0x7E0, rx_id=0x7E8, "
    "p2_timeout=None, max_response_time=None):",
    "Semnătură UDSManager",
)

replace_once(
    p,
    "            p2_timeout=p2_timeout,\n        )",
    "            p2_timeout=p2_timeout,\n"
    "            max_response_time=max_response_time,\n"
    "        )",
    "Transmitere parametru UDSManager",
)


# 3. Activăm limita numai pentru workerul Live Data.
p = FILES[2]

replace_once(
    p,
    """            p2_timeout=self.p2_timeout,
        )

        while not self.isInterruptionRequested():
""",
    """            p2_timeout=self.p2_timeout,
            max_response_time=15.0,
        )

        while not self.isInterruptionRequested():
""",
    "Limită exclusiv Live Data",
)


# Verificăm sintaxa înainte de orice scriere.
for path, content in changes.items():
    compile(content, str(path), "exec")

stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
backup_dir = Path("backups")
patch_dir = Path("patch")
backup_dir.mkdir(exist_ok=True)
patch_dir.mkdir(exist_ok=True)

diff_parts = []

for path in FILES:
    if path not in changes:
        continue

    original = path.read_text()
    updated = changes[path]

    backup = backup_dir / f"{path.name}.{stamp}.bak"
    backup.write_text(original)

    diff_parts.extend(difflib.unified_diff(
        original.splitlines(True),
        updated.splitlines(True),
        fromfile=f"a/{path}",
        tofile=f"b/{path}",
    ))

    path.write_text(updated)

patch_file = patch_dir / f"live_data_deadline_{stamp}.patch"
patch_file.write_text("".join(diff_parts))

# Verificare finală de compilare.
for path in FILES:
    py_compile.compile(str(path), doraise=True)

print("\nPATCH APLICAT CU SUCCES")
print("Limită totală Live Data: 15 secunde")
print("Backup-uri:", backup_dir)
print("Patch:", patch_file)
print("Fișiere modificate:")
for path in FILES:
    print(" -", path)
print("Compilare Python: OK")
