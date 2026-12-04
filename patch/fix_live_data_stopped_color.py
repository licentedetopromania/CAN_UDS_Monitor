from pathlib import Path
from datetime import datetime
import shutil
import subprocess
import sys

target = Path("gui/uds_diagnostics.py")
source = target.read_text(encoding="utf-8")

old = '        self.live_data_status_label.setText("Live Data: Stopped")'
new = '        self._set_live_data_status("Live Data: Stopped", "stopped")'

count = source.count(old)
if count == 0:
    sys.exit("Nu am găsit actualizarea directă a statusului Stopped.")

backup_dir = Path("backups")
backup_dir.mkdir(exist_ok=True)
backup = backup_dir / (
    "uds_diagnostics_before_stopped_grey_"
    + datetime.now().strftime("%Y%m%d_%H%M%S") + ".py"
)
shutil.copy2(target, backup)

try:
    source = source.replace(old, new)
    target.write_text(source, encoding="utf-8")

    for command in (
        [sys.executable, "-m", "py_compile", str(target)],
        ["git", "diff", "--check"],
    ):
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)

    print("SUCCESS: Stopped va fi gri.")
    print("Backup:", backup)
    print("py_compile: OK")
    print("git diff --check: OK")

except Exception as error:
    shutil.copy2(backup, target)
    print("EROARE:", error)
    print("Fișierul a fost restaurat.")
    sys.exit(1)
