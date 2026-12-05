from pathlib import Path
from datetime import datetime
import difflib
import shutil
import sys

path = Path("gui/uds_diagnostics.py")
source = path.read_text(encoding="utf-8")
updated = source

start = updated.index('        self.live_data_pause_button = QPushButton("Pause")')
end = updated.index(
    '        self.live_data_pause_button.clicked.connect(',
    start
)

new_button = '''        self.live_data_pause_button = QPushButton("Pause")
        self.live_data_pause_button.setEnabled(False)
        self._set_live_data_pause_button_style("pause")
'''

updated = updated[:start] + new_button + updated[end:]

start = updated.index('    def toggle_live_data_pause(self):')
end = updated.index('    def clear_live_data_history(self):', start)

new_methods = '''    def _set_live_data_pause_button_style(self, state):
        if state == "resume":
            background = "#2563EB"
            hover = "#1D4ED8"
            pressed = "#1E40AF"
            border = "#1D4ED8"
        else:
            background = "#D97706"
            hover = "#B45309"
            pressed = "#92400E"
            border = "#B45309"

        self.live_data_pause_button.setStyleSheet(f"""
            QPushButton {{
                background-color: {background};
                color: #FFFFFF;
                border: 1px solid {border};
                border-radius: 6px;
                padding: 8px 14px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: {hover};
                color: #FFFFFF;
            }}
            QPushButton:pressed {{
                background-color: {pressed};
                color: #FFFFFF;
            }}
            QPushButton:disabled {{
                background-color: #64748B;
                color: #FFFFFF;
                border: 1px solid #475569;
            }}
        """)

        self.live_data_pause_button.style().unpolish(
            self.live_data_pause_button
        )
        self.live_data_pause_button.style().polish(
            self.live_data_pause_button
        )
        self.live_data_pause_button.update()

    def toggle_live_data_pause(self):
        worker = self._live_data_worker
        if (
            worker is None
            or not worker.isRunning()
            or not self._live_data_active
        ):
            return

        self._live_data_paused = not self._live_data_paused
        worker.set_paused(self._live_data_paused)

        if self._live_data_paused:
            self.live_data_pause_button.setText("Resume")
            self._set_live_data_pause_button_style("resume")
            self._set_live_data_status(
                "Live Data: Paused", "waiting"
            )
            self.log("Live Data paused.")
        else:
            self.live_data_pause_button.setText("Pause")
            self._set_live_data_pause_button_style("pause")
            self._set_live_data_status(
                "Live Data: Active", "active"
            )
            self.log("Live Data resumed.")

'''

updated = updated[:start] + new_methods + updated[end:]

start = updated.index('    def start_live_data(self):')
end = updated.index('    def stop_live_data(self):', start)
section = updated[start:end]
old = '        self.live_data_pause_button.setText("Pause")'
if section.count(old) != 1:
    sys.exit("Nu am găsit resetarea Pause din start_live_data.")
section = section.replace(
    old,
    old + '\n        self._set_live_data_pause_button_style("pause")',
    1
)
updated = updated[:start] + section + updated[end:]

start = updated.index('    def _on_live_data_finished(')
end = updated.index('    def ', start + 5)
section = updated[start:end]
old = '        self.live_data_pause_button.setText("Pause")'
if section.count(old) != 1:
    sys.exit("Nu am găsit resetarea Pause la oprire.")
section = section.replace(
    old,
    old + '\n        self._set_live_data_pause_button_style("pause")',
    1
)
updated = updated[:start] + section + updated[end:]

if updated == source:
    sys.exit("Nu au rezultat modificări.")

backup = Path("backups") / (
    f"uds_diagnostics_{datetime.now().strftime('%Y%m%d_%H%M%S')}.py"
)
backup.parent.mkdir(exist_ok=True)
shutil.copy2(path, backup)

patch = Path("patch/001_live_data_theme_fix.patch")
diff = difflib.unified_diff(
    source.splitlines(True),
    updated.splitlines(True),
    fromfile="a/gui/uds_diagnostics.py",
    tofile="b/gui/uds_diagnostics.py",
)
patch.write_text("".join(diff), encoding="utf-8")

print(f"Backup: {backup}")
print(f"Patch: {patch}")
print("Patch generat.")
