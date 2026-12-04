from pathlib import Path
from datetime import datetime
import difflib
import py_compile
import shutil
import sys

target = Path("gui/uds_diagnostics.py")

if not target.is_file():
    sys.exit("EROARE: gui/uds_diagnostics.py nu există.")

original = target.read_text(encoding="utf-8")
updated = original

old_disabled = """    def set_controls_enabled(self, enabled):
        if not enabled:
            self.stop_live_data()
"""

new_disabled = """    def set_controls_enabled(self, enabled):
        if not enabled:
            # Opreste monitorizarea cand CAN este deconectat.
            self.monitor_timer.stop()
            self.roe_monitor_timer.stop()

            self.stop_live_data()
"""

old_enabled = """        else:
            self.active_session = None
            self.last_ecu_response_at = None
"""

new_enabled = """        else:
            # Reactiveaza monitorizarea dupa reconectarea CAN.
            if not self.monitor_timer.isActive():
                self.monitor_timer.start()

            if not self.roe_monitor_timer.isActive():
                self.roe_monitor_timer.start()

            self.active_session = None
            self.last_ecu_response_at = None
"""

if updated.count(old_disabled) != 1:
    sys.exit("EROARE: blocul de deconectare nu este unic. Nicio modificare.")

if updated.count(old_enabled) != 1:
    sys.exit("EROARE: blocul de reconectare nu este unic. Nicio modificare.")

updated = updated.replace(old_disabled, new_disabled, 1)
updated = updated.replace(old_enabled, new_enabled, 1)

stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
backup = Path("backups") / f"uds_diagnostics.py.{stamp}.bak"
patch_file = Path("patch") / f"uds_monitor_timers_{stamp}.patch"

shutil.copy2(target, backup)

diff = difflib.unified_diff(
    original.splitlines(True),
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
    sys.exit("EROARE compilare. Fișierul original a fost restaurat.")

print("PATCH APLICAT CU SUCCES")
print(f"Backup: {backup}")
print(f"Patch: {patch_file}")
print("Compilare Python: OK")
