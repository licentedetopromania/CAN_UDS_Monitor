from pathlib import Path
from datetime import datetime
import shutil
import subprocess
import sys

target = Path("gui/uds_diagnostics.py")
source = target.read_text(encoding="utf-8")

if "    def _update_live_data_status(self, message):" not in source:
    sys.exit("EROARE: nu găsesc metoda _update_live_data_status.")

if "    def _set_live_data_status(self, message, state=" in source:
    sys.exit("Metoda _set_live_data_status există deja. Nu modific nimic.")

backup_dir = Path("backups")
backup_dir.mkdir(exist_ok=True)
backup = backup_dir / (
    "uds_diagnostics_before_status_method_"
    + datetime.now().strftime("%Y%m%d_%H%M%S") + ".py"
)
shutil.copy2(target, backup)

try:
    marker = "    def _update_live_data_status(self, message):"
    pos = source.index(marker)

    method = '''    def _set_live_data_status(self, message, state="info"):
        colors = {
            "active": "#16A34A",
            "stopped": "#6B7280",
            "waiting": "#D97706",
            "error": "#DC2626",
            "info": "#2563EB",
        }
        color = colors.get(state, colors["info"])
        self.live_data_status_label.setText(message)
        self.live_data_status_label.setStyleSheet(
            f"QLabel {{ color: {color}; font-weight: 700; }}"
        )

'''

    source = source[:pos] + method + source[pos:]

    start = source.index(marker)
    next_method = source.find("\n    def ", start + len(marker))

    if next_method == -1:
        raise RuntimeError("Nu am putut delimita metoda de actualizare a statusului.")

    replacement = '''    def _update_live_data_status(self, message):
        text = str(message).lower()

        if any(word in text for word in ("disconnect", "error", "failed")):
            state = "error"
        else:
            state = "waiting"

        self._set_live_data_status(message, state)
        self.log(f"Live Data: {message}")
'''

    source = source[:start] + replacement + source[next_method:]
    target.write_text(source, encoding="utf-8")

    checks = [
        [sys.executable, "-m", "py_compile", str(target)],
        ["git", "diff", "--check"],
    ]

    for command in checks:
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)

    print("SUCCESS: metoda de status a fost adăugată.")
    print("Active = verde | Stopped = gri | Waiting = portocaliu | Error = roșu")
    print("Backup:", backup)
    print("py_compile: OK")
    print("git diff --check: OK")

except Exception as error:
    shutil.copy2(backup, target)
    print("EROARE:", error)
    print("Fișierul original a fost restaurat din backup.")
    sys.exit(1)
