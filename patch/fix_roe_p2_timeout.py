from pathlib import Path
from datetime import datetime
import subprocess
import sys

targets = {
    Path("uds/uds_manager.py"): [
        (
            "    def __init__(self, can_manager, tx_id=0x7E0, rx_id=0x7E8):",
            "    def __init__(self, can_manager, tx_id=0x7E0, rx_id=0x7E8, p2_timeout=None):",
        ),
        (
            "            rx_id=rx_id,\n        )",
            "            rx_id=rx_id,\n            p2_timeout=p2_timeout,\n        )",
        ),
    ],
    Path("gui/uds_diagnostics.py"): [
        (
            "            rx_id=0x7E8\n        )",
            "            rx_id=0x7E8,\n"
            "            p2_timeout=self.ECU_RESPONSE_TIMEOUT_SECONDS\n"
            "        )",
        ),
    ],
}

# Verificăm toate transformările înainte să atingem vreun fișier.
originals = {}
for path, replacements in targets.items():
    text = path.read_text(encoding="utf-8")
    for old, new in replacements:
        count = text.count(old)
        if count != 1:
            sys.exit(
                f"ABORT: În {path}, fragmentul de patch apare de {count} ori "
                "(era necesară exact o apariție). Nu s-a modificat nimic."
            )
        text = text.replace(old, new, 1)
    originals[path] = (path.read_text(encoding="utf-8"), text)

stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
backups = {}

# Backup pentru ambele fișiere înainte de prima modificare.
for path, (original, _) in originals.items():
    backup = Path("backups") / f"{path.as_posix().replace('/', '_')}.{stamp}.bak"
    backup.write_text(original, encoding="utf-8")
    backups[path] = backup
    print(f"Backup: {backup}")

changed = []
try:
    for path, (_, updated) in originals.items():
        path.write_text(updated, encoding="utf-8")
        changed.append(path)

    compile_result = subprocess.run(
        [sys.executable, "-m", "py_compile",
         "uds/uds_manager.py", "gui/uds_diagnostics.py"],
        check=False,
    )
    if compile_result.returncode:
        raise RuntimeError("python3 -m py_compile a eșuat.")

    diff_result = subprocess.run(
        ["git", "diff", "--check"],
        check=False,
    )
    if diff_result.returncode:
        raise RuntimeError("git diff --check a eșuat.")

except Exception as error:
    print(f"EROARE: {error}")
    print("Restaurare din backup pentru fișierele modificate...")
    for path in changed:
        path.write_text(originals[path][0], encoding="utf-8")
    sys.exit(1)

print("\nPatch aplicat cu succes.")
print("Verificări trecute: py_compile și git diff --check.")
print("\nDiff:")
subprocess.run(
    ["git", "diff", "--", "uds/uds_manager.py", "gui/uds_diagnostics.py"],
    check=False,
)
