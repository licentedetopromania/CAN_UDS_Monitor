from pathlib import Path
from datetime import datetime
import shutil
import subprocess
import sys

target = Path("gui/uds_diagnostics.py")
if not target.is_file():
    sys.exit("EROARE: nu găsesc gui/uds_diagnostics.py")

source = target.read_text(encoding="utf-8")

anchor = '''        self.live_data_interval_input.setSuffix(" ms")
'''
if source.count(anchor) != 1:
    sys.exit("EROARE: nu am găsit exact o singură poziție pentru câmpul interval.")

if "LIVE_DATA_HEX_TYPOGRAPHY" in source:
    sys.exit("Stilul HEX Data pare deja aplicat.")

backup_dir = Path("backups")
backup_dir.mkdir(exist_ok=True)
backup = backup_dir / (
    "uds_diagnostics_before_interval_font_"
    + datetime.now().strftime("%Y%m%d_%H%M%S")
    + ".py"
)

shutil.copy2(target, backup)

replacement = anchor + '''
        # LIVE_DATA_HEX_TYPOGRAPHY
        # Match CAN Transmit HEX Data: Menlo, 14pt.
        self.live_data_interval_input.setStyleSheet("""
            QSpinBox {
                font-family: Menlo, monospace;
                font-size: 14pt;
                padding-left: 7px;
                padding-right: 24px;
                padding-top: 6px;
                padding-bottom: 6px;
                min-height: 42px;
            }
        """)
'''

try:
    updated = source.replace(anchor, replacement, 1)
    target.write_text(updated, encoding="utf-8")

    result = subprocess.run(
        [sys.executable, "-m", "py_compile", str(target)],
        capture_output=True, text=True,
    )
    if result.returncode:
        raise RuntimeError("py_compile:\n" + result.stderr)

    result = subprocess.run(
        ["git", "diff", "--check"],
        capture_output=True, text=True,
    )
    if result.returncode:
        raise RuntimeError(
            "git diff --check:\n" + result.stdout + result.stderr
        )

    print("SUCCESS: fontul câmpului Live Data este acum Menlo 14pt.")
    print("Backup:", backup)
    print("py_compile: OK")
    print("git diff --check: OK")

except Exception as error:
    shutil.copy2(backup, target)
    print("EROARE:", error)
    print("Fișierul original a fost restaurat.")
    sys.exit(1)
