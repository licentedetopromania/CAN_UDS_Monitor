from pathlib import Path
from datetime import datetime
import difflib
import shutil
import sys

target = Path("gui/uds_diagnostics.py")
if not target.exists():
    sys.exit("Eroare: rulează scriptul din rădăcina proiectului.")

original = target.read_text(encoding="utf-8")
updated = original

def replace_once(old, new, label):
    global updated
    count = updated.count(old)
    if count != 1:
        sys.exit(f"Eroare la '{label}': găsite {count} apariții, așteptam 1.")
    updated = updated.replace(old, new, 1)

replace_once(
'''        self.live_data_values_table = QTableWidget(0, 3)
        self.live_data_values_table.setHorizontalHeaderLabels(
            ["DID", "Name", "Value"]
        )''',
'''        self.live_data_values_table = QTableWidget(0, 5)
        self.live_data_values_table.setHorizontalHeaderLabels(
            ["DID", "Name", "Value", "Last update", "State"]
        )''',
"coloanele tabelului"
)

replace_once(
'''        self._live_data_value_rows = {}

        # LIVE DATA HISTORY GRAPH''',
'''        self._live_data_value_rows = {}
        self._live_data_last_seen = {}

        self._live_data_state_timer = QTimer(self)
        self._live_data_state_timer.setInterval(1000)
        self._live_data_state_timer.timeout.connect(
            self._refresh_live_data_stale_states
        )
        self._live_data_state_timer.start()

        # LIVE DATA HISTORY GRAPH''',
"inițializarea monitorizării"
)

replace_once(
'''        self.live_data_values_table.setItem(
            row, 2, QTableWidgetItem(str(value))
        )
        self.live_data_plot.add_value(did, value)

    def _set_live_data_status''',
'''        self.live_data_values_table.setItem(
            row, 2, QTableWidgetItem(str(value))
        )

        now = time.time()
        self._live_data_last_seen[did] = now
        timestamp = datetime.fromtimestamp(now).strftime("%H:%M:%S")

        self.live_data_values_table.setItem(
            row, 3, QTableWidgetItem(timestamp)
        )
        state_item = QTableWidgetItem("OK")
        state_item.setForeground(QColor("#16A34A"))
        self.live_data_values_table.setItem(row, 4, state_item)

        self.live_data_plot.add_value(did, value)

    def _refresh_live_data_stale_states(self):
        if not self._live_data_active:
            return

        interval_ms = self.live_data_interval_input.value()
        stale_after = max(5.0, (interval_ms * 3) / 1000.0)
        now = time.time()

        for did, last_seen in self._live_data_last_seen.items():
            row = self._live_data_value_rows.get(did)
            if row is None:
                continue

            state_item = self.live_data_values_table.item(row, 4)
            if state_item is None:
                state_item = QTableWidgetItem()
                self.live_data_values_table.setItem(row, 4, state_item)

            if now - last_seen >= stale_after:
                state_item.setText("STALE")
                state_item.setForeground(QColor("#DC2626"))
            else:
                state_item.setText("OK")
                state_item.setForeground(QColor("#16A34A"))

    def _set_live_data_status''',
"timestamp și starea DID"
)

if updated == original:
    sys.exit("Nu au fost detectate modificări.")

backup = Path(
    "backups"
) / f"uds_diagnostics_{datetime.now().strftime('%Y%m%d_%H%M%S')}.py"
shutil.copy2(target, backup)

patch_path = Path("patch/001_live_data_status.patch")
diff = difflib.unified_diff(
    original.splitlines(True),
    updated.splitlines(True),
    fromfile="a/gui/uds_diagnostics.py",
    tofile="b/gui/uds_diagnostics.py",
)
patch_path.write_text("".join(diff), encoding="utf-8")

print(f"Backup: {backup}")
print(f"Patch:  {patch_path}")
print("Patch generat cu succes.")
