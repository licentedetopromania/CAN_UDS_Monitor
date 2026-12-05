from pathlib import Path
from datetime import datetime
import difflib
import shutil
import sys

target = Path("gui/uds_diagnostics.py")
if not target.exists():
    sys.exit("Rulează scriptul din rădăcina proiectului.")

original = target.read_text(encoding="utf-8")
updated = original

def replace_once(old, new, label):
    global updated
    count = updated.count(old)
    if count != 1:
        sys.exit(f"Eroare la {label}: găsite {count} apariții.")
    updated = updated.replace(old, new, 1)

replace_once(
'''        self.definitions = [dict(item) for item in definitions]

    @staticmethod
    def _decode_value''',
'''        self.definitions = [dict(item) for item in definitions]
        self._paused = False

    def set_paused(self, paused):
        self._paused = bool(paused)

    @staticmethod
    def _decode_value''',
"starea Pause în worker"
)

replace_once(
'''        while not self.isInterruptionRequested():
            if not self.can_manager.connected:''',
'''        while not self.isInterruptionRequested():
            while self._paused and not self.isInterruptionRequested():
                self.msleep(100)

            if self.isInterruptionRequested():
                break

            if not self.can_manager.connected:''',
"pauza înainte de ciclul UDS"
)

replace_once(
'''            for definition in self.definitions:
                if self.isInterruptionRequested():
                    break

                if not self.can_manager.connected:''',
'''            for definition in self.definitions:
                while self._paused and not self.isInterruptionRequested():
                    self.msleep(100)

                if self.isInterruptionRequested():
                    break

                if not self.can_manager.connected:''',
"pauza între cererile DID"
)

replace_once(
'''            while remaining > 0 and not self.isInterruptionRequested():
                delay = min(100, remaining)
                self.msleep(delay)
                remaining -= delay''',
'''            while remaining > 0 and not self.isInterruptionRequested():
                if self._paused:
                    self.msleep(100)
                    continue

                delay = min(100, remaining)
                self.msleep(delay)
                remaining -= delay''',
"pauza în intervalul de citire"
)

replace_once(
'''        self.live_data_status_label = QLabel("Live Data: Stopped")

        self.live_data_start_button.clicked.connect(self.start_live_data)''',
'''        self.live_data_status_label = QLabel("Live Data: Stopped")

        self.live_data_pause_button = QPushButton("Pause")
        self.live_data_pause_button.setEnabled(False)
        self.live_data_pause_button.clicked.connect(
            self.toggle_live_data_pause
        )

        self.live_data_clear_button = QPushButton("Clear History")
        self.live_data_clear_button.clicked.connect(
            self.clear_live_data_history
        )

        self.live_data_start_button.clicked.connect(self.start_live_data)''',
"butoanele Pause și Clear"
)

replace_once(
'''        live_data_layout.addWidget(self.live_data_interval_input)

        self.live_data_export_button = QPushButton("Export CSV")''',
'''        live_data_layout.addWidget(self.live_data_interval_input)
        live_data_layout.addWidget(self.live_data_pause_button)
        live_data_layout.addWidget(self.live_data_clear_button)

        self.live_data_export_button = QPushButton("Export CSV")''',
"adăugarea butoanelor în interfață"
)

replace_once(
'''        self._live_data_value_rows = {}
        self._live_data_last_seen = {}''',
'''        self._live_data_value_rows = {}
        self._live_data_last_seen = {}
        self._live_data_paused = False''',
"inițializarea stării Pause"
)

replace_once(
'''        interval = self.live_data_interval_input.value()
        self.live_data_plot.clear_history()''',
'''        interval = self.live_data_interval_input.value()
        self._live_data_paused = False
        self.live_data_pause_button.setText("Pause")
        self.live_data_pause_button.setEnabled(True)
        self.live_data_plot.clear_history()''',
"resetarea stării la Start"
)

replace_once(
'''        self.live_data_did_list.setEnabled(False)
        self._set_live_data_status("Live Data: Active", "active")''',
'''        self.live_data_did_list.setEnabled(False)
        self._set_live_data_status("Live Data: Active", "active")''',
"verificarea stării la pornire"
)

replace_once(
'''        self.live_data_interval_input.setEnabled(True)
        self.live_data_did_list.setEnabled(True)
        self._set_live_data_status("Live Data: Stopped", "stopped")''',
'''        self.live_data_interval_input.setEnabled(True)
        self.live_data_did_list.setEnabled(True)
        self.live_data_pause_button.setEnabled(False)
        self.live_data_pause_button.setText("Pause")
        self._live_data_paused = False
        self._set_live_data_status("Live Data: Stopped", "stopped")''',
"dezactivarea Pause la oprire"
)

replace_once(
'''    def _update_live_data_value(self, did, value):''',
'''    def toggle_live_data_pause(self):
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
            self._set_live_data_status(
                "Live Data: Paused", "waiting"
            )
            self.log("Live Data paused.")
        else:
            self.live_data_pause_button.setText("Pause")
            self._set_live_data_status(
                "Live Data: Active", "active"
            )
            self.log("Live Data resumed.")

    def clear_live_data_history(self):
        self.live_data_values_table.setRowCount(0)
        self._live_data_value_rows.clear()
        self._live_data_last_seen.clear()
        self._live_data_csv_history.clear()
        self.live_data_plot.clear_history()
        self.log("Live Data history cleared.")

    def _update_live_data_value(self, did, value):''',
"metodele Pause și Clear History"
)

replace_once(
'''        if not self._live_data_active:
            return

        interval_ms = self.live_data_interval_input.value()''',
'''        if not self._live_data_active or self._live_data_paused:
            return

        interval_ms = self.live_data_interval_input.value()''',
"oprirea verificării STALE în pauză"
)

if updated == original:
    sys.exit("Nu au fost detectate modificări.")

backup = Path("backups") / (
    f"uds_diagnostics_{datetime.now().strftime('%Y%m%d_%H%M%S')}.py"
)
backup.parent.mkdir(exist_ok=True)
shutil.copy2(target, backup)

patch_path = Path("patch/001_live_data_controls.patch")
diff = difflib.unified_diff(
    original.splitlines(True),
    updated.splitlines(True),
    fromfile="a/gui/uds_diagnostics.py",
    tofile="b/gui/uds_diagnostics.py",
)
patch_path.write_text("".join(diff), encoding="utf-8")

print(f"Backup: {backup}")
print(f"Patch: {patch_path}")
print("Patch generat cu succes.")
